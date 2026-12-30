// apps/ui/public/sw.js outside a browser: the pure parts of the service worker (which request gets which strategy,
// what a page links, which cached app assets are still used), and the worker itself on stubbed caches and network.
//     node --test tests/*.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import vm from 'node:vm'

const SRC = readFileSync(new URL('../apps/ui/public/sw.js', import.meta.url), 'utf8')
const SW = vm.runInNewContext(`${SRC}\n;TidemarkSW`, { URL, console })
const SCOPE = 'https://box.ts.net:8443/'

const req = (path, o = {}) => ({ url: new URL(path, SCOPE).href, method: 'GET', ...o })
const kind = (path, o) => SW.strategy(req(path, o), SCOPE).kind

test('hashed app assets are cache-first, at / and at /app/', () => {
  const s = SW.strategy(req('assets/index-D1PkVmLT.js'), SCOPE)
  assert.equal(s.kind, 'cache-first')
  assert.equal(s.cache, SW.CACHES.assets)
  assert.equal(kind('app/assets/index-Cj6y10zR.css'), 'cache-first')
  assert.equal(kind('assets/x.woff2', { cache: 'reload' }), 'cache-first') // immutable: a reload changes nothing
})

test('the app shell is network-first, one entry per entry point', () => {
  for (const [path, key] of [['', ''], ['index.html', ''], ['app/', 'app/'], ['app/index.html', 'app/']]) {
    const s = SW.strategy(req(path, { mode: 'navigate' }), SCOPE)
    assert.equal(s.kind, 'network-first', path)
    assert.equal(s.key, SCOPE + key, path)
    assert.equal(s.shell, true, path)
    assert.equal(s.notify, true, path)
  }
  assert.equal(SW.strategy(req('app/manifest.webmanifest'), SCOPE).kind, 'swr')
  assert.equal(SW.strategy(req('icon-180.png'), SCOPE).shell, false)
})

test('pages are network-first; template files, images and fonts stale-while-revalidate', () => {
  const page = SW.strategy(req('code/side-projects/tidemark/sync/plan.html', { mode: 'navigate' }), SCOPE)
  assert.deepEqual([page.kind, page.cache, page.notify, page.shell], ['network-first', SW.CACHES.pages, true, false])
  assert.equal(SW.strategy(req('lessons/2026-01-02_x/'), SCOPE).notify, true) // a lesson, even prefetched without navigate
  for (const p of ['_template/report.css', '_template/report.js', '_template/review-sync.js', '_template/fonts/serif.woff2',
    'lessons/_assets/report.css', 'documents/area/figures/chart.png', 'documents/a/fig.svg', 'favicon.png']) {
    const s = SW.strategy(req(p), SCOPE)
    assert.deepEqual([s.kind, s.notify], ['swr', false], p)
  }
})

test('a reload asks the network first and keeps the cached copy for offline', () => {
  for (const cache of ['no-cache', 'reload', 'no-store']) {
    const s = SW.strategy(req('documents/a/page.html', { mode: 'navigate', cache }), SCOPE)
    assert.equal(s.kind, 'network-first', cache)
    assert.equal(s.cache, SW.CACHES.pages, cache)
  }
  assert.equal(kind('_template/report.css', { cache: 'no-cache' }), 'network-first')
})

test('the API is never cached, except the lists the app shows offline', () => {
  for (const p of ['api/items', 'api/projects']) {
    const s = SW.strategy(req(p), SCOPE)
    assert.deepEqual([s.kind, s.cache], ['network-first', SW.CACHES.api], p)
  }
  // api/pages and api/lessons were the lists before the one list (api/items); the server answers 404 now
  for (const p of ['api/pages', 'api/lessons', 'api/lessons?project=x', 'api/inbox', 'api/reviews/doc-1', 'api/lessons/x/review',
    'api/pages/status?url=/a.html', 'api/jobs/1/log',
    'healthz', 'index.json', 'sw.js']) {
    assert.equal(kind(p), 'network', p)
  }
})

test('never cached: other methods, ranges, other origins, paths outside the scope, media', () => {
  assert.equal(kind('api/pages', { method: 'POST' }), 'network')
  assert.equal(kind('documents/a/page.html', { method: 'HEAD' }), 'network')
  assert.equal(kind('documents/a/clip.png', { range: true }), 'network')
  assert.equal(SW.strategy({ url: 'https://fonts.example.com/x.woff2', method: 'GET' }, SCOPE).kind, 'network')
  assert.equal(SW.strategy(req('/other/page.html'), 'https://box.ts.net:8443/tutor/').kind, 'network')
  assert.equal(SW.strategy(req('/tutor/assets/a-1.js'), 'https://box.ts.net:8443/tutor/').kind, 'cache-first')
  for (const p of ['documents/a/clip.mp4', 'documents/a/clip.webm', 'documents/a/talk.mp3', 'documents/a/notes.py']) {
    assert.equal(kind(p), 'network', p)
  }
})

test('refsOf: the same-origin files a page loads, not the pages it links', () => {
  const html = `<!doctype html><html><head>
<link rel="stylesheet" href="/_template/report.css"><link rel=icon href='/_template/favicon.png'>
<script src="/_template/review-sync.js"></script><script src="/_template/report.js" defer></script>
<link rel="preconnect" href="https://fonts.example.com"><link rel="alternate" href="other.html">
</head><body>
<img src="figures/chart.png" alt=""> <img srcset="figures/a.png 1x, figures/a@2x.png 2x" src="figures/a.png">
<picture><source srcset="figures/b.webp" type="image/webp"><img src="figures/b.png"></picture>
<video src="figures/clip.mp4" poster="figures/poster.jpg"></video>
<img src="data:image/png;base64,AAAA"> <img src="https://cdn.example.com/x.png">
<a href="other.html">next</a> <a href="figures/big.png">full size</a>
</body></html>`
  const got = SW.refsOf(html, SCOPE + 'documents/area/page.html')
  const rel = Array.from(got, (u) => u).map((u) => u.slice(SCOPE.length)).sort()
  assert.deepEqual(rel, [
    '_template/favicon.png', '_template/report.css', '_template/report.js', '_template/review-sync.js',
    'documents/area/figures/a.png', 'documents/area/figures/a@2x.png', 'documents/area/figures/b.png',
    'documents/area/figures/b.webp', 'documents/area/figures/chart.png', 'documents/area/figures/poster.jpg',
  ])
})

