// template/review-sync.js, live reload: a served page listens to /api/pages/events and hands the new HTML to
// window.bn.liveUpdate (report.js), never reloading itself.
//     node --test tests/
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'

const SRC = readFileSync(new URL('../template/review-sync.js', import.meta.url), 'utf8')
const URL_ = '/documents/a/page.html'

// A navigator.locks of one origin, shared by several pages: exclusive locks granted first come, first served
// (ifAvailable answers null when the lock is held or has a line; an aborted signal withdraws a waiting request).
function lockManager() {
  const held = new Set()
  const lines = new Map()
  function grant(name) {
    const line = lines.get(name) || []
    if (held.has(name) || !line.length) return
    const r = line.shift()
    held.add(name)
    if (r.signal) r.signal.removeEventListener('abort', r.onAbort)
    Promise.resolve().then(() => r.cb({ name }))
      .then((v) => { held.delete(name); r.resolve(v); grant(name) }, (e) => { held.delete(name); r.reject(e); grant(name) })
  }
  return {
    held,
    request(name, opts, cb) {
      return new Promise((resolve, reject) => {
        const line = lines.get(name) || []
        lines.set(name, line)
        if (opts.ifAvailable && (held.has(name) || line.length)) { Promise.resolve().then(() => cb(null)).then(resolve, reject); return }
        if (opts.signal && opts.signal.aborted) { reject(new Error('AbortError')); return }
        const r = { cb, resolve, reject, signal: opts.signal }
        if (r.signal) {
          r.onAbort = () => { const i = line.indexOf(r); if (i >= 0) { line.splice(i, 1); reject(new Error('AbortError')) } }
          r.signal.addEventListener('abort', r.onAbort)
        }
        line.push(r)
        grant(name)
      })
    },
  }
}

function browser({ protocol = 'https:', hook = true, status = 200, eventSource = true, hidden = false, locks = null, random, path = URL_, search = '', framed = false } = {}) {
  const sources = []
  const fetches = []
  const logged = []
  const updates = []
  const delays = [] // every setTimeout delay asked for
  const docOn = {}
  // served: the X-Tidemark-Revision the page fetch answers with; by default the last revision an event announced
  const b = { served: undefined, last: undefined }
  const win = {
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    document: {
      documentElement: { getAttribute: (n) => (n === 'data-doc-id' ? 'doc-1' : null) },
      visibilityState: hidden ? 'hidden' : 'visible', activeElement: null, querySelector: () => null,
      addEventListener(t, f) { (docOn[t] = docOn[t] || []).push(f) },
    },
    location: {
      protocol, pathname: path, search, href: 'https://tidemark.example' + path + search + '#sec-2', reloaded: 0,
      origin: 'https://tidemark.example',
      reload() { this.reloaded++ },
    },
    console: { info: (...a) => logged.push(a.join(' ')), log: (...a) => logged.push(a.join(' ')), warn: (...a) => logged.push(a.join(' ')) },
    setInterval: () => 0,
    setTimeout: (f, ms) => { delays.push(ms || 0); return setTimeout(f, 0) },
    clearTimeout: (t) => clearTimeout(t),
    addEventListener() {},
    navigator: { serviceWorker: { controller: null } },
    fetch: async (url, opts = {}) => {
      const rev = b.served === undefined ? b.last : b.served
      fetches.push({ url, cache: opts.cache, live: (opts.headers || {})['X-Tidemark-Live'] })
      return {
        ok: status === 200, status,
        headers: { get: (n) => (n.toLowerCase() === 'x-tidemark-revision' ? rev : null) },
        text: async () => '<html>new ' + fetches.length + '</html>', json: async () => ({ updated: 0, data: {} }),
      }
    },
  }
  if (eventSource) {
    win.EventSource = class {
      constructor(url) { this.url = url; this.on = {}; this.readyState = 0; sources.push(this) }
      addEventListener(t, f) { (this.on[t] = this.on[t] || []).push(f) }
      emit(t, data) {
        if (data && data.rev) b.last = data.rev
        this.readyState = 1
        for (const f of this.on[t] || []) f({ type: t, data: JSON.stringify(data) })
      }
      fail() { this.readyState = 2; for (const f of this.on.error || []) f({ type: 'error' }); if (this.onerror) this.onerror({ type: 'error' }) }
      close() { this.closed = true; this.readyState = 2 }
    }
  }
  if (locks) { // served over HTTP/1.1: the pages of the origin share the stream slots
    // b.pauseLocks() holds this page's next lock callbacks (a slow tab) until b.resumeLocks()
    const gate = { paused: false, held: [] }
    win.navigator.locks = {
      request: (name, opts, cb) => locks.request(name, opts, (lock) =>
        gate.paused ? new Promise((r) => gate.held.push(() => r(cb(lock)))) : cb(lock)),
    }
    b.pauseLocks = () => { gate.paused = true }
    b.resumeLocks = () => { gate.paused = false; for (const f of gate.held.splice(0)) f() }
    win.AbortController = AbortController
    win.performance = { getEntriesByType: (t) => (t === 'navigation' ? [{ nextHopProtocol: 'http/1.1' }] : []) }
  }
  if (hook) win.bn = { liveUpdate: (html) => updates.push(html) }
  win.window = win
  const posted = [] // what the page posted to the app around it: [message, target origin]
  win.parent = framed ? { postMessage: (m, o) => posted.push([m, o]) } : win
  if (!framed) win.postMessage = (m, o) => posted.push([m, o])
  win.frames = []
  vm.createContext(win)
  if (random !== undefined) vm.runInContext('Math.random = function () { return ' + random + ' }', win)
  vm.runInContext(SRC, win)
  const settle = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setTimeout(r, 0)) }
  const show = (state) => { win.document.visibilityState = state; for (const f of docOn.visibilitychange || []) f({}) }
  const open = () => sources.filter((s) => !s.closed)
  return Object.assign(b, { win, sources, fetches, logged, updates, delays, settle, show, open, posted })
}

