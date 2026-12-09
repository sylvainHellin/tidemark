// template/review-sync.js, live reload: a served page listens to /api/pages/events and hands the new HTML to
// window.bn.liveUpdate (report.js), never reloading itself.
//     node --test tests/
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'

const SRC = readFileSync(new URL('../template/review-sync.js', import.meta.url), 'utf8')
const URL_ = '/documents/a/page.html'

function browser({ protocol = 'https:', hook = true, status = 200, eventSource = true } = {}) {
  const sources = []
  const fetches = []
  const logged = []
  const updates = []
  const win = {
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    document: {
      documentElement: { getAttribute: (n) => (n === 'data-doc-id' ? 'doc-1' : null) },
      visibilityState: 'visible', activeElement: null, querySelector: () => null, addEventListener() {},
    },
    location: {
      protocol, pathname: URL_, href: 'https://tidemark.example' + URL_ + '#sec-2', reloaded: 0,
      reload() { this.reloaded++ },
    },
    console: { info: (...a) => logged.push(a.join(' ')), log: (...a) => logged.push(a.join(' ')), warn: (...a) => logged.push(a.join(' ')) },
    setInterval: () => 0,
    setTimeout: (f) => setTimeout(f, 0),
    addEventListener() {},
    navigator: { serviceWorker: { controller: null } },
    fetch: async (url, opts = {}) => {
      fetches.push({ url, cache: opts.cache })
      return { ok: status === 200, status, text: async () => '<html>new ' + fetches.length + '</html>', json: async () => ({ updated: 0, data: {} }) }
    },
  }
  if (eventSource) {
    win.EventSource = class {
      constructor(url) { this.url = url; this.on = {}; sources.push(this) }
      addEventListener(t, f) { (this.on[t] = this.on[t] || []).push(f) }
      emit(t, data) { for (const f of this.on[t] || []) f({ type: t, data: JSON.stringify(data) }) }
      close() { this.closed = true }
    }
  }
  if (hook) win.bn = { liveUpdate: (html) => updates.push(html) }
  win.window = win
  win.parent = win
  win.frames = []
  vm.createContext(win)
  vm.runInContext(SRC, win)
  const settle = async () => { for (let i = 0; i < 8; i++) await new Promise((r) => setTimeout(r, 0)) }
  return { win, sources, fetches, logged, updates, settle }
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
  assert.deepEqual(b.fetches, [{ url: 'https://tidemark.example' + URL_, cache: 'no-store' }])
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