test('refsOf: tags written inside a script are not references (the app shell writes its theme link from JS)', () => {
  const inline = `<head><script>
  var base = './'
  document.write('<link rel="stylesheet" id="app-theme-css" href="' + base + 'api/theme.css">')
  var s = "<script src='x.js'><\\/script>"
</script><script type="module" crossorigin src="./assets/index-ABC.js"></script>
<link rel="stylesheet" crossorigin href="./assets/index-DEF.css"></head>`
  const real = readFileSync(new URL('../apps/ui/index.html', import.meta.url), 'utf8')
  for (const html of [inline, real]) {
    const got = SW.refsOf(html, SCOPE)
    for (const u of got) assert.ok(!/'|%20\+%20|%27/.test(u), u)
  }
  const got = Array.from(SW.refsOf(inline, SCOPE), (u) => u.slice(SCOPE.length)).sort()
  assert.deepEqual(got, ['assets/index-ABC.js', 'assets/index-DEF.css'])
})

test('cssRefs: url() files relative to the stylesheet, data: skipped', () => {
  const css = `@font-face{src:url("fonts/serif.woff2") format("woff2")} .a{background:url(data:image/svg+xml,%3Csvg%3E)}
  .b{background:url('../img/x.png')} @import url("themes/tum.css");`
  const got = Array.from(SW.cssRefs(css, SCOPE + "_template/report.css")).map((u) => u.slice(SCOPE.length)).sort()
  assert.deepEqual(got, ['_template/fonts/serif.woff2', '_template/themes/tum.css', 'img/x.png'])
})

test('liveAssets: cached app files the current shell still reaches, directly or through its CSS and JS', () => {
  const shell = '<script type="module" src="./assets/index-NEW.js"></script><link rel="stylesheet" href="./assets/index-NEW.css">'
  const files = [
    { name: 'index-NEW.js', text: 'import("./Chunk-AAA.js")' },
    { name: 'index-NEW.css', text: '@font-face{src:url(./Pretendard.0-BBB.woff2)}' },
    { name: 'Chunk-AAA.js', text: 'export {}' },
    { name: 'Pretendard.0-BBB.woff2' },
    { name: 'index-OLD.js', text: 'import("./Chunk-OLD.js")' },
    { name: 'Chunk-OLD.js', text: '' },
    { name: 'index-OLD.css', text: '' },
  ]
  assert.deepEqual([...SW.liveAssets(shell, files)].sort(), ['Chunk-AAA.js', 'Pretendard.0-BBB.woff2', 'index-NEW.css', 'index-NEW.js'])
})

// The worker itself, with stubbed caches, fetch and clients. files: path under the scope -> body, or {body, etag, type};
// the server answers 304 to a request with the file's ETag in If-None-Match (a file whose etag is null has none, as the
// lists of the real server), and nothing at all while w.down is true
// (or, for one file, while its down is true); a file with a wait promise answers once it resolves, one with a status answers with it,
// one with bodyWait sends its headers at once and its body once that resolves, and one with cut loses the connection
// halfway. A write to a cache takes until w.putWait resolves. The worker's clock stands still until w.tick(ms).
const typeOf = (rel) => (/\.css$/.test(rel) ? 'text/css' : /\.m?js$/.test(rel) ? 'text/javascript' : /\.(png|jpe?g|webp|svg)$/.test(rel) ? 'image/png'
  : /^api\//.test(rel) ? 'application/json' : 'text/html')
function worker(files) {
  const stores = new Map()
  const posted = []
  const listeners = {}
  const fetched = [] // [path, If-None-Match] of every request that reached the server
  const res = (body, { status = 200, etag = null, type = 'text/html', date = null, cut = false, bodyWait = null } = {}) => ({
    status, ok: status >= 200 && status < 300, type: 'basic', redirected: false, body,
    headers: {
      get: (h) => ({ etag, date, 'content-type': type, 'content-length': status === 200 ? String(body.length) : null })[h.toLowerCase()] ?? null,
    },
    clone: () => res(body, { status, etag, type, date, cut, bodyWait }),
    text: async () => { await bodyWait; return body },
    blob: async () => { await bodyWait; if (cut) throw new TypeError('connection lost'); return { size: body.length } },
  })
  class Response {
    constructor(body, init = {}) {
      const h = init.headers || {}
      return res(String(body ?? ''), { status: init.status || 200, type: h['Content-Type'] || 'text/plain' })
    }
    static redirect(url, status = 302) {
      if (!/^https?:\/\//.test(url)) throw new TypeError('Response.redirect needs an absolute URL') // as browsers do
      return { status, type: 'default', redirected: false, body: '', headers: { get: (h) => (h.toLowerCase() === 'location' ? url : null) } }
    }
  }
  const urlOf = (k) => (typeof k === 'string' ? k : k.url)
  const bare = (u) => u.split('?')[0]
  // Cache.match and Cache.keys as browsers answer them, ignoreSearch included
  const hits = (m, k, o) => [...m.keys()].filter((u) => (o && o.ignoreSearch ? bare(u) === bare(urlOf(k)) : u === urlOf(k)))
  const cache = (name) => {
    if (!stores.has(name)) stores.set(name, new Map())
    const m = stores.get(name)
    return {
      match: async (k, o) => m.get(hits(m, k, o)[0]),
      put: async (k, r) => { await w.putWait; m.set(urlOf(k), r) },
      keys: async (k, o) => (k === undefined ? [...m.keys()] : hits(m, k, o)).map((url) => ({ url })),
      delete: async (k) => m.delete(urlOf(k)),
    }
  }
  const self = {
    registration: { scope: SCOPE },
    addEventListener: (t, f) => { listeners[t] = f },
    skipWaiting: () => {},
    clients: { matchAll: async () => [{ postMessage: (m) => posted.push(m) }], claim: async () => {} },
  }
  const w = { putWait: null, down: false, slow: false, inFlight: 0, maxInFlight: 0 }
  const clock = { now: 1e12, timers: [] }
  const flush = async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0)) }
  const fetch = async (u, init = {}) => {
    const url = new URL(urlOf(u))
    const rel = url.search && url.pathname.slice(1) + url.search in files ? url.pathname.slice(1) + url.search : url.pathname.slice(1)
    const inm = (init.headers || {})['If-None-Match'] || null
    if (w.down) throw new TypeError('Failed to fetch')
    fetched.push([rel, inm])
    if (w.slow) {
      w.maxInFlight = Math.max(w.maxInFlight, ++w.inFlight)
      await new Promise((r) => setTimeout(r, 2))
      w.inFlight--
    }
    if (!(rel in files)) return res('not found', { status: 404 })
    const f = typeof files[rel] === 'string' ? { body: files[rel] } : files[rel]
    if (f.down) throw new TypeError('Failed to fetch')
    if (f.wait) await Promise.race([f.wait, new Promise((_, no) => init.signal?.addEventListener('abort', () => no(new DOMException('aborted', 'AbortError'))))])
    const etag = f.etag === undefined ? '"new"' : f.etag
    if (etag && inm === etag) return res('', { status: 304, etag })
    return res(f.body, { status: f.status, etag, type: f.type || typeOf(rel), cut: f.cut, bodyWait: f.bodyWait })
  }
  vm.runInNewContext(SRC, { AbortController, Date: { now: () => clock.now, parse: Date.parse }, setTimeout: (fn, ms) => { clock.timers.push({ at: clock.now + ms, fn }) }, URL, console, Set, Promise, JSON, Response, self, caches: { open: async (n) => cache(n), keys: async () => [...stores.keys()], delete: async (n) => stores.delete(n) }, fetch })
  const settle = async (waits) => {
    for (let i = 0; i < waits.length; i++) await waits[i]
    await flush()
  }
  return Object.assign(w, {
    posted,
    fetched,
    files,
    // let the worker's clock run on by ms, with the requests before it on their way
    tick: async (ms) => {
      await flush()
      clock.now += ms
      const due = clock.timers.filter((t) => t.at <= clock.now)
      clock.timers = clock.timers.filter((t) => t.at > clock.now)
      due.forEach((t) => t.fn())
      await flush()
    },
    put: (name, key, body, etag, type, date) => cache(name).put(key, res(body, { etag, date, type: type || typeOf(new URL(key).pathname.slice(1)) })),
    text: async (name, key) => (await cache(name).match(key))?.body,
    keys: async (name) => (await cache(name).keys()).map((k) => k.url),
    names: () => [...stores.keys()],
    // the worker takes over from the one before
    activate: async () => {
      const waits = []
      listeners.activate({ waitUntil: (p) => waits.push(p) })
      await settle(waits)
    },
    // a message from the app, answered on its port
    ask: async (data) => {
      const waits = []
      let answer
      const got = new Promise((r) => { answer = r })
      listeners.message({ data, ports: [{ postMessage: answer }], waitUntil: (p) => waits.push(p) })
      if (!waits.length) return undefined
      const out = await got
      await settle(waits)
      return out
    },
    // a request from the app (fetch(), cache mode no-store like api.ts) or a page; resolves to the response
    request: async (url, { mode = 'cors', cache: c = 'no-store' } = {}) => {
      const waits = []
      let response
      listeners.fetch({
        request: { url, method: 'GET', mode, cache: c, headers: { has: () => false } },
        respondWith: (p) => { response = p },
        waitUntil: (p) => waits.push(p),
      })
      if (!response) return fetch(url)
      const r = await response
      await settle(waits)
      return r
    },
    // a navigation (or a request of another mode): the response the worker gives, and what it goes on doing in the
    // background (waits)
    navigate: (url, cache = 'default', mode = 'navigate') => {
      const waits = []
      let response
      listeners.fetch({
        request: { url, method: 'GET', mode, cache, headers: { has: () => false } },
        respondWith: (p) => { response = p },
        waitUntil: (p) => waits.push(p),
      })
      return { response, waits }
    },
    // a change sent to the server (its file's status): the response the worker gives, or the server's when it leaves
    // the request alone
    write: async (path, method = 'PATCH') => {
      const url = SCOPE + path
      let response
      listeners.fetch({
        request: { url, method, mode: 'cors', cache: 'no-store', headers: { has: () => false } },
        respondWith: (p) => { response = p },
        waitUntil: () => {},
      })
      return response || fetch(url)
    },
    // the same once the background work is done; resolves to the response
    open: async (url) => {
      const n = w.navigate(url)
      const r = await n.response
      await settle(n.waits)
      return r
    },
  })
}

// Network first: the app shell and the pages come from the server, asked with the saved copy's ETag; the saved copy
// answers when the server says it is current, does not answer in time, or cannot be reached.
const PAGE = 'documents/a/page.html'
const ITEMS = SCOPE + 'api/items'
const savedPage = async (files, body = 'saved', etag = '"old"') => {
  const w = worker(files)
  await w.put(SW.CACHES.pages, SCOPE + PAGE, body, etag)
  return w
}

test('a saved page opens in the version the server has now, which replaces the saved copy', async () => {
  const w = await savedPage({ [PAGE]: 'newer' })
  const r = await w.open(SCOPE + PAGE)
  assert.equal(await r.text(), 'newer')
  assert.deepEqual(w.fetched, [[PAGE, '"old"']])
  assert.equal(await w.text(SW.CACHES.pages, SCOPE + PAGE), 'newer')
})

test('a saved page the server says is current (304) opens from the saved copy', async () => {
  const w = await savedPage({ [PAGE]: { body: 'not sent', etag: '"old"' } })
  assert.equal(await (await w.open(SCOPE + PAGE)).text(), 'saved')
  assert.deepEqual(w.fetched, [[PAGE, '"old"']])
})

test('with the network cut, a saved page opens at once', async () => {
  const w = await savedPage({ [PAGE]: 'newer' })
  w.down = true
  assert.equal(await (await w.open(SCOPE + PAGE)).text(), 'saved')
})

// What a navigation answered so far: its text, or null while the reader still waits.
const answerOf = (n) => {
  const got = { text: null }
  n.response.then(async (r) => { got.text = await r.text() })
  return got
}

test('a server that does not answer: the saved copy after 3 s, and the late answer is saved for the next open', async () => {
  let release
  const w = await savedPage({ [PAGE]: { body: 'newer', wait: new Promise((r) => { release = r }) } })
  const got = answerOf(w.navigate(SCOPE + PAGE))
  await w.tick(2999)
  assert.equal(got.text, null)
  await w.tick(1)
  assert.equal(got.text, 'saved')
  assert.deepEqual(w.posted.filter((m) => m.type === 'tidemark:net').map((m) => m.online), [false])
  release()
  await w.tick(0)
  assert.equal(await w.text(SW.CACHES.pages, SCOPE + PAGE), 'newer')
  assert.deepEqual(w.posted.filter((m) => m.type === 'tidemark:net').map((m) => m.online), [false, true])
})