const boot = (extra = {}) => ({ api: '/api/', path: 'reviews/r1', state: { updated: 0, data: {} }, shared: [],
  live: { url: URL_, rev: 'r1' }, ...extra })

test('live: a change fetches the page with no-store and hands its HTML to bn.liveUpdate', async () => {
  const b = browser()
  b.win.TutorSync.page(boot())
  assert.equal(b.sources.length, 1)
  assert.equal(b.sources[0].url, '/api/pages/events?url=' + encodeURIComponent(URL_))
  b.sources[0].emit('hello', { rev: 'r1' }) // the revision this page was served with: nothing to do
  await b.settle()
  assert.equal(b.fetches.length, 0)
  b.sources[0].emit('change', { rev: 'r2' })
  await b.settle()
  // no-store and X-Tidemark-Live: the service worker passes it to the network, never its cached copy
  assert.deepEqual(b.fetches, [{ url: 'https://tidemark.example' + URL_, cache: 'no-store', live: '1' }])
  assert.deepEqual(b.updates, ['<html>new 1</html>'])
  b.sources[0].emit('change', { rev: 'r2' }) // the same revision again (a reconnect's hello): no second fetch
  b.sources[0].emit('hello', { rev: 'r2' })
  await b.settle()
  assert.equal(b.fetches.length, 1)
  assert.equal(b.win.location.reloaded, 0)
})

test('live: a hello with another revision (changed while the stream was down) updates the page', async () => {
  const b = browser()
  b.win.TutorSync.page(boot())
  b.sources[0].emit('hello', { rev: 'r3' })
  await b.settle()
  assert.equal(b.updates.length, 1)
})

test('live: without bn.liveUpdate nothing visible happens and it logs once', async () => {
  const b = browser({ hook: false })
  b.win.TutorSync.page(boot())
  b.sources[0].emit('change', { rev: 'r2' })
  await b.settle()
  b.sources[0].emit('change', { rev: 'r3' })
  await b.settle()
  assert.equal(b.logged.filter((l) => /live/i.test(l)).length, 1)
  assert.equal(b.win.location.reloaded, 0)
})