test('after a request that timed out, the next page still gets its own 3 s and shows what the server has now', async () => {
  const never = new Promise(() => {})
  let release
  const w = await savedPage({
    [PAGE]: { body: 'newer', wait: never },
    'documents/a/two.html': { body: 'newer two', wait: new Promise((r) => { release = r }) },
  })
  await w.put(SW.CACHES.pages, SCOPE + 'documents/a/two.html', 'saved two', '"old"')
  w.navigate(SCOPE + PAGE)
  await w.tick(3000)
  const two = answerOf(w.navigate(SCOPE + 'documents/a/two.html'))
  await w.tick(2999)
  assert.equal(two.text, null)
  release()
  await w.tick(0)
  assert.equal(two.text, 'newer two')
})

test('a page whose download is slow shows the saved copy after 3 s, and the app is not told the server is away', async () => {
  let rest
  const w = await savedPage({ [PAGE]: { body: 'newer', bodyWait: new Promise((r) => { rest = r }) } })
  const got = answerOf(w.navigate(SCOPE + PAGE))
  await w.tick(3000)
  assert.equal(got.text, 'saved')
  assert.deepEqual(w.posted.filter((m) => m.type === 'tidemark:net'), [])
  assert.equal((await w.ask({ type: 'tidemark:cached' })).online, true)
  rest()
  await w.tick(0)
  assert.equal(await w.text(SW.CACHES.pages, SCOPE + PAGE), 'newer')
})

test('a page never saved waits for the server however long it takes', async () => {
  let release
  const w = worker({ [PAGE]: { body: 'first', wait: new Promise((r) => { release = r }) } })
  const got = answerOf(w.navigate(SCOPE + PAGE))
  await w.tick(60_000)
  assert.equal(got.text, null)
  release()
  await w.tick(0)
  assert.equal(got.text, 'first')
})

test('a connection lost halfway or a gateway error shows the saved copy and keeps it', async () => {
  for (const file of [{ body: 'new', cut: true }, { body: 'bad gateway', status: 502 }]) {
    const w = await savedPage({ [PAGE]: file })
    assert.equal(await (await w.open(SCOPE + PAGE)).text(), 'saved')
    assert.equal(await w.text(SW.CACHES.pages, SCOPE + PAGE), 'saved')
  }
})

test('a page the server no longer has shows its 404, not the saved copy', async () => {
  const w = await savedPage({})
  assert.equal((await w.open(SCOPE + PAGE)).status, 404)
})

test('a page the server says is gone (404, 410) is no longer saved, under any query; its saved compare view stays', async () => {
  for (const status of [404, 410]) {
    const w = await savedPage({ [PAGE + '?print=1']: { body: 'gone', status } })
    await w.put(SW.CACHES.pages, SCOPE + PAGE + '?compare=1', 'compare', '"c"')
    await w.open(SCOPE + PAGE + '?print=1')
    assert.deepEqual(await w.keys(SW.CACHES.pages), [SCOPE + PAGE + '?compare=1'], String(status))
  }
})

test('a page deleted after a 404 is not brought back by the answer to a request from before: a page, an Open page, a Download', async () => {
  const asks = {
    navigation: (w) => { w.navigate(SCOPE + PAGE) },
    query: (w) => { w.navigate(SCOPE + PAGE + '?print=1') },
    auto: (w) => w.ask({ type: 'tidemark:auto', urls: [SCOPE + PAGE] }),
    download: (w) => w.ask({ type: 'tidemark:prefetch', urls: [SCOPE + PAGE] }),
  }
  for (const [name, ask] of Object.entries(asks)) {
    let release
    const w = await savedPage({ [PAGE]: { body: 'older', wait: new Promise((r) => { release = r }) } })
    const asked = ask(w)
    await w.tick(0)
    w.files[PAGE] = { body: 'gone', status: 404 }
    await w.open(SCOPE + PAGE)
    release()
    const r = await asked
    await w.tick(0)
    assert.deepEqual(await w.keys(SW.CACHES.pages), [], name)
    if (r) assert.deepEqual([...r.failed], [SCOPE + PAGE], name) // not reported as saved
    w.files[PAGE] = 'back'
    await w.open(SCOPE + PAGE)
    assert.equal(await w.text(SW.CACHES.pages, SCOPE + PAGE), 'back', name)
  }
})

test('a compare view the server no longer has leaves the page itself saved', async () => {
  const w = await savedPage({ [PAGE]: 'newer' })
  await w.put(SW.CACHES.pages, SCOPE + PAGE + '?compare=1', 'compare', '"c"')
  await w.put(SW.CACHES.pages, SCOPE + PAGE + '?compare=2', 'compare two', '"c"')
  w.files[PAGE + '?compare=1'] = { body: 'no such round', status: 404 }
  await w.open(SCOPE + PAGE + '?compare=1')
  assert.deepEqual(await w.keys(SW.CACHES.pages), [SCOPE + PAGE, SCOPE + PAGE + '?compare=2'])
})

test('a template file opens from the saved copy at once and is current on the next open', async () => {
  const w = worker({ '_template/report.js': 'new code' })
  await w.put(SW.CACHES.pages, SCOPE + '_template/report.js', 'old code', '"old"')
  const load = () => w.request(SCOPE + '_template/report.js', { mode: 'no-cors', cache: 'default' })
  assert.equal(await (await load()).text(), 'old code')
  assert.equal(await (await load()).text(), 'new code')
})

test('the app theme, which the app waits for before it shows, opens from the saved copy at once, also on a reload, and is current on the next open', async () => {
  const w = worker({ 'api/theme.css': { body: 'new theme', etag: null } })
  await w.put(SW.CACHES.api, SCOPE + 'api/theme.css', 'old theme', null)
  const load = (cache) => w.request(SCOPE + 'api/theme.css', { mode: 'no-cors', cache })
  assert.equal(await (await load('reload')).text(), 'old theme')
  assert.equal(await (await load('default')).text(), 'new theme')
})

const NEW_SHELL = `<!doctype html><head><link rel="icon" href="./favicon.png"><link rel="apple-touch-icon" href="./icon-180.png">
<link rel="manifest" href="./app/manifest.webmanifest"><link rel="stylesheet" href="./api/theme.css">
<script type="module" crossorigin src="./assets/index-NEW.js"></script></head><body></body>`

const shellOver = async (files) => {
  const w = worker(files)
  await w.put(SW.CACHES.pages, SCOPE, '<!doctype html>old shell', '"old"')
  await w.put(SW.CACHES.assets, SCOPE + 'assets/index-OLD.js', 'export {}')
  return w
}

test('a new shell is served at once and saved with its files, although its icon, manifest and theme answer 404; older files go', async () => {
  const w = await shellOver({ '': NEW_SHELL, 'assets/index-NEW.js': 'export {"new build"}' })
  assert.equal(await (await w.open(SCOPE)).text(), NEW_SHELL)
  assert.equal(await w.text(SW.CACHES.pages, SCOPE), NEW_SHELL)
  assert.deepEqual(await w.keys(SW.CACHES.assets), [SCOPE + 'assets/index-NEW.js'])
  assert.equal(await w.text(SW.CACHES.assets, SCOPE + 'assets/index-NEW.js'), 'export {"new build"}')
})

test('a new shell whose hashed asset cannot be cached is not saved (it would not work offline)', async () => {
  const w = await shellOver({ '': NEW_SHELL, 'favicon.png': 'png', 'icon-180.png': 'png', 'app/manifest.webmanifest': '{}', 'api/theme.css': '' })
  await w.open(SCOPE)
  assert.equal(await w.text(SW.CACHES.pages, SCOPE), '<!doctype html>old shell')
  assert.deepEqual(await w.keys(SW.CACHES.assets), [SCOPE + 'assets/index-OLD.js'])
})

// The lists the app's first screen loads (store.ts loadPages) and the ones it asks the worker to keep after a fresh
// install (offline.ts LISTS, sent with tidemark:warm once the worker controls the app).
const STORE = readFileSync(new URL('../apps/ui/src/lib/store.ts', import.meta.url), 'utf8')
const OFFLINE = readFileSync(new URL('../apps/ui/src/lib/offline.ts', import.meta.url), 'utf8')
const loadPagesSrc = STORE.slice(STORE.indexOf('async loadPages()'), STORE.indexOf('async patchItem('))
const LIST_CALLS = [...loadPagesSrc.matchAll(/api<[^>]*>\('([\w/.-]+)'\)/g)].map((m) => `api/${m[1]}`).sort()
const LISTS = [...OFFLINE.match(/const LISTS = \[([^\]]*)\]/)[1].matchAll(/'([^']+)'/g)].map((m) => m[1]).sort()

test('after a fresh install, with the network down, the lists the app loads come from the cache', async () => {
  assert.ok(LIST_CALLS.includes('api/items'), LIST_CALLS.join())
  assert.deepEqual(LISTS, LIST_CALLS)
  const w = worker({ 'api/items': '{"items":[{"id":"a"}]}', 'api/projects': '{"projects":[]}' })
  await w.ask({ type: 'tidemark:warm', urls: [SCOPE, ...LISTS.map((p) => SCOPE + p)] })
  w.down = true
  for (const p of LIST_CALLS) {
    const r = await w.request(SCOPE + p)
    assert.equal(r.status, 200, p)
    assert.equal(await r.text(), w.files[p], p)
  }
  assert.deepEqual(w.fetched.map((f) => f[0]).filter((p) => /api\/(pages|lessons)$/.test(p)), [], 'no request for the lists that are gone')
})

// A page whose frame was loading when the worker took over: the app names the page alone, and the frame asks for the
// page's files without the worker.
test('a page the app loaded before the worker is saved after the files it loads, and those its stylesheets load', async () => {
  let release
  const files = {
    [PAGE]: '<!doctype html><head><link rel="stylesheet" href="/_template/report.css"><script src="/_template/review-sync.js"></script></head><img src="gone.png">',
    '_template/report.css': '@font-face { src: url(fonts/a.woff2) }',
    '_template/fonts/a.woff2': { body: 'font', wait: new Promise((r) => { release = r }) },
    '_template/review-sync.js': 'sync()',
  }
  const w = worker(files)
  const done = w.ask({ type: 'tidemark:warm', urls: [SCOPE + PAGE] })
  await w.tick(0)
  assert.ok(!(await w.keys(SW.CACHES.pages)).includes(SCOPE + PAGE), 'the page counts as saved while a file of it is on its way')
  release()
  await done
  assert.deepEqual((await w.keys(SW.CACHES.pages)).sort(), Object.keys(files).map((p) => SCOPE + p).sort())
})

test('a page the app loaded before the worker waits 3 s in all for its files, which are saved when they come', async () => {
  const release = []
  const late = () => new Promise((r) => { release.push(r) })
  const files = {
    [PAGE]: '<head><link rel="stylesheet" href="/_template/late.css"><link rel="stylesheet" href="/_template/report.css"><script src="/_template/review-sync.js"></script></head>',
    '_template/late.css': { body: 'body{}', wait: late() },
    '_template/report.css': '@font-face { src: url(fonts/a.woff2) } @font-face { src: url(fonts/b.woff2) }',
    '_template/fonts/a.woff2': { body: 'font', wait: late() },
    '_template/fonts/b.woff2': 'font',
    '_template/review-sync.js': 'sync()',
  }
  const w = worker(files)
  const saved = async () => (await w.keys(SW.CACHES.pages)).map((u) => u.slice(SCOPE.length)).sort()
  const done = w.ask({ type: 'tidemark:warm', urls: [SCOPE + PAGE] })
  const ready = ['_template/fonts/b.woff2', '_template/report.css', '_template/review-sync.js']
  await w.tick(SW.WAIT - 1)
  assert.deepEqual(await saved(), ready, 'a stylesheet does not wait for its fonts, the page does')
  await w.tick(1)
  assert.deepEqual(await saved(), [...ready, PAGE].sort())
  release.forEach((r) => r())
  await done
  assert.deepEqual(await saved(), Object.keys(files).sort())
})

test('a page the app loaded before the worker, opened again in a newer version while its files come, stays the newer one', async () => {
  let release
  const w = worker({
    [PAGE]: { body: '<img src="late.png">version 1', etag: '"1"' },
    'documents/a/late.png': { body: 'PNG', wait: new Promise((r) => { release = r }) },
  })
  const done = w.ask({ type: 'tidemark:warm', urls: [SCOPE + PAGE] })
  await w.tick(0)
  w.files[PAGE] = { body: 'version 2', etag: '"2"' }
  await w.request(SCOPE + PAGE, { mode: 'navigate', cache: 'default' })
  assert.equal(await w.text(SW.CACHES.pages, SCOPE + PAGE), 'version 2')
  release()
  await done
  assert.equal(await w.text(SW.CACHES.pages, SCOPE + PAGE), 'version 2')
})

test('a page saved earlier without its files gets the missing ones when the app loaded it before the worker', async () => {
  const w = worker({
    [PAGE]: 'on the server',
    '_template/report.css': 'on the server',
    '_template/fonts/a.woff2': 'font',
    '_template/review-sync.js': 'sync()',
  })
  await w.put('tidemark-pages-v1', SCOPE + PAGE, '<link rel="stylesheet" href="/_template/report.css"><script src="/_template/review-sync.js"></script>')
  await w.put('tidemark-pages-v1', SCOPE + '_template/report.css', '@font-face { src: url(fonts/a.woff2) }')
  await w.activate()
  await w.ask({ type: 'tidemark:warm', urls: [SCOPE + PAGE] })
  assert.deepEqual(w.fetched.map((f) => f[0]).sort(), ['_template/fonts/a.woff2', '_template/review-sync.js'], 'only what is missing is asked for')
  assert.equal(await w.text(SW.CACHES.pages, SCOPE + '_template/fonts/a.woff2'), 'font')
  assert.equal(await w.text(SW.CACHES.pages, SCOPE + '_template/review-sync.js'), 'sync()')
  assert.match(await w.text(SW.CACHES.pages, SCOPE + PAGE), /report\.css/, 'the saved copy is not written again')
})

test('a page saved under another query is not saved a second time when the app loaded it before the worker', async () => {
  const w = worker({ [PAGE]: 'on the server', 'documents/a/chart.png': 'PNG' })
  await w.put(SW.CACHES.pages, SCOPE + PAGE + '?from=mail', '<img src="chart.png">')
  const done = w.ask({ type: 'tidemark:warm', urls: [SCOPE + PAGE] })
  await w.tick(SW.WAIT)
  await done
  assert.deepEqual(await w.keys(SW.CACHES.pages), [SCOPE + PAGE + '?from=mail', SCOPE + 'documents/a/chart.png'])
})

test('reset: a page the app loaded before the worker, still on its way, is not saved after, nor are its files', async () => {
  let release
  const wait = new Promise((r) => { release = r })
  const w = worker({ [PAGE]: { body: '<script src="/_template/review-sync.js"></script>', wait }, '_template/review-sync.js': 'sync()' })
  const warm = w.ask({ type: 'tidemark:warm', urls: [SCOPE + PAGE] })
  await w.tick(0)
  await w.ask({ type: 'tidemark:reset' })
  release()
  await warm
  assert.deepEqual(w.names(), [])
})

// Reset offline data: the app sends tidemark:reset; the worker deletes the caches.
test('reset: a page, an Open page and a Download still on their way do not bring the caches back; a page opened after is saved', async () => {
  let release
  const wait = new Promise((r) => { release = r })
  const files = { [PAGE]: { body: 'newer', wait }, 'documents/a/next.html': 'next' }
  for (const p of ['open', 'open2', 'down']) files[`documents/a/${p}.html`] = { body: p, wait }
  const w = await savedPage(files)
  const url = (p) => SCOPE + `documents/a/${p}.html`
  w.navigate(SCOPE + PAGE)
  const auto = w.ask({ type: 'tidemark:auto', urls: [url('open'), url('open2'), url('next')] })
  const down = w.ask({ type: 'tidemark:prefetch', urls: [url('down'), url('next')] })
  await w.tick(0)
  assert.equal((await w.ask({ type: 'tidemark:reset' })).ok, true)
  assert.deepEqual(w.names(), [])
  release()
  await auto
  await down
  await w.tick(0)
  assert.deepEqual(w.names(), []) // w.keys would open the cache and so create it
  await w.open(url('next'))
  assert.deepEqual(await w.keys(SW.CACHES.pages), [url('next')])
})

// The browser may keep the worker of the first version (caches v1) for a tab still open, beside this one.
test('what another version of the worker saved is never opened, and goes when the app starts', async () => {
  const w = worker({})
  await w.put('tidemark-pages-v1', SCOPE + 'documents/a.html', 'old')
  await w.put(SW.CACHES.pages, SCOPE + 'documents/b.html', 'mine')
  w.down = true
  assert.equal((await w.request(SCOPE + 'documents/a.html', { mode: 'navigate' })).status, 503)
  const { urls } = await w.ask({ type: 'tidemark:cached' })
  assert.deepEqual([...urls], [SCOPE + 'documents/b.html'])
  assert.equal(await w.text('tidemark-pages-v1', SCOPE + 'documents/a.html'), undefined)
  assert.equal(await w.text(SW.CACHES.pages, SCOPE + 'documents/b.html'), 'mine')
})

// The first version's app, open while this worker takes over, does not ask it to save anything again.
const V1 = [['pages', SCOPE, 'shell'], ['assets', SCOPE + 'assets/index-1.js', 'app'], ['api', ITEMS, 'list'], ['pages', SCOPE + PAGE, 'page'], ['meta', SCOPE + '.tidemark-auto.json', '{}']]
test('taking over from the first version keeps what it saved, and never over what this one has', async () => {
  const w = worker({})
  for (const [c, key, body] of V1) await w.put(`tidemark-${c}-v1`, key, body, null)
  await w.put(SW.CACHES.pages, SCOPE + PAGE, 'newer')
  await w.put('agent-pages-pages-v3', SCOPE + 'x.html', 'former name')
  await w.activate()
  assert.deepEqual(w.names().sort(), Object.values(SW.CACHES).sort())
  for (const [c, key, body] of V1) assert.equal(await w.text(SW.CACHES[c], key), key === SCOPE + PAGE ? 'newer' : body, key)
})

test('taking over from the first version after a reset it did not take: what it saved goes, and so does the mark', async () => {
  const w = worker({})
  for (const [c, key, body] of V1) await w.put(`tidemark-${c}-v1`, key, body, null)
  await w.put('tidemark-reset', SCOPE, '', null)
  await w.activate()
  assert.deepEqual(w.names(), [])
})

test('reset: a late 404 to a page asked before it leaves the copy saved after it', async () => {
  let release
  const w = await savedPage({ [PAGE]: { body: 'gone', status: 404, wait: new Promise((r) => { release = r }) } })
  w.navigate(SCOPE + PAGE)
  await w.tick(0)
  await w.ask({ type: 'tidemark:reset' })
  w.files[PAGE] = 'back'
  await w.open(SCOPE + PAGE)
  release()
  await w.tick(0)
  assert.equal(await w.text(SW.CACHES.pages, SCOPE + PAGE), 'back')
})