test('live: a gone page or a failed fetch changes nothing', async () => {
  const b = browser({ status: 404 })
  b.win.TutorSync.page(boot())
  b.sources[0].emit('gone', { rev: null })
  await b.settle()
  assert.equal(b.fetches.length, 0)
  b.sources[0].emit('change', { rev: 'r2' })
  await b.settle()
  assert.equal(b.fetches.length, 1)
  assert.deepEqual(b.updates, [])
  assert.equal(b.win.location.reloaded, 0)
})

test('live: a live update that fails asks the app around the page for the reload hint, once per revision', async () => {
  const b = browser({ framed: true })
  b.win.TutorSync.page(boot())
  b.win.bn.liveUpdate = () => Promise.reject(new Error('the new version has no <main>'))
  b.sources[0].emit('change', { rev: 'r2' })
  await b.settle()
  const stale = [{ type: 'tidemark:stale', url: 'https://tidemark.example' + URL_ }, 'https://tidemark.example']
  assert.deepEqual(b.posted.map(([m, o]) => [{ ...m }, o]), [stale])
  b.sources[0].emit('change', { rev: 'r2' }) // the same revision again: not tried again, not asked again
  await b.settle()
  assert.equal(b.posted.length, 1)
  const c = browser({ framed: true }) // the server answered with another revision than the one announced
  c.win.TutorSync.page(boot())
  c.served = 'r9'
  c.sources[0].emit('change', { rev: 'r2' })
  await c.settle()
  assert.equal(c.posted.length, 1)
  assert.equal(c.win.location.reloaded, 0)
})

test('live: a page on its own (no app around it) posts nothing when its live update fails', async () => {
  const b = browser()
  b.win.TutorSync.page(boot())
  b.win.bn.liveUpdate = () => Promise.reject(new Error('the new version has no <main>'))
  b.sources[0].emit('change', { rev: 'r2' })
  await b.settle()
  assert.equal(b.posted.length, 0)
})

test('live: a shown update posts nothing', async () => {
  const b = browser({ framed: true })
  b.win.TutorSync.page(boot())
  b.sources[0].emit('change', { rev: 'r2' })
  await b.settle()
  assert.equal(b.updates.length, 1)
  assert.equal(b.posted.length, 0)
})

test('live: a page whose data-doc-id is shared still listens', async () => {
  const b = browser()
  b.win.TutorSync.page(boot({ shared: ['/documents/b/twin.html'] }))
  assert.equal(b.sources.length, 1)
})

test('live: no stream from file://, without EventSource or without a live boot', () => {
  const b = browser({ protocol: 'file:' }) // the server never serves a page this way; a guard only
  b.win.TutorSync.page(boot())
  assert.equal(b.sources.length, 0)
  const c = browser({ eventSource: false })
  assert.doesNotThrow(() => c.win.TutorSync.page(boot()))
  const d = browser()
  d.win.TutorSync.page(boot({ live: undefined }))
  assert.equal(d.sources.length, 0)
})

test('live: TutorSync.follows() says whether the page catches up with its file by itself', () => {
  const before = browser()
  assert.equal(before.win.TutorSync.follows(), false) // TutorSync.page() has not run yet
  const b = browser()
  b.win.TutorSync.page(boot())
  assert.equal(b.win.TutorSync.follows(), true)
  b.show('hidden') // a hidden page holds no stream, and catches up when shown again
  assert.equal(b.win.TutorSync.follows(), true)
  for (const [opts, extra] of [[{ hook: false }, {}], [{ eventSource: false }, {}], [{ protocol: 'file:' }, {}], [{}, { live: undefined }]]) {
    const c = browser(opts)
    c.win.TutorSync.page(boot(extra))
    assert.equal(c.win.TutorSync.follows(), false, JSON.stringify([opts, extra]))
  }
})

test('live: follows() only at the URL the boot was served for, never under a round or compare view', () => {
  const other = browser({ search: '?theme=dark' }) // another query of the same page: the live page still
  other.win.TutorSync.page(boot())
  assert.equal(other.win.TutorSync.follows(), true)
  // the page's cached copy under a compare or round URL (an older worker's fallback), or under another path
  for (const at of [{ search: '?compare=1' }, { search: '?round=2&compare=1' }, { search: '?round=2' }, { path: '/documents/a/other.html' }]) {
    const b = browser(at)
    b.win.TutorSync.page(boot())
    assert.equal(b.win.TutorSync.follows(), false, JSON.stringify(at))
  }
})