test('reset: the caches are deleted once the write going on has ended, or after 3 s when it never does', async () => {
  for (const ends of [true, false]) {
    let written
    const w = worker({ [PAGE]: 'page' })
    w.putWait = new Promise((r) => { written = r })
    w.navigate(SCOPE + PAGE)
    await w.tick(0)
    let answered = false
    const reset = w.ask({ type: 'tidemark:reset' }).then(() => { answered = true })
    await w.tick(2900)
    assert.equal(answered, false)
    if (ends) written()
    else await w.tick(200)
    await reset
    assert.deepEqual(w.names(), [])
  }
})

// The app holds a saved list while the server is slow or away; it loads its lists again on {type: 'tidemark:lists'}.
const listsPosted = (w) => w.posted.filter((m) => m.type === 'tidemark:lists').length
const savedList = async (files) => {
  const w = worker(files)
  await w.put(SW.CACHES.api, ITEMS, 'open', null)
  return w
}
const askList = (w, path = 'api/items') => answerOf(w.navigate(SCOPE + path, 'no-store', 'cors'))

test('a list answered from the saved copy after 3 s: the app hears of the newer one once it is saved', async () => {
  let release
  const w = await savedList({ 'api/items': { body: 'done', wait: new Promise((r) => { release = r }) } })
  const got = askList(w)
  await w.tick(3000)
  assert.equal(got.text, 'open')
  assert.equal(listsPosted(w), 0)
  release()
  await w.tick(0)
  assert.equal(listsPosted(w), 1)
  assert.equal(await w.text(SW.CACHES.api, ITEMS), 'done')
})

test('a list the server answers in time, or late with what is saved, is not loaded again (a slow server is not asked in a loop)', async () => {
  const quick = await savedList({ 'api/items': 'done' })
  const got = askList(quick)
  await quick.tick(0)
  assert.equal(got.text, 'done')
  assert.equal(listsPosted(quick), 0)
  let release
  const slow = await savedList({ 'api/items': { body: 'open', etag: null, wait: new Promise((r) => { release = r }) } })
  const late = askList(slow)
  await slow.tick(3000)
  assert.equal(late.text, 'open')
  release()
  await slow.tick(0)
  assert.equal(listsPosted(slow), 0)
})

test('lists shown while the server was away are loaded again once it answers a later request, and only once', async () => {
  const w = await savedList({ 'api/items': 'done', [PAGE]: 'page' })
  w.down = true
  const got = askList(w)
  await w.tick(0)
  assert.equal(got.text, 'open')
  w.down = false
  await w.open(SCOPE + PAGE)
  assert.equal(listsPosted(w), 1)
  await w.open(SCOPE + PAGE)
  assert.equal(listsPosted(w), 1)
})

test('a list whose late answer is a gateway error or breaks off is loaded again once the server answers a later request', async () => {
  for (const late of [{ status: 504 }, { cut: true }]) {
    let release
    const w = await savedList({ 'api/items': { body: '', wait: new Promise((r) => { release = r }), ...late }, [PAGE]: 'page' })
    const got = askList(w)
    await w.tick(3000)
    assert.equal(got.text, 'open')
    release()
    await w.tick(0)
    assert.equal(listsPosted(w), 0)
    await w.open(SCOPE + PAGE)
    assert.equal(listsPosted(w), 1, JSON.stringify(late))
  }
})

// The pages this device changes, as the server answers, are written into the saved list, and laid over a list asked for
// before the change; a list asked for after it is the server's, whatever it says.
const rows = (o, more = {}) => JSON.stringify({ items: Object.entries({ a: 'open', b: 'open', ...o }).map(([id, status]) => ({ id, url: `/${id}.html`, status, ...more })) })
const row = (id, status) => JSON.stringify({ id, url: `/${id}.html`, status })
const statuses = (text) => Object.fromEntries(JSON.parse(text).items.map((i) => [i.id, i.status]))
const savedRows = async (files) => {
  const w = worker(files)
  await w.put(SW.CACHES.api, ITEMS, rows(), null)
  return w
}
const saved = async (w) => statuses(await w.text(SW.CACHES.api, ITEMS))

test('a change the server took is in the saved list once the app has its answer: one page, several, an export', async () => {
  for (const [path, method, body, want] of [
    ['api/items/a', 'PATCH', row('a', 'done'), { a: 'done', b: 'open' }],
    ['api/items', 'PATCH', rows({ a: 'done', b: 'done' }), { a: 'done', b: 'done' }],
    ['api/items/b/sent', 'POST', row('b', 'sent'), { a: 'open', b: 'sent' }],
  ]) {
    const w = await savedRows({ [path]: body })
    assert.equal((await w.write(path, method)).body, body)
    assert.deepEqual(await saved(w), want, path)
  }
})

test('a change the server refused, or never got, leaves the saved list; without a saved list none is made', async () => {
  const w = await savedRows({ 'api/items/a': { body: '{"error":"shared"}', status: 409 } })
  assert.equal((await w.write('api/items/a')).status, 409)
  w.down = true
  await assert.rejects(w.write('api/items/a'))
  assert.deepEqual(await saved(w), { a: 'open', b: 'open' })
  const none = worker({ 'api/items/a': row('a', 'done') })
  assert.equal((await none.write('api/items/a')).status, 200)
  assert.deepEqual(await none.keys(SW.CACHES.api), [])
})

test('a list asked for before a change and answered after it has the change, on screen and saved; one asked for after it is as the server says', async () => {
  let release
  const w = await savedRows({ 'api/items': { body: rows({ b: 'archived' }), wait: new Promise((r) => { release = r }) }, 'api/items/a': row('a', 'done') })
  const got = askList(w)
  await w.tick(0)
  await w.write('api/items/a')
  release()
  await w.tick(0)
  assert.deepEqual(statuses(got.text), { a: 'done', b: 'archived' })
  assert.deepEqual(await saved(w), { a: 'done', b: 'archived' })
  w.files['api/items'] = rows({ a: 'open' }) // reopened on another device
  const next = askList(w)
  await w.tick(0)
  assert.deepEqual(statuses(next.text), { a: 'open', b: 'open' })
  assert.deepEqual(await saved(w), { a: 'open', b: 'open' })
})

test('the saved list shown after 3 s has a change made meanwhile, and the newer list still on its way is saved and announced', async () => {
  let release
  const w = await savedRows({ 'api/items': { body: rows({ b: 'archived' }), wait: new Promise((r) => { release = r }) }, 'api/items/a': row('a', 'done') })
  const got = askList(w)
  await w.tick(0)
  await w.write('api/items/a')
  await w.tick(3000)
  assert.deepEqual(statuses(got.text), { a: 'done', b: 'open' })
  assert.equal(listsPosted(w), 0)
  release()
  await w.tick(0)
  assert.equal(listsPosted(w), 1)
  assert.deepEqual(await saved(w), { a: 'done', b: 'archived' })
})

test('one list that keeps failing beside one that answers is not asked in a loop', async () => {
  const w = await savedList({ 'api/items': { body: '', down: true }, 'api/projects': 'projects' })
  askList(w)
  askList(w, 'api/projects')
  await w.tick(0)
  assert.equal(listsPosted(w), 0)
})

// Sent by the app every few seconds while it shows offline.
const probe = (w) => w.ask({ type: 'tidemark:probe' })
const netPosted = (w) => w.posted.filter((m) => m.type === 'tidemark:net').map((m) => m.online)

test('a request never answered: the worker is online again once a probe is answered', async () => {
  const w = await savedPage({ [PAGE]: { body: 'newer', wait: new Promise(() => {}) }, healthz: '{"ok": true}' })
  w.navigate(SCOPE + PAGE)
  await w.tick(3000)
  assert.deepEqual(netPosted(w), [false])
  assert.equal((await probe(w)).online, true)
  assert.deepEqual(netPosted(w), [false, true])
})

test('a probe the server refuses, or leaves unanswered for 3 s, says offline, from a worker just started too', async () => {
  const w = worker({ healthz: { body: 'Bad gateway', status: 502 } })
  assert.equal((await probe(w)).online, false)
  w.files.healthz = { body: '{}', wait: new Promise(() => {}) }
  let got = null
  probe(w).then((r) => { got = r })
  await w.tick(2999)
  assert.equal(got, null)
  await w.tick(1)
  await w.tick(0) // ask() settles a round after the worker's answer
  assert.equal(got.online, false)
  assert.equal((await w.ask({ type: 'tidemark:cached' })).online, false)
})

test('a probe that is answered has a saved list on screen loaded again, once until that list comes in time', async () => {
  const w = await savedList({ 'api/items': { body: '', down: true }, 'api/projects': { body: 'projects', etag: null }, healthz: '{}' })
  await w.put(SW.CACHES.api, SCOPE + 'api/projects', 'projects', null)
  const load = async () => {
    askList(w)
    askList(w, 'api/projects') // answers in time each time
    await w.tick(0)
  }
  await load()
  await probe(w)
  assert.equal(listsPosted(w), 1)
  await load()
  await probe(w)
  assert.equal(listsPosted(w), 1, 'a list that keeps failing is asked for in a loop')
  w.files['api/items'] = 'done'
  await load()
  w.files['api/items'] = { body: '', down: true }
  await load()
  const before = listsPosted(w)
  await probe(w)
  assert.equal(listsPosted(w), before + 1)
})

// Every Open page downloaded (tidemark:auto): the app sends the URLs of the pages whose status is open, newest first.
const pageHtml = (img, pad = '') => `<!doctype html><head><link rel="stylesheet" href="/_template/report.css"></head><body>${pad}<img src="${img}"></body>`
const auto = (w, paths, budget) => w.ask({ type: 'tidemark:auto', urls: paths.map((p) => SCOPE + p), budget })
const pagesCached = async (w) => (await w.keys(SW.CACHES.pages)).map((u) => u.slice(SCOPE.length)).sort()

test('auto: every open page is saved with its images and stylesheets, two requests at a time, with progress', async () => {
  const files = { '_template/report.css': 'body{}' }
  for (let i = 1; i <= 5; i++) {
    files[`documents/a/p${i}.html`] = pageHtml(`img/p${i}.png`)
    files[`documents/a/img/p${i}.png`] = 'PNG'
  }
  const w = worker(files)
  w.slow = true
  const r = await auto(w, [1, 2, 3, 4, 5].map((i) => `documents/a/p${i}.html`))
  assert.equal(r.saved, 5)
  assert.deepEqual([...r.notSaved], [])
  assert.deepEqual(await pagesCached(w), ['_template/report.css', ...[1, 2, 3, 4, 5].flatMap((i) => [`documents/a/img/p${i}.png`, `documents/a/p${i}.html`])].sort())
  assert.equal(w.maxInFlight, 2)
  const progress = w.posted.filter((m) => m.type === 'tidemark:progress')
  assert.deepEqual({ ...progress.at(-1) }, { type: 'tidemark:progress', done: 5, total: 5, running: false })
  assert.ok(progress.some((m) => m.running && m.done < 5))
})

test('auto: a page cached with the ETag the server still has is not downloaded again (conditional request)', async () => {
  const files = {
    '_template/report.css': 'body{}',
    'documents/a/same.html': { body: pageHtml('img/s.png'), etag: '"s1"' },
    'documents/a/img/s.png': 'PNG',
    'documents/a/changed.html': { body: pageHtml('img/c2.png', 'v2'), etag: '"c2"' },
    'documents/a/img/c2.png': 'PNG2',
  }
  const w = worker(files)
  await w.put(SW.CACHES.pages, SCOPE + 'documents/a/same.html', pageHtml('img/s.png'), '"s1"')
  await w.put(SW.CACHES.pages, SCOPE + 'documents/a/img/s.png', 'PNG', '"x"')
  await w.put(SW.CACHES.pages, SCOPE + '_template/report.css', 'body{}', '"x"')
  await w.put(SW.CACHES.pages, SCOPE + 'documents/a/changed.html', pageHtml('img/c1.png', 'v1'), '"c1"')
  const r = await auto(w, ['documents/a/same.html', 'documents/a/changed.html'])
  assert.deepEqual(w.fetched, [['documents/a/same.html', '"s1"'], ['documents/a/changed.html', '"c1"'], ['documents/a/img/c2.png', null]])
  assert.equal(r.unchanged, 1)
  assert.equal(await w.text(SW.CACHES.pages, SCOPE + 'documents/a/changed.html'), files['documents/a/changed.html'].body)
})

test('auto: past the budget it stops; the rest is not saved and not even asked for', async () => {
  const files = {}
  for (let i = 1; i <= 6; i++) files[`documents/a/b${i}.html`] = `<!doctype html><body>${'x'.repeat(80)}</body>` // 108 bytes
  const w = worker(files)
  const paths = [1, 2, 3, 4, 5, 6].map((i) => `documents/a/b${i}.html`)
  const r = await auto(w, paths, 250)
  assert.deepEqual(await pagesCached(w), ['documents/a/b1.html', 'documents/a/b2.html'])
  assert.deepEqual([...r.notSaved].map((u) => u.slice(SCOPE.length)).sort(), paths.slice(2))
  assert.equal(r.bytes, 216)
  // two at a time: the page beside the one that passed the budget may be on its way already, none after it
  assert.deepEqual(w.fetched.map((f) => f[0]).filter((p) => /b[56]/.test(p)), [])
})

test('auto: a page it saved before that is still open but now past the budget is evicted; one it could not reach stays', async () => {
  const files = {}
  for (let i = 1; i <= 3; i++) files[`documents/a/b${i}.html`] = `<!doctype html><body>${'x'.repeat(80)}</body>` // 108 bytes
  const w = worker(files)
  const paths = [1, 2, 3].map((i) => `documents/a/b${i}.html`)
  await auto(w, paths, 1000)
  assert.deepEqual(await pagesCached(w), paths)
  files['documents/a/b2.html'] = { body: files['documents/a/b2.html'], down: true } // a network error: never evicted
  const r = await auto(w, paths, 150) // b1 fits, b3 (unchanged, 304) no longer does
  assert.deepEqual([...r.notSaved].map((u) => u.slice(SCOPE.length)), ['documents/a/b3.html'])
  assert.deepEqual([...r.failed].map((u) => u.slice(SCOPE.length)), ['documents/a/b2.html'])
  assert.deepEqual([...r.evicted].map((u) => u.slice(SCOPE.length)), ['documents/a/b3.html'])
  assert.deepEqual(await pagesCached(w), ['documents/a/b1.html', 'documents/a/b2.html'])
  assert.equal(r.bytes, 108)
})

test('auto: a page saved with Download while a run is saving it stays the reader\'s (the run does not take it back)', async () => {
  const files = { 'documents/a/d1.html': pageHtml('img/d1.png'), 'documents/a/img/d1.png': 'D', 'documents/a/d2.html': '<!doctype html>d2' }
  const w = worker(files)
  w.slow = true
  const run = auto(w, ['documents/a/d1.html', 'documents/a/d2.html'])
  const download = w.ask({ type: 'tidemark:prefetch', urls: [SCOPE + 'documents/a/d1.html'] }) // during the run
  await Promise.all([run, download])
  const r = await auto(w, ['documents/a/other.html']) // d1 and d2 are done now
  assert.deepEqual([...r.evicted].map((u) => u.slice(SCOPE.length)), ['documents/a/d2.html'])
  assert.deepEqual(await pagesCached(w), ['documents/a/d1.html', 'documents/a/img/d1.png'])
})

test('auto: each page goes into the record once saved, so a run cut short (the worker stopped) can still evict it', async () => {
  let release
  const files = {
    'documents/a/r1.html': pageHtml('img/r1.png'), 'documents/a/img/r1.png': 'R', '_template/report.css': 'body{}',
    'documents/a/r2.html': { body: '<!doctype html>r2', wait: new Promise((r) => { release = r }) },
  }
  const w = worker(files)
  const run = auto(w, ['documents/a/r1.html', 'documents/a/r2.html'])
  for (let i = 0; i < 50 && !(await w.keys(SW.CACHES.pages)).includes(SCOPE + 'documents/a/img/r1.png'); i++) await new Promise((r) => setTimeout(r, 1))
  for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0))
  const rec = JSON.parse((await w.text(SW.CACHES.meta, SCOPE + '.tidemark-auto.json')) ?? '{}')
  assert.deepEqual([...(rec.pages?.[SCOPE + 'documents/a/r1.html'] ?? [])].sort(), [SCOPE + '_template/report.css', SCOPE + 'documents/a/img/r1.png'])
  release()
  await run
})

test('auto: the switch turned off stops a run (no new request); the eviction still runs and the pages not reached keep their copy', async () => {
  const files = { 'documents/a/gone.html': '<!doctype html>g' }
  for (let i = 1; i <= 3; i++) files[`documents/a/s${i}.html`] = { body: `<!doctype html>s${i}`, etag: `"s${i}"` }
  const w = worker(files)
  await auto(w, ['documents/a/gone.html', 'documents/a/s1.html'])
  files['documents/a/s1.html'] = { body: '<!doctype html>s1 v2', etag: '"s1b"' }
  w.fetched.length = 0
  w.slow = true
  const run = auto(w, ['documents/a/s1.html', 'documents/a/s2.html', 'documents/a/s3.html'])
  await w.ask({ type: 'tidemark:auto-stop' })
  const r = await run
  assert.deepEqual(w.fetched, [])
  assert.equal(r.stopped, true)
  assert.deepEqual([...r.notSaved], [])
  assert.deepEqual([...r.evicted].map((u) => u.slice(SCOPE.length)), ['documents/a/gone.html'])
  assert.deepEqual(await pagesCached(w), ['documents/a/s1.html'])
  assert.equal(await w.text(SW.CACHES.pages, SCOPE + 'documents/a/s1.html'), '<!doctype html>s1')
})

test('the switch turned off sends the stop message the worker handles', () => {
  const set = OFFLINE.slice(OFFLINE.indexOf('export function setAutoSave'))
  assert.match(set.slice(0, set.indexOf('\n}\n')), /'tidemark:auto-stop'/)
  assert.match(SRC, /d\.type === 'tidemark:auto-stop'/)
})

test('auto: a record in the first layout ({pageUrl: [fileUrl]}) is read as the pages auto saved', async () => {
  const w = worker({})
  await w.put(SW.CACHES.pages, SCOPE + 'documents/a/old.html', '<!doctype html>old', '"o"')
  await w.put(SW.CACHES.meta, SCOPE + '.tidemark-auto.json', JSON.stringify({ [SCOPE + 'documents/a/old.html']: [] }), null, 'application/json')
  const r = await auto(w, ['documents/a/other.html'])
  assert.deepEqual([...r.evicted].map((u) => u.slice(SCOPE.length)), ['documents/a/old.html'])
})