test('live: the stream is held only while the page is visible; showing it again catches up', async () => {
  const b = browser({ hidden: true })
  b.win.TutorSync.page(boot())
  await b.settle()
  assert.equal(b.sources.length, 0) // a background tab holds no connection
  b.show('visible')
  await b.settle()
  assert.equal(b.open().length, 1)
  b.show('hidden')
  await b.settle()
  assert.equal(b.open().length, 0)
  b.show('visible')
  await b.settle()
  assert.equal(b.open().length, 1)
  assert.equal(b.sources.length, 2)
  b.open()[0].emit('hello', { rev: 'r2' }) // changed while hidden
  await b.settle()
  assert.equal(b.updates.length, 1)
})

test('live: a revision counts as shown only once the hook has finished; updates never overlap', async () => {
  const b = browser()
  const calls = []
  let finish
  b.win.bn.liveUpdate = (html) => { calls.push(html); return new Promise((r) => { finish = r }) }
  b.win.TutorSync.page(boot())
  const es = b.sources[0]
  es.emit('change', { rev: 'r2' })
  await b.settle()
  assert.equal(calls.length, 1)
  es.emit('change', { rev: 'r3' }) // while the first update runs: waits for it
  await b.settle()
  assert.equal(b.fetches.length, 1)
  assert.equal(calls.length, 1)
  finish()
  await b.settle()
  assert.equal(b.fetches.length, 2)
  assert.equal(calls.length, 2)
  finish()
  await b.settle()
  es.emit('hello', { rev: 'r3' }) // shown: nothing to do
  await b.settle()
  assert.equal(b.fetches.length, 2)
})

test('live: a hook that throws or rejects logs and leaves the revision unshown', async () => {
  for (const fail of [() => { throw new Error('morph broke') }, () => Promise.reject(new Error('morph broke'))]) {
    const b = browser()
    let n = 0
    b.win.bn.liveUpdate = () => { n++; if (n === 1) return fail() }
    b.win.TutorSync.page(boot())
    b.sources[0].emit('change', { rev: 'r2' })
    await b.settle()
    assert.equal(n, 1)
    assert.ok(b.logged.some((l) => /morph broke/.test(l)), b.logged.join('\n'))
    b.sources[0].emit('hello', { rev: 'r2' }) // a reconnect: r2 was never shown, so it is tried again
    await b.settle()
    assert.equal(n, 2)
    assert.equal(b.win.location.reloaded, 0)
  }
})

test('live: HTML of another revision (an offline copy, a later write) is not handed to the hook', async () => {
  const b = browser()
  b.served = 'r1' // the service worker's cached copy of the old page
  b.win.TutorSync.page(boot())
  b.sources[0].emit('change', { rev: 'r2' })
  await b.settle()
  assert.equal(b.fetches.length, 1)
  assert.deepEqual(b.updates, [])
  b.served = undefined // back online: the server answers r2
  b.sources[0].emit('hello', { rev: 'r2' })
  await b.settle()
  assert.equal(b.updates.length, 1)
})

test('live: a stream the browser gives up on (a 404, or a 502 from a proxy) is reopened with a bounded backoff', async () => {
  const b = browser()
  b.win.TutorSync.page(boot())
  for (let i = 0; i < 8; i++) {
    b.sources[b.sources.length - 1].fail()
    await b.settle()
  }
  assert.equal(b.sources.length, 9)
  const waits = b.delays.filter((d) => d >= 1000)
  assert.equal(waits.length, 8)
  for (let i = 1; i < waits.length; i++) assert.ok(waits[i] >= waits[i - 1] * 0.5, waits.join(','))
  assert.ok(Math.max(...waits) <= 60000, waits.join(','))
  assert.ok(waits[waits.length - 1] > waits[0], waits.join(','))
  // a transient error the browser retries by itself (readyState CONNECTING) opens nothing more
  const es = b.sources[b.sources.length - 1]
  es.readyState = 0
  for (const f of es.on.error || []) f({ type: 'error' })
  await b.settle()
  assert.equal(b.sources.length, 9)
})