test('auto: a page no longer open is evicted when it was auto-downloaded; one saved with Download or opened stays', async () => {
  const files = {
    '_template/report.css': 'body{}',
    'documents/a/auto.html': pageHtml('img/only-auto.png') + '<img src="img/shared.png">',
    'documents/a/img/only-auto.png': 'A',
    'documents/a/img/shared.png': 'S',
    'documents/a/hand.html': pageHtml('img/shared.png'),
    'documents/a/seen.html': pageHtml('img/seen.png'),
    'documents/a/img/seen.png': 'V',
    'documents/a/still.html': pageHtml('img/still.png'),
    'documents/a/img/still.png': 'T',
    'documents/a/later.html': pageHtml('img/later.png'),
    'documents/a/img/later.png': 'L',
  }
  const w = worker(files)
  await w.request(SCOPE + 'documents/a/seen.html', { mode: 'navigate', cache: 'default' }) // opened in the app before
  await auto(w, ['documents/a/auto.html', 'documents/a/hand.html', 'documents/a/seen.html', 'documents/a/still.html', 'documents/a/later.html'])
  await w.ask({ type: 'tidemark:prefetch', urls: [SCOPE + 'documents/a/hand.html'] }) // Download for offline
  await w.request(SCOPE + 'documents/a/later.html', { mode: 'navigate', cache: 'default' }) // auto saved it, then it was opened
  const r = await auto(w, ['documents/a/still.html']) // the others are done or archived now
  assert.deepEqual([...r.evicted].map((u) => u.slice(SCOPE.length)), ['documents/a/auto.html'])
  assert.deepEqual(await pagesCached(w), [
    '_template/report.css', 'documents/a/hand.html', 'documents/a/img/later.png', 'documents/a/img/seen.png', 'documents/a/img/shared.png',
    'documents/a/img/still.png', 'documents/a/later.html', 'documents/a/seen.html', 'documents/a/still.html',
  ])
})

// A page as the server serves it: its head gets review-sync.js and agent-send.js from app.py's inject_boot, so the
// saved copy has to keep them for comments and Send to agent (its offline copy of the export) to work with no network.
const servedPage = (body) => execFileSync('uv', ['run', '--quiet', 'python', '-c', `import json, sys
from tidemark.server.app import inject_boot
sys.stdout.write(inject_boot(sys.argv[1], json.loads(sys.argv[2]), json.loads(sys.argv[3])))`,
`<!doctype html><html><head><meta charset="utf-8"><link rel="stylesheet" href="/_template/report.css">
<script src="/_template/report.js" defer></script></head><body>${body}</body></html>`,
JSON.stringify({ api: '/api/', path: 'reviews/d', lesson: false, shared: [], state: null }),
JSON.stringify({ api: '/api/', page: 'd', new: false })], { cwd: new URL('..', import.meta.url), encoding: 'utf8' })

test('Download and auto save the template scripts a served page loads, agent-send.js too, and serve them offline', async () => {
  const html = servedPage('Answer.')
  const template = ['_template/report.css', '_template/report.js', '_template/review-sync.js', '_template/agent-send.js']
  for (const [how, ask] of [
    ['Download', (w) => w.ask({ type: 'tidemark:prefetch', urls: [SCOPE + 'documents/a/p.html'] })],
    ['auto', (w) => auto(w, ['documents/a/p.html'])],
  ]) {
    const files = { 'documents/a/p.html': html }
    for (const t of template) files[t] = `/* ${t} */`
    const w = worker(files)
    await ask(w)
    assert.deepEqual(await pagesCached(w), ['documents/a/p.html', ...template].sort(), how)
    w.down = true
    for (const t of template) {
      const r = await w.request(SCOPE + t, { mode: 'no-cors', cache: 'default' })
      assert.equal(r.status, 200, `${how}: ${t}`)
      assert.equal(await r.text(), files[t], `${how}: ${t}`)
    }
  }
})

test('a live reload fetch (X-Tidemark-Live) of a page always goes to the network', () => {
  assert.equal(SW.strategy(req('documents/a/page.html', { cache: 'no-store', live: true }), SCOPE).kind, 'network')
  assert.equal(SW.strategy(req('documents/a/page.html', { cache: 'no-store' }), SCOPE).kind, 'network-first')
})

// An earlier round of a page (<page>?round=N) is a page of its own: the server's copy, never the live page's, and
// never cached, so the live page never gets it either.
test('an earlier round goes to the network and is not cached', () => {
  const s = SW.strategy({ url: SCOPE + 'documents/a/page.html?round=2', method: 'GET', mode: 'navigate', cache: 'default' }, SCOPE)
  assert.equal(s.kind, 'network')
  assert.equal(SW.strategy({ url: SCOPE + 'p/doc-1?round=1', method: 'GET', mode: 'navigate', cache: 'default' }, SCOPE).kind, 'network')
})

test('an earlier round is served from the server although the live page is cached', async () => {
  const w = worker({ 'documents/a/page.html': 'live', 'documents/a/page.html?round=1': 'round 1' })
  await w.put(SW.CACHES.pages, SCOPE + 'documents/a/page.html', 'live', '"new"')
  const r = await w.request(SCOPE + 'documents/a/page.html?round=1', { mode: 'navigate', cache: 'default' })
  assert.equal(await r.text(), 'round 1')
  assert.deepEqual(await w.keys(SW.CACHES.pages), [SCOPE + 'documents/a/page.html'])
})

test('the live page never gets a cached earlier round', async () => {
  const w = worker({ 'documents/a/page.html': 'live' })
  await w.put(SW.CACHES.pages, SCOPE + 'documents/a/page.html?round=1', 'round 1', '"r1"') // by an older worker
  w.down = true
  const r = await w.request(SCOPE + 'documents/a/page.html', { mode: 'navigate', cache: 'default' })
  assert.notEqual(await r.text(), 'round 1')
  w.down = false
  const fresh = await w.request(SCOPE + 'documents/a/page.html', { mode: 'navigate', cache: 'default' })
  assert.equal(await fresh.text(), 'live')
})

// A compare view (<page>?compare=N) is a page of its own: saved under its own URL like any page, so one opened before
// reads offline, and never answered with the plain page's cached copy, which would show the live page under the
// compare URL. A compare of an earlier round (?round=M&compare=N) is a round view: network only.
test('a compare view is saved under its own URL; a compare of a round goes to the network', () => {
  for (const q of ['?compare=2', '?x=1&compare=2']) {
    const s = SW.strategy({ url: SCOPE + 'documents/a/page.html' + q, method: 'GET', mode: 'navigate', cache: 'default' }, SCOPE)
    assert.equal(s.kind, 'network-first', q)
    assert.equal(s.key, SCOPE + 'documents/a/page.html' + q, q)
  }
  assert.equal(SW.strategy({ url: SCOPE + 'documents/a/page.html?round=3&compare=2', method: 'GET', mode: 'navigate', cache: 'default' }, SCOPE).kind, 'network')
  assert.equal(SW.strategy({ url: SCOPE + 'documents/a/page.html?comparex=2', method: 'GET', mode: 'navigate', cache: 'default' }, SCOPE).kind, 'network-first')
})

test('a first compare view comes from the server although the live page is cached, and reads offline after', async () => {
  const w = worker({ 'documents/a/page.html': 'live', 'documents/a/page.html?compare=1': 'compare 1' })
  await w.put(SW.CACHES.pages, SCOPE + 'documents/a/page.html', 'live', '"new"')
  const r = await w.request(SCOPE + 'documents/a/page.html?compare=1', { mode: 'navigate', cache: 'default' })
  assert.equal(await r.text(), 'compare 1')
  w.down = true
  const again = await w.request(SCOPE + 'documents/a/page.html?compare=1', { mode: 'navigate', cache: 'default' })
  assert.equal(await again.text(), 'compare 1')
})

test('a compare view never opened gets no plain page offline', async () => {
  const w = worker({ 'documents/a/page.html': 'live', 'documents/a/page.html?compare=1': 'compare 1' })
  await w.put(SW.CACHES.pages, SCOPE + 'documents/a/page.html', 'live', '"new"')
  w.down = true
  const r = await w.request(SCOPE + 'documents/a/page.html?compare=1', { mode: 'navigate', cache: 'default' }).catch(() => null)
  assert.notEqual(r && await r.text(), 'live')
})

test('the live page never gets a cached compare view', async () => {
  const w = worker({ 'documents/a/page.html': 'live' })
  await w.put(SW.CACHES.pages, SCOPE + 'documents/a/page.html?compare=1', 'compare 1', '"c1"') // by an older worker
  w.down = true
  const r = await w.request(SCOPE + 'documents/a/page.html', { mode: 'navigate', cache: 'default' })
  assert.notEqual(await r.text(), 'compare 1')
})

// A permanent link (/p/<id>) is the server's 302 to the app's reader (#/r/<url>) on the page whose data-doc-id is id
// and with a query string to the page itself. Online it goes to the server as
// before; offline the worker answers that redirect itself from the pages it keeps, to the same landing.
const docPage = (id, body = 'Text.') => `<!doctype html>\n<html lang="en" data-doc-id="${id}"><head><title>${id}</title></head><body>${body}</body></html>`
const offlineAt = async (w, path) => w.request(SCOPE + path, { mode: 'navigate', cache: 'default' })

test('a permanent link has a strategy of its own, keyed by its id; an earlier round or a malformed id stays network', () => {
  const s = SW.strategy(req('p/doc-1', { mode: 'navigate' }), SCOPE)
  assert.deepEqual([s.kind, s.id, s.notify], ['permalink', 'doc-1', false])
  assert.equal(SW.strategy(req('p/doc-1'), SCOPE).kind, 'permalink', 'a link opened from the app without navigate too')
  for (const p of ['p/', 'p/a/b', 'p/.hidden', 'p/a%20b', 'p/doc-1?round=2']) assert.equal(kind(p, { mode: 'navigate' }), 'network', p)
  assert.equal(SW.strategy(req('lessons/p/doc-1', { mode: 'navigate' }), SCOPE).kind, 'network-first', 'only p/ right under the scope')
})

test('docIdOf: the data-doc-id of the html tag only, read from the start of the page', () => {
  assert.equal(SW.docIdOf(docPage('doc-1')), 'doc-1')
  assert.equal(SW.docIdOf(`<!doctype html><HTML data-theme='dark' data-doc-id='Doc.2~x'>`), 'Doc.2~x')
  assert.equal(SW.docIdOf('<html><body><div data-doc-id="inner"></div></body></html>'), null)
  assert.equal(SW.docIdOf('<!doctype html><html><body>no id</body></html>'), null)
})

test('online, a permanent link goes to the server and nothing is cached under it', async () => {
  const w = worker({ 'p/doc-1': 'the server answer', 'documents/a/page.html': docPage('doc-1') })
  await w.put(SW.CACHES.pages, SCOPE + 'documents/a/page.html', docPage('doc-1'), '"new"')
  const r = await offlineAt(w, 'p/doc-1')
  assert.equal(await r.text(), 'the server answer')
  assert.deepEqual(w.fetched.map((f) => f[0]), ['p/doc-1'])
  assert.deepEqual(await pagesCached(w), ['documents/a/page.html'])
})

test('permalinkLanding: the app reader hash as the server builds it, or with a query the page itself', () => {
  // the server path without its slash, encoded once more (the app's pageHash, app.py _permalink)
  assert.equal(SW.permalinkLanding(SCOPE + 'documents/a/my%20page.html', SCOPE), SCOPE + '#/r/documents%2Fa%2Fmy%2520page.html')
  assert.equal(SW.permalinkLanding(SCOPE + 'lessons/2026-01-02_x/', SCOPE), SCOPE + '#/r/lessons%2F2026-01-02_x%2F')
  assert.equal(SW.permalinkLanding(SCOPE + 'documents/a/page.html?theme=dark', SCOPE), SCOPE + 'documents/a/page.html?theme=dark')
  // behind a path prefix, the hash holds the path below the app's scope
  assert.equal(SW.permalinkLanding('https://h.example/tm/documents/x.html', 'https://h.example/tm/'), 'https://h.example/tm/#/r/documents%2Fx.html')
})

test('permalinkLanding: the reader of the root shell, or of /app/ when only the phone entry point shell is saved', () => {
  const page = SCOPE + 'documents/a/page.html', hash = '#/r/documents%2Fa%2Fpage.html'
  assert.equal(SW.permalinkLanding(page, SCOPE, []), SCOPE + hash)
  assert.equal(SW.permalinkLanding(page, SCOPE, [SCOPE]), SCOPE + hash)
  assert.equal(SW.permalinkLanding(page, SCOPE, [SCOPE, SCOPE + 'app/']), SCOPE + hash)
  assert.equal(SW.permalinkLanding(page, SCOPE, [SCOPE + 'app/']), SCOPE + 'app/' + hash)
  assert.equal(SW.permalinkLanding(page + '?x=1', SCOPE, [SCOPE + 'app/']), page + '?x=1')
  assert.equal(SW.permalinkLanding('https://h.example/tm/documents/x.html', 'https://h.example/tm/', ['https://h.example/tm/app/']),
    'https://h.example/tm/app/#/r/documents%2Fx.html')
})

test('offline, a permanent link redirects to the app reader on the saved page with that data-doc-id, with a query to the page, and the page opens', async () => {
  const w = worker({})
  await w.put(SW.CACHES.pages, SCOPE + 'documents/a/other.html', docPage('doc-2', 'Other.'), '"o"')
  await w.put(SW.CACHES.pages, SCOPE + 'documents/a/page.html', docPage('doc-1', 'Mine.'), '"p"')
  await w.put(SW.CACHES.pages, SCOPE + '_template/report.css', 'body{}', '"c"')
  w.down = true
  const r = await offlineAt(w, 'p/doc-1')
  assert.equal(r.status, 302)
  assert.equal(r.headers.get('Location'), SCOPE + '#/r/documents%2Fa%2Fpage.html')
  const page = await offlineAt(w, 'documents/a/page.html')
  assert.equal(page.status, 200)
  assert.match(await page.text(), /Mine\./)
  assert.equal((await offlineAt(w, 'p/doc-1?x=1')).headers.get('Location'), SCOPE + 'documents/a/page.html?x=1')
})

test('a permanent link the server does not answer goes to its saved page after 3 s', async () => {
  const w = worker({ 'p/doc-1': { body: '', wait: new Promise(() => {}) } })
  await w.put(SW.CACHES.pages, SCOPE + PAGE, '<!doctype html><html data-doc-id="doc-1"><body>saved</body></html>', '"old"')
  let to = null
  w.navigate(SCOPE + 'p/doc-1').response.then((r) => { to = r.headers.get('Location') })
  await w.tick(2999)
  assert.equal(to, null)
  await w.tick(1)
  assert.equal(to, SCOPE + '#/r/' + encodeURIComponent(PAGE))
})

test('offline, a permanent link lands on the reader of the app shell that is saved: /app/ alone, else the root', async () => {
  const w = worker({})
  await w.put(SW.CACHES.pages, SCOPE + 'documents/a/page.html', docPage('doc-1', 'Mine.'), '"p"')
  await w.put(SW.CACHES.pages, SCOPE + 'app/', '<!doctype html><div id="root"></div>', '"a"')
  w.down = true
  assert.equal((await offlineAt(w, 'p/doc-1')).headers.get('Location'), SCOPE + 'app/#/r/documents%2Fa%2Fpage.html')
  assert.equal((await offlineAt(w, 'app/')).status, 200)
  await w.put(SW.CACHES.pages, SCOPE, '<!doctype html><div id="root"></div>', '"r"')
  assert.equal((await offlineAt(w, 'p/doc-1')).headers.get('Location'), SCOPE + '#/r/documents%2Fa%2Fpage.html')
})

test('offline, a permanent link to a lesson saved under its old address opens that copy', async () => {
  const w = worker({})
  await w.put(SW.CACHES.pages, SCOPE + 'lessons/2026-01-02_x/', docPage('2026-01-02_x', 'Lesson.'), '"l"')
  w.down = true
  const r = await offlineAt(w, 'p/2026-01-02_x')
  assert.equal(r.status, 302)
  assert.equal(r.headers.get('Location'), SCOPE + '#/r/lessons%2F2026-01-02_x%2F')
})

test('offline, a link to a folder opens its saved index.html, the query kept', async () => {
  const w = worker({})
  await w.put(SW.CACHES.pages, SCOPE + 'documents/lessons/2026-01-02_x/index.html', docPage('2026-01-02_x', 'Lesson.'), '"l"')
  w.down = true
  const r = await offlineAt(w, 'documents/lessons/2026-01-02_x/?theme=dark')
  assert.equal(r.status, 302)
  assert.equal(r.headers.get('Location'), SCOPE + 'documents/lessons/2026-01-02_x/index.html?theme=dark')
  assert.notEqual((await offlineAt(w, 'documents/lessons/2026-01-03_y/')).status, 302)
})

test('offline, a permanent link with no saved page, or the template placeholder id, shows the offline page', async () => {
  const w = worker({})
  await w.put(SW.CACHES.pages, SCOPE + 'documents/a/draft.html', docPage('report-slug'), '"d"')
  w.down = true
  for (const p of ['p/unknown', 'p/report-slug']) {
    const r = await offlineAt(w, p)
    assert.equal(r.status, 503, p)
    assert.match(await r.text(), /Offline/, p)
  }
})

test('offline, a permanent link whose id two saved addresses share (a page moved) opens the newer copy', async () => {
  const w = worker({})
  // saved under its new address first and its old one last, so the order of saving does not decide
  await w.put(SW.CACHES.pages, SCOPE + 'documents/b/moved.html', docPage('moved', 'New.'), '"n"', undefined, 'Tue, 08 Dec 2026 10:00:00 GMT')
  await w.put(SW.CACHES.pages, SCOPE + 'documents/a/moved.html', docPage('moved', 'Old.'), '"o"', undefined, 'Mon, 07 Dec 2026 10:00:00 GMT')
  w.down = true
  const r = await offlineAt(w, 'p/moved')
  assert.equal(r.status, 302)
  assert.equal(r.headers.get('Location'), SCOPE + '#/r/documents%2Fb%2Fmoved.html')
})

test('offline, two saved copies of one id with no date to tell them apart show the offline page', async () => {
  const w = worker({})
  await w.put(SW.CACHES.pages, SCOPE + 'documents/a/one.html', docPage('shared'), '"1"')
  await w.put(SW.CACHES.pages, SCOPE + 'documents/b/two.html', docPage('shared'), '"2"')
  w.down = true
  assert.equal((await offlineAt(w, 'p/shared')).status, 503)
})

// The house and the command All pages of a page opened alone go to the root.
test('offline, the root goes to the phone entry point when only that shell is saved', async () => {
  const w = worker({})
  await w.put(SW.CACHES.pages, SCOPE + 'app/', 'phone shell')
  w.down = true
  const got = await w.request(SCOPE, { mode: 'navigate' })
  assert.deepEqual([got.status, got.headers.get('Location')], [302, SCOPE + 'app/'])
  assert.equal((await w.request(SCOPE + PAGE, { mode: 'navigate' })).status, 503) // a page not saved stays an error
  await w.put(SW.CACHES.pages, SCOPE, 'root shell')
  assert.equal((await w.request(SCOPE, { mode: 'navigate' })).body, 'root shell')
})

test('offline, the root stays an error when no shell is saved', async () => {
  const w = worker({})
  w.down = true
  assert.equal((await w.request(SCOPE, { mode: 'navigate' })).status, 503)
})