// Pages of one origin over HTTP/1.1, A to D streaming (slots 0 to 3 in that order), then those of `waiting` shown
// in that order past the cap. Math.random is pinned, so a slot chosen at random is the same fixed slot every run.
async function origin(waiting, random) {
  const locks = lockManager()
  const pages = {}
  const settle = async () => { for (let i = 0; i < 40; i++) await new Promise((r) => setTimeout(r, 0)) }
  const streaming = () => Object.keys(pages).filter((n) => pages[n].open().length).sort().join('')
  const slots = () => [...locks.held].filter((n) => /^tidemark-live-\d$/.test(n)).length
  const add = async (n) => { pages[n] = browser({ locks, random, hidden: true }); pages[n].win.TutorSync.page(boot()); pages[n].show('visible'); await settle() }
  for (const n of 'ABCD') await add(n)
  assert.equal(streaming(), 'ABCD')
  for (const n of waiting) await add(n)
  assert.equal(streaming(), 'ABCD')
  return { pages, settle, streaming, slots, add }
}

test('live: over HTTP/1.1 four streams at most; waiting pages get freed slots in the order they asked', async () => {
  for (const first of [0, 1, 2, 3]) { // whichever slot comes free first
    const { pages, settle, streaming, slots } = await origin('EFGH', 0.6)
    const holders = [0, 1, 2, 3].map((i) => 'ABCD'[(first + i) % 4]) // in the order they hide
    const without = (s, ...out) => [...s].filter((n) => !out.includes(n)).join('')
    pages[holders[0]].show('hidden')
    await settle()
    assert.equal(streaming(), without('ABCDE', holders[0]), 'slot ' + first + ' freed: the page waiting longest gets it')
    pages.F.show('hidden') // a page that stops waiting leaves the line
    await settle()
    pages[holders[1]].show('hidden')
    await settle()
    assert.equal(streaming(), without('ABCDEG', holders[0], holders[1]), 'slot ' + first + ' first')
    pages.E.show('hidden')
    pages[holders[2]].show('hidden')
    await settle()
    // two slots free, one page waiting: it takes one, the other stays free
    assert.equal(streaming(), [holders[3], 'G', 'H'].sort().join(''), 'slot ' + first + ' first')
    assert.equal(slots(), 3)
    pages[holders[0]].show('visible') // nobody waiting: a free slot is taken at once
    await settle()
    assert.equal(streaming(), [holders[0], holders[3], 'G', 'H'].sort().join(''))
    pages[holders[1]].show('visible') // past the cap again: waits
    await settle()
    assert.equal(streaming(), [holders[0], holders[3], 'G', 'H'].sort().join(''))
    pages.G.show('hidden')
    await settle()
    assert.equal(streaming(), [holders[0], holders[1], holders[3], 'H'].sort().join(''))
    assert.equal(slots(), 4)
  }
})

test('live: a page shown while the line hands a slot over waits behind the page already next', async () => {
  const { pages, settle, streaming, add } = await origin('EF', 0) // random 0: a page given a random slot takes slot 0
  pages.F.pauseLocks() // F is slow to act on what it is granted
  pages.A.show('hidden') // slot 0 to E; the line passes to F, which has not acted on it yet
  await settle()
  assert.equal(streaming(), 'BCDE')
  pages.B.show('hidden') // slot 1 comes free during the handoff
  await settle()
  assert.equal(streaming(), 'CDE')
  await add('G') // and a newcomer turns up
  assert.equal(streaming(), 'CDE', 'the newcomer passed F')
  pages.F.resumeLocks()
  await settle()
  assert.equal(streaming(), 'CDEF')
  pages.C.show('hidden')
  await settle()
  assert.equal(streaming(), 'DEFG')
})

test('live: a hidden page cancels a pending reconnect', async () => {
  const b = browser()
  b.win.TutorSync.page(boot())
  b.show('hidden')
  b.sources[0].fail()
  await b.settle()
  assert.equal(b.open().length, 0)
  assert.equal(b.sources.length, 1)
})
