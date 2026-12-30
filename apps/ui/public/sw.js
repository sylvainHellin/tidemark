/* Tidemark service worker: the app and its pages come from the server, and every page saved before stays readable
   when the server does not answer.
   Served by the server at the app root (/sw.js, Cache-Control no-cache), so its scope covers the app,
   /app/ and every page under a root, including the pages the app shows in its same-origin iframe.

   Which request gets which strategy (strategy() below, tested in tests/sw.test.mjs):
     assets/*, app/assets/*         Vite's content-hashed files: cache first
     the app shell, pages           network first, asked with the saved copy's ETag (If-None-Match); the saved copy when it
                                    is current (304), when the server fails or cannot be reached, or when the whole
                                    file has not come within 3 s (WAIT, each request its own); a later answer is saved
                                    for the next open. A page the server says is gone (404, 410) is no longer saved
                                    (forget). A new shell is saved after the files it names (save), and older builds'
                                    files are then deleted (prune)
     _template/*, lessons/_assets/*, same-origin images, fonts, CSS, JS
                                    stale-while-revalidate: the saved copy at once, then a background request with its
                                    ETag, so the next open is current; a reload asks the network first
     a page a browser tab asks for  a document that goes on to the app's reader on it (intoApp), as the server's does,
                                    and without asking the server, which cannot tell the worker's request from a fetch.
                                    The reader's frame then asks for the page itself, as below
     p/<id> (a permanent link)      the server's redirect; without one within 3 s, one of the worker's own to the saved
                                    page whose data-doc-id is id (the newest copy of a page saved under two addresses,
                                    permalinkTarget)
     lessons/<slug>/ (an old link)  as a page; offline and not saved itself, a redirect to the saved page whose
                                    data-doc-id is the slug (savedLesson)
     api/items, api/projects        network first as the pages are, so the list shows on a train
     PATCH and POST on api/items/*  the server's, never repeated; a page it changed is written into the saved list before the
                                    app has the answer, and into a list asked for before that and answered after
     api/theme.css                  stale-while-revalidate, also on a reload: the app shows nothing before it has it
     the rest of api/*, other methods, Range requests, media, other origins, a page's live reload fetch
     (X-Tidemark-Live header, review-sync.js), an earlier round of a page (?round=, with or without &compare=)
                                    never cached
   Messages from the app (an answer on the message port):
     {type: 'tidemark:prefetch', urls, budget}   Download for offline: pages with the template files and images they
                                                    reference; a page saved so is never evicted by auto below
     {type: 'tidemark:auto', urls, budget}       every Open page (urls, newest first): each page asked with its cached
                                                    ETag (304: nothing downloaded), two at a time, with what it references,
                                                    until the pages and files of the list pass budget (150 MB), the rest not
                                                    saved; then the pages this saved before that are no longer in urls, or
                                                    are past the budget, are evicted with the files they added that no saved
                                                    page still uses (a page it could not reach keeps its copy, and a page
                                                    opened in the app is never evicted)
     {type: 'tidemark:auto-stop'}                the switch turned off: the run going on asks for nothing more, still
                                                    evicts the pages no longer in its urls, and answers {stopped: true}
     {type: 'tidemark:reset'}                    Reset offline data: waits for the writes going on, deletes the caches and
                                                    answers {ok: true}; what was asked for before is not saved after
     {type: 'tidemark:claim'}                    control the app that loaded without it (after a reset)
     {type: 'tidemark:warm', urls}               what the app loaded before this worker controlled it, a page after the files it loads
                                                    (3 s at most), with those missing from a copy saved before
     {type: 'tidemark:cached'}                   the pages that are saved, {urls: [...]}
     {type: 'tidemark:probe'}                    asks the server for healthz, 3 s at most, and answers {online}: sent by the app
                                                    every few seconds while it shows offline, since a request that is never
                                                    answered, in an app left alone, would leave it so
   Network state changes are posted as {type: 'tidemark:net', online}, a page put in the cache as
   {type: 'tidemark:saved', url}, the progress of auto as {type: 'tidemark:progress', done, total, running}, and
   {type: 'tidemark:lists'} when the app shows a saved list (api/items, api/projects) and should load both again: a
   different one came after the 3 s, or the server answers again after it was away.
   Bump VERSION when the cache layout changes: activate deletes every tidemark cache of another version, and the caches of the
   former name agent-pages. What v1 saved, whose layout is the same, is copied first: the app loaded from it does not ask for
   it to be saved again. The cache tidemark-reset, which the app makes when a worker did not take its reset, says not to. */
var TidemarkSW = (function () {
  'use strict'
  var VERSION = 'v2' // v1's worker does not know tidemark:reset and may save after one
  var CACHES = {
    assets: 'tidemark-assets-' + VERSION,
    pages: 'tidemark-pages-' + VERSION,
    api: 'tidemark-api-' + VERSION,
    meta: 'tidemark-meta-' + VERSION, // the record of what auto saved
  }
  var API = { 'api/items': 'network-first', 'api/projects': 'network-first', 'api/theme.css': 'swr' }
  var NEVER = { 'sw.js': 1, healthz: 1, 'index.json': 1 }
  var STATIC = /\.(css|js|mjs|png|jpe?g|gif|webp|avif|svg|ico|bmp|woff2?|ttf|otf|webmanifest)$/i
  var PAGE = /\.html?$/i
  var MEDIA = /\.(mp4|m4v|mov|webm|ogv|mp3|m4a|aac|wav|ogg|oga|flac)$/i
  var NETWORK = { kind: 'network' }
  var WAIT = 3000 // how long a network-first request may take before the saved copy answers

  /* An earlier round (<page>?round=N, ?round=M&compare=N): the server's copy, never cached. */
  function isRound(u) {
    return /(^|&)round=/.test(u.search.slice(1))
  }
  /* A round or a compare view (<page>?compare=N, saved under its own URL like any page): a page of its own, never
     answered with the live page's cached copy, which would show the live page under the view's URL. */
  function isView(u) {
    return /(^|&)(round|compare)=/.test(u.search.slice(1))
  }

  /* The address of a page, or of the folder of one, by its path below the scope; not the app's own, a permanent link
     or a file of the template. */
  function isPage(rel) {
    return (rel.endsWith('/') || PAGE.test(rel)) && !/^((app\/)?(index\.html)?$|(p|api|app|assets|_template|lessons\/_assets)\/)/.test(rel)
  }

  /* r: {url, method, range (a Range header), mode, cache (the request's cache mode), live (an X-Tidemark-Live
     header), dest (its destination: document for a browser tab)}; scope: the registration's scope. */
  function strategy(r, scope) {
    var change = r.method === 'PATCH' || r.method === 'POST'
    if ((r.method !== 'GET' && !change) || r.range || r.live) return NETWORK
    var u, s
    try {
      u = new URL(r.url)
      s = new URL(scope)
    } catch {
      return NETWORK
    }
    if (u.origin !== s.origin || u.pathname.indexOf(s.pathname) !== 0) return NETWORK
    var rel = u.pathname.slice(s.pathname.length)
    if (change) return /^api\/items(\/|$)/.test(rel) ? { kind: 'change', cache: CACHES.api, key: s.href + 'api/items' } : NETWORK
    if (r.dest === 'document' && isPage(rel)) return { kind: 'into-app' }
    if (isRound(u)) return NETWORK
    var key = u.origin + u.pathname + u.search
    var fresh = r.cache === 'no-cache' || r.cache === 'reload' || r.cache === 'no-store'
    var base = { cache: CACHES.pages, key: key, notify: false, shell: false }
    function by(kind, extra) {
      var o = { kind: kind }
      for (var k in base) o[k] = base[k]
      for (k in extra || {}) o[k] = extra[k]
      return o
    }
    if (rel.indexOf('p/') === 0) { // a permanent link, its id as the server accepts it (reports.py PAGE_ID_RE)
      var id = /^p\/([A-Za-z0-9][A-Za-z0-9._~-]{0,199})$/.exec(rel)
      return id ? { kind: 'permalink', cache: CACHES.pages, key: key, id: id[1], notify: false, shell: false } : NETWORK
    }
    if (NEVER[rel]) return NETWORK
    if (rel.indexOf('api/') === 0) {
      return API[rel] ? { kind: API[rel], cache: CACHES.api, key: key, notify: false, shell: false } : NETWORK
    }
    if (/^(app\/)?assets\//.test(rel)) return { kind: 'cache-first', cache: CACHES.assets, key: key, notify: false, shell: false }
    if (rel === '' || rel === 'index.html') return by('network-first', { key: s.origin + s.pathname, notify: true, shell: true })
    if (rel === 'app/' || rel === 'app/index.html') return by('network-first', { key: s.origin + s.pathname + 'app/', notify: true, shell: true })
    if (MEDIA.test(rel)) return NETWORK
    if (r.mode === 'navigate' || rel.endsWith('/') || PAGE.test(rel)) return by('network-first', { notify: true })
    if (STATIC.test(rel)) return by(fresh ? 'network-first' : 'swr')
    return NETWORK
  }

  function attrs(tag) {
    var out = {}, m, re = /([\w:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))/g
    while ((m = re.exec(tag))) out[m[1].toLowerCase()] = (m[2] != null ? m[2] : m[3] != null ? m[3] : m[4]).replace(/&amp;/g, '&')
    return out
  }

  function resolve(list, ref, base) {
    ref = (ref || '').trim()
    if (!ref || /^(data|blob|javascript|mailto|about):/i.test(ref)) return
    var u
    try {
      u = new URL(ref, base)
    } catch {
      return
    }
    if (u.origin !== new URL(base).origin || MEDIA.test(u.pathname)) return
    u.hash = ''
    if (list.indexOf(u.href) < 0) list.push(u.href)
  }

  /* The same-origin files a page loads (stylesheets, scripts, icons, the manifest, images, posters), not the pages it links.
     Tags inside a script's text or a comment are not loaded as such (the app shell writes its theme link from JS). */
  function refsOf(html, base) {
    var out = [], m, re = /<(link|script|img|source|video|input)\b[^>]*>/gi
    html = String(html).replace(/(<script\b[^>]*>)[\s\S]*?<\/script\s*>/gi, '$1</script>').replace(/<!--[\s\S]*?-->/g, '')
    while ((m = re.exec(html))) {
      var tag = m[1].toLowerCase(), a = attrs(m[0])
      if (tag === 'link') {
        if (/(^|\s)(stylesheet|icon|apple-touch-icon|manifest|preload|modulepreload|mask-icon)(\s|$)/i.test(a.rel || '')) resolve(out, a.href, base)
      } else if (tag === 'video') resolve(out, a.poster, base)
      else {
        resolve(out, a.src, base)
        ;(a.srcset || '').split(',').forEach(function (c) { resolve(out, c.trim().split(/\s+/)[0], base) })
      }
    }
    return out
  }

  /* The files a stylesheet loads: url(...) and @import, relative to the stylesheet. */
  function cssRefs(css, base) {
    var out = [], m, re = /url\(\s*(?:"([^"]*)"|'([^']*)'|([^)'"]*))\s*\)|@import\s+(?:"([^"]*)"|'([^']*)')/gi
    while ((m = re.exec(css))) resolve(out, m[1] || m[2] || m[3] || m[4] || m[5], base)
    return out
  }

  /* The data-doc-id of a page's html tag, read from its start as the server does (reports.py DOC_ID_RE); null for none. */
  function docIdOf(html) {
    var m = /<html\b[^>]*?\bdata-doc-id\s*=\s*["']([^"']*)["']/i.exec(String(html).slice(0, 20000))
    return m ? m[1] : null
  }

  /* What a browser tab gets at a page's address, as from the server (app.py INTO_APP): a document that goes on to the
     app's reader on the page, the query and the section kept, with no history entry of its own. root: the scope. */
  function intoApp(root) {
    return '<!DOCTYPE html><meta charset="utf-8"><meta name="color-scheme" content="light dark"><title>Tidemark</title>' +
      '<script>var root = ' + JSON.stringify(root).replace(/</g, '\\u003c') + '; ' +
      'location.replace(root + "#/r/" + encodeURIComponent(location.href.slice(root.length)))</script>'
  }

  /* The cached app files ({name, text}) the shell still reaches, directly or through the CSS and JS it names. */
  function liveAssets(shell, files) {
    var keep = new Set(), texts = [shell], grew = true
    while (grew) {
      grew = false
      files.forEach(function (f) {
        if (keep.has(f.name) || !texts.some(function (t) { return t.indexOf(f.name) >= 0 })) return
        keep.add(f.name)
        if (f.text) texts.push(f.text)
        grew = true
      })
    }
    return keep
  }

  return { VERSION: VERSION, CACHES: CACHES, WAIT: WAIT, isRound: isRound, isView: isView, strategy: strategy, refsOf: refsOf, cssRefs: cssRefs, docIdOf: docIdOf, intoApp: intoApp, liveAssets: liveAssets }
})()

if (typeof self !== 'undefined' && typeof self.addEventListener === 'function' && self.registration) {
  ;(function () {
    var SW = TidemarkSW
    var scope = self.registration.scope
    var online = true
    /* The lists shown from the saved copy with no answer from the server since (key -> its turn). A request that began
       after that and is answered has the app load them again; one that began before says nothing new, so a slow server
       or a list that keeps failing is not asked in a loop. */
    var owed = new Map()
    var turn = 0

    /* Reset offline data. Every use of a cache goes through withCache, so that reset can wait for those going on (`using`)
       before it deletes the caches; meanwhile (closed) none is opened, which would create it again. What was asked for
       before the reset carries the `life` it began in (born; plan) and opens no cache after it, however late the answer. The worker then
       goes on as a new one would: a browser may keep it for the other tabs open on it, and for the app that loads again. */
    var using = new Set()
    var closed = false
    var life = 0
    var DRAIN = 3000 // a write whose body never ends is not waited for longer; it ends in the deleted cache
    function withCache(born, name, use) {
      if (closed || born !== life) return Promise.reject(new Error('The offline data is being reset'))
      var job = caches.open(name).then(use)
      var done = job.catch(function () {}).then(function () { using.delete(done) })
      using.add(done)
      return job
    }
    function reset() {
      closed = true
      if (autoHalt) autoHalt()
      return Promise.race([Promise.all(Array.from(using)), new Promise(function (r) { setTimeout(r, DRAIN) })]).then(function () {
        return caches.keys()
      }).then(function (names) {
        return Promise.all(names.filter(function (n) { return n.indexOf('tidemark-') === 0 }).map(function (n) { return caches.delete(n) }))
      }).then(function () { return { ok: true } }).finally(function () {
        life++
        closed = false
      })
    }
    function plan(req) {
      var s = SW.strategy(req, scope)
      s.life = life
      s.began = ++turn
      return s
    }

    /* The saved copies deleted while the worker runs (address -> the turn of the deletion): the answer to a request that
       began before is not saved. A page has one address under any query, a round or compare view its own. */
    var deleted = new Map()
    function addressOf(url) {
      var u = new URL(url)
      return SW.isView(u) ? url : u.origin + u.pathname
    }

    function cacheable(res) {
      return !!res && res.status === 200 && res.type === 'basic' && !res.redirected
    }
    function strategyOf(req) {
      return plan({ url: req.url, method: req.method, range: req.headers.has('range'), mode: req.mode, cache: req.cache,
        live: req.headers.has('x-tidemark-live'), dest: req.destination })
    }
    function post(msg) {
      return self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (cs) {
        cs.forEach(function (c) { c.postMessage(msg) })
      })
    }
    function net(ok) {
      if (ok === online) return
      online = ok
      post({ type: 'tidemark:net', online: ok })
    }
    function fetchNet(input, init) {
      var began = ++turn
      return fetch(input, init).then(
        function (res) {
          net(true)
          if (Array.from(owed.values()).some(function (t) { return t < began })) {
            owed.clear()
            post({ type: 'tidemark:lists' })
          }
          return res
        },
        function (e) { net(false); throw e },
      )
    }
    /* Whether the server answers now. The lists on screen, if the saved ones, are then loaded again, each only once until
       it comes in time (probed): a server that is quick here and slow with a list is not asked for it in a loop. */
    var probed = new Set()
    function probe() {
      var stop = new AbortController()
      setTimeout(function () { stop.abort() }, SW.WAIT) // or the requests of a dead connection pile up
      return fetch(new URL('healthz', scope).href, { cache: 'no-store', signal: stop.signal }).then(function (res) { return res.ok }, function () { return false }).then(function (ok) {
        net(ok)
        if (ok && Array.from(owed.keys()).some(function (k) { return !probed.has(k) })) {
          owed.forEach(function (t, k) { probed.add(k) })
          owed.clear()
          post({ type: 'tidemark:lists' })
        }
        return { online: ok }
      })
    }
    function lookup(s) {
      if (closed || s.life !== life) return Promise.resolve(undefined)
      return withCache(s.life, s.cache, function (c) {
        return c.match(s.key).then(function (hit) {
          if (hit || s.cache !== SW.CACHES.pages || SW.isView(new URL(s.key))) return hit
          // the page under another query, never a round or compare view of it (an older worker may have cached one),
          // and never for a view (a compare view not saved yet goes to the server, not to the live page's copy)
          return c.keys(s.key, { ignoreSearch: true }).then(function (keys) {
            var other = keys.filter(function (k) { return !SW.isView(new URL(k.url)) })[0]
            return other ? c.match(other) : undefined
          })
        })
      })
    }
    function store(s, res, missing) { // missing: only where no copy is saved by now
      if (!cacheable(res)) return Promise.resolve(false)
      var copy = res.clone()
      return copy.clone().blob().then(function () { // the whole file first, so that nothing is deleted while it comes
        return withCache(s.life, s.cache, function (c) {
          if (deleted.get(addressOf(s.key)) > s.began) throw new Error('Deleted since')
          if (!missing) return c.put(s.key, copy)
          return c.match(s.key).then(function (there) { return there || c.put(s.key, copy) })
        })
      }).then(function () {
        if (s.notify && !s.shell) post({ type: 'tidemark:saved', url: s.key })
        return true
      }, function () { return false })
    }
    function offlinePage() {
      var body = '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">' +
        '<title>Offline</title><body style="font:15px/1.5 system-ui,sans-serif;max-width:32rem;margin:4rem auto;padding:0 1.25rem;color:#555">' +
        '<p><b>Offline.</b> This page was not saved on this device: open it once with a connection, or use Download for offline.</p>'
      return new Response(body, { status: 503, headers: { 'Content-Type': 'text/html; charset=utf-8' } })
    }
    function fail(req) {
      return req.mode === 'navigate' ? offlinePage() : Response.error()
    }

    /* The app's files the shell reaches stay; older builds' files go (only under the shell's own assets/ folder). */
    function prune(shell, html) {
      var dir = new URL('assets/', shell.key).href
      return withCache(shell.life, SW.CACHES.assets, function (c) {
        return c.keys().then(function (keys) {
          var mine = keys.filter(function (k) { return k.url.indexOf(dir) === 0 })
          return Promise.all(mine.map(function (k) {
            var name = k.url.slice(dir.length)
            if (!/\.(css|js|mjs)$/.test(name)) return { name: name, req: k }
            return c.match(k).then(function (r) { return r ? r.text() : '' }).then(function (t) { return { name: name, text: t, req: k } })
          })).then(function (files) {
            var keep = SW.liveAssets(html, files)
            return Promise.all(files.filter(function (f) { return !keep.has(f.name) }).map(function (f) { return c.delete(f.req) }))
          })
        })
      })
    }

    /* The files a new shell names, cached before the shell itself, so the new version also works offline.
       Only a hashed asset (cache-first) the new build needs and cannot get fails the update; the rest is best effort. */
    function cacheShellFiles(shell, html) {
      return Promise.all(SW.refsOf(html, shell.key).map(function (u) {
        var s = plan({ url: u, method: 'GET' })
        s.life = shell.life
        if (s.kind === 'network') return true
        var job = lookup(s).then(function (hit) {
          return hit || fetch(u).then(function (res) {
            if (!cacheable(res)) throw new Error('could not cache ' + u)
            return store(s, res).then(function (ok) {
              if (!ok) throw new Error('could not cache ' + u)
              return true
            })
          })
        })
        return s.kind === 'cache-first' ? job : job.catch(function () { return false })
      }))
    }

    /* The pages this device changed (url -> {turn, item}, the item as the server answered). A list asked for before a
       change gets it, whenever it comes; one asked for after is the server's. */
    var ITEMS = new URL('api/items', scope).href
    var changes = new Map()
    function overlay(res, began) { // res itself when it has nothing to change
      if (res.status !== 200 || !Array.from(changes.values()).some(function (c) { return c.turn > began })) return Promise.resolve(res)
      return res.clone().text().then(function (text) {
        var list = JSON.parse(text)
        list.items = list.items.map(function (i) {
          var c = changes.get(i.url)
          return c && c.turn > began ? c.item : i
        })
        return new Response(JSON.stringify(list), { headers: { 'Content-Type': 'application/json' } })
      })
    }
    /* The saved list is read and written by one at a time: a change and a late list would undo each other. read gives
       the list, changes made since `began` go in. */
    var writing = Promise.resolve()
    function saveList(s, began, read) {
      var job = writing.then(function () {
        return withCache(s.life, s.cache, function (c) {
          return read(c).then(function (res) {
            return res ? overlay(res, began).then(function (r) { return c.put(s.key, r) }).then(function () { return true }) : false
          })
        })
      }).catch(function () { return false })
      writing = job
      return job
    }
    function change(req, s) {
      return fetchNet(req).then(function (res) {
        if (!res.ok) return res
        return res.clone().text().then(function (text) {
          var d = JSON.parse(text), before = turn++
          ;(d.items || [d]).forEach(function (i) { changes.set(i.url, { turn: turn, item: i }) })
          return saveList(s, before, function (c) { return c.match(s.key) })
        }).catch(function () {}).then(function () { return res })
      })
    }

    /* Store what the server sent. A new app shell goes in after the files it names, so the saved app always opens
       offline: when one of them cannot be had, the shell saved before stays. */
    function save(s, res) {
      if (s.key === ITEMS && cacheable(res)) {
        var list = res.clone()
        return list.clone().blob().then(function () { return saveList(s, s.began, function () { return Promise.resolve(list) }) }, function () { return false })
      }
      if (!s.shell || !cacheable(res)) return store(s, res)
      var copy = res.clone()
      return res.clone().text().then(function (html) {
        return cacheShellFiles(s, html)
          .then(function () { return store(s, copy) })
          .then(function (ok) { return ok && prune(s, html) }) // not saved: the shell before still needs its files
      }).catch(function () {})
    }

    /* The saved copies of a page the server no longer has, those lookup() could answer with; a round or compare view goes
       alone. */
    function forget(s) {
      return withCache(s.life, s.cache, function (c) {
        deleted.set(addressOf(s.key), ++turn)
        if (SW.isView(new URL(s.key))) return c.delete(s.key)
        return c.keys(s.key, { ignoreSearch: true }).then(function (keys) {
          return Promise.all(keys.filter(function (k) { return !SW.isView(new URL(k.url)) }).map(function (k) { return c.delete(k) }))
        })
      }).catch(function () {})
    }

    /* The server's answer to whether the saved copy hit is current: a 304 when it is. A redirect is left to the browser,
       which refuses a followed one as the answer to a navigation. */
    function ask(s, hit, redirect) {
      var etag = hit.headers.get('ETag')
      return fetchNet(s.key, { headers: etag ? { 'If-None-Match': etag } : {}, cache: 'no-store', credentials: 'same-origin', redirect: redirect || 'follow' })
    }

    function revalidate(s, hit) {
      return ask(s, hit).then(function (res) { return store(s, res) }).catch(function () {})
    }

    /* The server's answer when it comes within SW.WAIT, else what saved() finds on this device, else the server's answer
       however late. asked: the request itself, settled once the response headers are here; only a server that has not
       sent those in time counts as away, a slow download does not. */
    function inTime(asked, answer, saved) {
      var late = false, heard = false
      asked.then(function () { heard = true }, function () {})
      var timer = new Promise(function (done) {
        setTimeout(function () { late = true; done(null) }, SW.WAIT)
      })
      return Promise.race([answer.catch(function () { return null }), timer]).then(function (res) {
        if (res) return res
        if (late && !heard) net(false)
        return saved().then(function (hit) { return hit || answer })
      })
    }

    /* Whether two answers hold different text; the server gives a list no ETag to tell. */
    function differ(a, b) {
      return Promise.all([a.text(), b.text()]).then(function (t) { return t[0] !== t[1] })
    }

    /* Asked with the saved copy's ETag; an answer that comes after the wait is still saved, for the next open, and the
       app loads its lists again when it was shown another one. */
    function networkFirst(e, s) {
      var req = e.request
      return lookup(s).then(function (hit) {
        if (!hit) return fetchNet(req).then(function (res) { e.waitUntil(save(s, res)); return res })
        var asked = ask(s, hit, req.redirect), shown = null // shown: a copy of the saved list the app was given
        var answer = asked.then(function (res) {
          if (!shown) probed.delete(s.key)
          if (res.status === 304 && shown) owed.delete(s.key)
          if (res.status === 304 || res.status >= 500) return hit
          if ((res.status === 404 || res.status === 410) && s.notify && !s.shell) e.waitUntil(forget(s))
          if (!cacheable(res)) return res
          return res.clone().blob().then(function () { // a connection lost halfway rejects: the saved copy answers
            if (shown) owed.delete(s.key)
            var newer = shown && differ(shown, res.clone())
            e.waitUntil(save(s, res).then(function (ok) { return ok && newer }).then(function (yes) {
              if (yes) return post({ type: 'tidemark:lists' })
            }))
            return res
          })
        })
        e.waitUntil(answer.catch(function () {}))
        return inTime(asked, answer, function () {
          if (s.cache === SW.CACHES.api) { // a list
            shown = hit.clone()
            owed.set(s.key, ++turn)
          }
          return Promise.resolve(hit)
        })
      })
    }

    /* A page the reader opened is the reader's: auto no longer evicts it (auto's own requests do not pass here). */
    function handle(e, s) {
      var res = serve(e, s)
      if (e.request.mode !== 'navigate' || !s.notify || s.shell) return res
      return res.then(function (r) {
        if (r && r.status === 200) e.waitUntil(updateAuto(s.life, function (rec) {
          if (!rec.pages[s.key]) return false
          delete rec.pages[s.key]
        }).catch(function () {}))
        return r
      })
    }

    /* Offline, the page a permanent link (s.id) leads to among the saved pages: the one whose data-doc-id is the id,
       with the link's query. A page that moved may be saved under its old and
       new address: the copy the server sent last (its Date header) wins. null when none is saved, when the copies'
       dates cannot tell them apart, and for the template's placeholder id report-slug, which the server refuses. */
    function permalinkTarget(s) {
      if (s.id === 'report-slug') return Promise.resolve(null)
      return cachedPages(s.life).then(function (saved) {
        return withCache(s.life, SW.CACHES.pages, function (c) {
          return Promise.all(saved.map(function (k) {
            return c.match(k).then(function (r) {
              var at = r && Date.parse(r.headers.get('Date') || '') || 0
              return (r ? r.text() : Promise.resolve('')).then(function (t) { return SW.docIdOf(t) === s.id ? { k: k, at: at } : null })
            })
          }))
        })
      }).then(function (found) {
        var pages = new Map() // address -> its newest saved copy's date
        found.forEach(function (f) {
          if (!f) return
          var page = f.k.split('?')[0]
          pages.set(page, Math.max(pages.get(page) || 0, f.at))
        })
        var best = null, tie = false
        pages.forEach(function (at, page) {
          if (!best || at > best.at) { best = { page: page, at: at }; tie = false } else if (at === best.at) tie = true
        })
        if (!best || tie) return null
        var to = new URL(best.page)
        to.search = new URL(s.key).search
        return to.href
      })
    }

    /* Offline, the saved index.html of the folder a link names, as the server redirects there, with the link's query;
       null when none is saved. */
    function savedIndex(s) {
      var to = new URL(s.key)
      if (!to.pathname.endsWith('/')) return Promise.resolve(null)
      to.pathname += 'index.html'
      var at = to.href
      to.search = ''
      return withCache(s.life, SW.CACHES.pages, function (c) { return c.match(to.href) }).then(function (r) { return r ? at : null })
    }

    /* Offline, the saved page an old lesson link (/lessons/<slug>/, its index.html) leads to: the one whose data-doc-id
       is the slug, as the server finds it; null for any other address. */
    function savedLesson(s) {
      var slug = /^lessons\/([^/]+)(\/(index\.html)?)?$/.exec(new URL(s.key).pathname.slice(new URL(scope).pathname.length))
      return slug ? permalinkTarget({ id: decodeURIComponent(slug[1]), key: s.key, life: s.life }) : Promise.resolve(null)
    }

    function serve(e, s) {
      var req = e.request
      if (s.kind === 'into-app') {
        return Promise.resolve(new Response(SW.intoApp(scope), { headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' } }))
      }
      if (s.kind === 'permalink') { // the server's redirect, else the worker's own, to a saved page
        var asked = fetchNet(req)
        return inTime(asked, asked, function () {
          return permalinkTarget(s).then(function (to) { return to ? Response.redirect(to, 302) : null })
        }).catch(function () { return fail(req) })
      }
      if (s.kind === 'cache-first') {
        return lookup(s).then(function (hit) {
          return hit || fetchNet(req).then(function (res) { e.waitUntil(store(s, res)); return res })
        }).catch(function () { return fail(req) })
      }
      if (s.kind === 'change') return change(req, s)
      if (s.kind === 'network-first') {
        return networkFirst(e, s).then(function (res) {
          return s.key === ITEMS ? overlay(res, s.began) : res
        }).catch(function () {
          if (s.key !== scope || req.mode !== 'navigate') return savedIndex(s).then(function (at) { return at || savedLesson(s) }).then(function (at) {
            return at ? Response.redirect(at, 302) : fail(req)
          }, function () { return fail(req) })
          var app = scope + 'app/' // the root, where a page's address leads: the phone entry point's app
          return withCache(s.life, SW.CACHES.pages, function (c) { return c.match(app) }).then(function (r) {
            return r ? Response.redirect(app, 302) : fail(req)
          }, function () { return fail(req) })
        })
      }
      return lookup(s).then(function (hit) {
        if (hit) {
          e.waitUntil(revalidate(s, hit.clone())) // a copy: the page reads hit's body before the server answers
          return hit
        }
        return fetchNet(req).then(function (res) { e.waitUntil(store(s, res)); return res }, function () { return fail(req) })
      })
    }

    function size(res) {
      var n = Number(res.headers.get('Content-Length'))
      return n > 0 ? Promise.resolve(n) : res.clone().blob().then(function (b) { return b.size })
    }

    /* The record: pages, the pages auto saved that were not in the cache before, each with the files it added
       ({pageUrl: [fileUrl]}); manual, the pages saved with Download ({pageUrl: 1}), which auto never takes back.
       Updates run one after the other; a change that returns false writes nothing, nor does one from
       before a reset (born, the life it began in). */
    var AUTO_KEY = new URL('.tidemark-auto.json', scope).href
    var autoQueue = Promise.resolve()
    function readAuto(born) {
      return withCache(born, SW.CACHES.meta, function (c) { return c.match(AUTO_KEY) })
        .then(function (r) { return r ? r.text().then(function (t) { return JSON.parse(t) }) : null })
        .catch(function () { return null })
        .then(function (r) {
          r = r && typeof r === 'object' ? r : {}
          if (r.pages && typeof r.pages === 'object') return { pages: r.pages, manual: r.manual || {} }
          var pages = {} // the first layout, {pageUrl: [fileUrl]}
          Object.keys(r).forEach(function (k) { if (Array.isArray(r[k])) pages[k] = r[k] })
          return { pages: pages, manual: {} }
        })
    }
    function updateAuto(born, change) {
      var job = autoQueue.then(function () {
        if (born !== life) return
        return readAuto(born).then(function (rec) {
          return Promise.resolve(change(rec)).then(function (r) {
            if (r === false) return
            var body = new Response(JSON.stringify(rec), { headers: { 'Content-Type': 'application/json' } })
            return withCache(born, SW.CACHES.meta, function (c) { return c.put(AUTO_KEY, body) })
          })
        })
      })
      autoQueue = job.catch(function () {})
      return job
    }

    /* Download pages for offline reading: each page fresh, then what it references (and what its CSS references),
       skipping what is cached already; stops adding once the new bytes would pass the budget.
       The pages are the reader's from now on: auto no longer evicts them. */
    function prefetch(urls, budget) {
      var out = { pages: 0, files: 0, bytes: 0, skipped: [], failed: [] }
      var seen = new Set(), keys = [], born = life
      budget = budget > 0 ? budget : 50e6
      function one(u, page) {
        if (closed || born !== life || seen.has(u)) return Promise.resolve(null)
        seen.add(u)
        var s = plan({ url: u, method: 'GET', mode: page ? 'navigate' : undefined })
        if (s.kind === 'network') return Promise.resolve(null)
        var known = page ? Promise.resolve(null) : lookup(s)
        return known.then(function (hit) {
          if (hit) return null
          return fetchNet(u, { cache: 'no-cache', credentials: 'same-origin' }).then(function (res) {
            if (!cacheable(res)) { out.failed.push(u); return null }
            return size(res).then(function (n) {
              if (out.bytes + n > budget) { out.skipped.push(u); return null }
              return store(s, res).then(function (ok) {
                if (!ok) { out.failed.push(u); return null }
                out.bytes += n
                if (page) out.pages++
                else out.files++
                var type = res.headers.get('Content-Type') || ''
                return /text\/(html|css)/.test(type) ? res.text().then(function (t) { return { url: u, type: type, text: t } }) : null
              })
            })
          })
        }).catch(function () { out.failed.push(u); return null })
      }
      function refs(doc) {
        if (!doc) return Promise.resolve()
        var list = /css/.test(doc.type) ? SW.cssRefs(doc.text, doc.url) : SW.refsOf(doc.text, doc.url)
        return list.reduce(function (p, u) {
          return p.then(function () { return one(u, false).then(refs) })
        }, Promise.resolve())
      }
      return urls.reduce(function (p, raw) {
        return p.then(function () {
          var u = new URL(raw, scope)
          u.hash = ''
          keys.push(u.href)
          return one(u.href, true).then(refs)
        })
      }, Promise.resolve()).then(function () {
        return updateAuto(born, function (rec) {
          keys.forEach(function (k) {
            delete rec.pages[k]
            rec.manual[k] = 1
          })
        }).catch(function () {})
      }).then(function () { return out })
    }

    /* Every Open page saved (tidemark:auto, see the top of the file). */
    var autoRunning = false
    var autoHalt = null // stops the run going on (tidemark:auto-stop)
    function autoSave(urls, budget) {
      if (autoRunning) return Promise.resolve({ busy: true })
      autoRunning = true
      budget = budget > 0 ? budget : 150e6
      var pages = []
      ;(urls || []).forEach(function (raw) {
        try {
          var u = new URL(raw, scope)
          u.hash = ''
          if (pages.indexOf(u.href) < 0) pages.push(u.href)
        } catch {
          /* not a URL */
        }
      })
      var out = { pages: pages.length, saved: 0, unchanged: 0, bytes: 0, notSaved: [], failed: [], evicted: [] }
      var counted = new Set(), seen = new Set(), added = {}, stop = false, halted = false, done = 0, next = 0, born = life
      /* the switch turned off: no new request; the pages not reached keep their copy (not notSaved, so not evicted) */
      autoHalt = function () {
        stop = halted = out.stopped = true
      }
      function progress(running) {
        post({ type: 'tidemark:progress', done: done, total: pages.length, running: running })
      }
      /* the bytes of u go into the list's total, once; false (and the run stops) when they would pass the budget */
      function count(u, n) {
        if (counted.has(u)) return true
        if (out.bytes + n > budget) {
          stop = true
          return false
        }
        counted.add(u)
        out.bytes += n
        return true
      }
      function files(list, owner) {
        return list.reduce(function (p, u) { return p.then(function () { return file(u, owner) }) }, Promise.resolve())
      }
      function file(u, owner) {
        if (stop || seen.has(u)) return Promise.resolve()
        seen.add(u)
        var s = plan({ url: u, method: 'GET' })
        if (s.kind === 'network') return Promise.resolve()
        return lookup(s).then(function (hit) {
          if (hit) return size(hit).then(function (n) { count(u, n) }) // saved already: it counts, nothing is asked
          return fetchNet(u, { cache: 'no-cache', credentials: 'same-origin' }).then(function (res) {
            if (!cacheable(res)) return
            return size(res).then(function (n) {
              if (!count(u, n)) return
              return store(s, res).then(function (ok) {
                if (!ok) return
                added[owner].push(s.key)
                if (/text\/css/.test(res.headers.get('Content-Type') || '')) return res.text().then(function (t) { return files(SW.cssRefs(t, u), owner) })
              })
            })
          })
        }).catch(function () {})
      }
      /* each page goes into the record as soon as it is saved, and the files it added once they are, so a run cut short
         (the browser stops an idle worker) still knows what it saved: a page new to the cache becomes auto's, one
         already auto's stays so, and one opened or saved with Download stays the reader's */
      function own(key, fresh) {
        return updateAuto(born, function (rec) {
          if (!fresh || rec.manual[key] || rec.pages[key]) return false
          rec.pages[key] = []
        }).catch(function () {})
      }
      function ownFiles(key) {
        var mine = added[key]
        if (!mine.length) return Promise.resolve()
        return updateAuto(born, function (rec) {
          var had = rec.pages[key]
          if (!had || rec.manual[key]) return false
          mine.forEach(function (f) { if (had.indexOf(f) < 0) had.push(f) })
        }).catch(function () {})
      }
      function page(u) {
        if (stop) {
          if (!halted) out.notSaved.push(u)
          return Promise.resolve()
        }
        var s = plan({ url: u, method: 'GET', mode: 'navigate' })
        if (s.kind === 'network' || s.shell) {
          out.failed.push(u)
          return Promise.resolve()
        }
        added[s.key] = []
        return lookup(s).then(function (hit) {
          if (halted) return null
          var etag = hit && hit.headers.get('ETag')
          return fetchNet(s.key, { headers: etag ? { 'If-None-Match': etag } : {}, cache: 'no-store', credentials: 'same-origin' }).then(function (res) {
            if (res.status === 304 && hit) {
              return size(hit).then(function (n) {
                if (!count(u, n)) {
                  out.notSaved.push(u) // past the budget: evicted below if auto saved it
                  return null
                }
                out.unchanged++
                return hit.text()
              })
            }
            if (!cacheable(res)) {
              out.failed.push(u)
              return null
            }
            return size(res).then(function (n) {
              if (!count(u, n)) {
                out.notSaved.push(u)
                return null
              }
              return store(s, res).then(function (ok) {
                if (!ok) {
                  out.failed.push(u)
                  return null
                }
                out.saved++
                return own(s.key, !hit).then(function () { return res.text() })
              })
            })
          })
        }).then(function (html) {
          if (html) return files(SW.refsOf(html, s.key), s.key)
        }).then(function () { return ownFiles(s.key) }, function () { out.failed.push(u) })
      }
      /* the pages auto saved that are no longer in the list, or still in it but past the budget this run, go, with the
         files they added that no saved page uses; a page that could not be reached (out.failed) keeps its copy */
      function evict(rec) {
        var open = new Set(pages), over = new Set(out.notSaved), failed = new Set(out.failed)
        var gone = Object.keys(rec.pages).filter(function (u) {
          return !rec.manual[u] && (!open.has(u) || (over.has(u) && !failed.has(u)))
        })
        if (!gone.length) return Promise.resolve()
        return withCache(born, SW.CACHES.pages, function (c) {
          return Promise.all(gone.map(function (u) { return c.delete(u) }))
            .then(function () { return cachedPages(born) })
            .then(function (left) {
              var keep = new Set()
              return Promise.all(left.map(function (u) {
                return c.match(u).then(function (r) { return r ? r.text() : '' }).then(function (t) {
                  SW.refsOf(t, u).forEach(function (f) { keep.add(f) })
                })
              })).then(function () {
                var css = []
                keep.forEach(function (f) { if (/\.css$/i.test(new URL(f).pathname)) css.push(f) })
                return Promise.all(css.map(function (f) {
                  return c.match(f).then(function (r) { return r ? r.text() : '' }).then(function (t) {
                    SW.cssRefs(t, f).forEach(function (x) { keep.add(x) })
                  })
                }))
              }).then(function () { return keep })
            })
            .then(function (keep) {
              var drop = []
              gone.forEach(function (g) {
                ;(rec.pages[g] || []).forEach(function (f) { if (!keep.has(f) && drop.indexOf(f) < 0) drop.push(f) })
                delete rec.pages[g]
                out.evicted.push(g)
              })
              return Promise.all(drop.map(function (f) { return c.delete(f) }))
            })
        })
      }
      progress(true)
      function lane() {
        if (next >= pages.length) return Promise.resolve()
        var u = pages[next++]
        return page(u).then(function () {
          done++
          progress(true)
        }).then(lane)
      }
      return Promise.all([lane(), lane()]).then(function () {
        return updateAuto(born, evict)
      }).then(function () { return out }).finally(function () {
        autoRunning = false
        autoHalt = null
        progress(false)
      })
    }

    /* What the app (and its iframe) loaded before this worker took control: cached now, mostly from the HTTP cache, with
       the files a page loads and those its CSS loads: a frame that was loading when the worker took over asks for them
       without the worker, and a page opened offline without a script of its head stays blank while the server is silent.
       So a page is saved after its files, or after SW.WAIT without those still on their way, which are saved when they
       come. What is saved already stays as it is, and only its missing files are fetched. */
    function warm(urls) {
      var born = life
      function one(u, seen) { // seen: the addresses asked for this one of urls, itself included
        if (seen.has(u)) return null
        seen.add(u)
        var s = plan({ url: u, method: 'GET', mode: PAGEISH(u) ? 'navigate' : undefined })
        s.life = born
        if (s.kind === 'network') return null
        return lookup(s).then(function (hit) {
          return Promise.resolve(hit || fetch(s.key, { credentials: 'same-origin' })).then(function (res) {
            function save() { return hit ? null : store(s, res, true) }
            var type = cacheable(res) && /text\/(html|css)/.exec(res.headers.get('Content-Type') || '')
            if (!type) return save()
            return res.clone().text().then(function (t) {
              var css = type[1] === 'css'
              var files = Promise.all((css ? SW.cssRefs(t, u) : SW.refsOf(t, u)).map(function (r) { return one(r, seen) }))
              var late = new Promise(function (r) { setTimeout(r, SW.WAIT) })
              return Promise.all([files, css ? save() : Promise.race([files, late]).then(save)])
            })
          })
        }).catch(function () {})
      }
      return Promise.all((urls || []).map(function (u) { return one(u, new Set()) }))
    }
    function PAGEISH(u) {
      var p = new URL(u).pathname
      return /\/$|\.html?$/i.test(p)
    }

    function cachedPages(born) {
      return withCache(born, SW.CACHES.pages, function (c) { return c.keys() }).then(function (keys) {
        return keys.map(function (k) { return k.url }).filter(function (u) {
          var s = plan({ url: u, method: 'GET' })
          return s.notify && !s.shell
        })
      })
    }

    /* The caches of every other version deleted: when this worker takes over, and each time the app starts, since the
       browser may keep an older worker for a tab still open on it, which goes on saving there. */
    function sweep() {
      var mine = Object.keys(SW.CACHES).map(function (k) { return SW.CACHES[k] })
      return caches.keys().then(function (names) {
        return Promise.all(names.filter(function (n) { return (n.indexOf('tidemark-') === 0 || n.indexOf('agent-pages-') === 0) && mine.indexOf(n) < 0 }).map(function (n) { return caches.delete(n) }))
      })
    }

    /* What v1 saved, where this worker has nothing of its own; one that cannot be copied is left out. */
    function adopt() {
      return caches.keys().then(function (names) {
        if (names.indexOf('tidemark-reset') >= 0) return
        return Promise.all(Object.keys(SW.CACHES).map(function (k) {
          var old = 'tidemark-' + k + '-v1'
          if (names.indexOf(old) < 0) return
          return Promise.all([caches.open(old), caches.open(SW.CACHES[k])]).then(function (c) {
            return c[0].keys().then(function (keys) {
              return Promise.all(keys.map(function (key) {
                return Promise.all([c[0].match(key), c[1].match(key)]).then(function (r) {
                  if (r[0] && !r[1]) return c[1].put(key, r[0])
                }).catch(function () {})
              }))
            })
          })
        }))
      }).catch(function () {})
    }

    self.addEventListener('install', function () {
      self.skipWaiting()
    })
    self.addEventListener('activate', function (e) {
      e.waitUntil(adopt().then(sweep).then(function () { return self.clients.claim() }))
    })
    self.addEventListener('fetch', function (e) {
      var s = strategyOf(e.request)
      if (closed) return
      if (s.kind !== 'network') e.respondWith(handle(e, s))
    })
    self.addEventListener('message', function (e) {
      var d = e.data || {}, port = e.ports && e.ports[0]
      var reply = function (v) { if (port) port.postMessage(v) }
      var job
      if (d.type === 'tidemark:reset') job = reset()
      else if (closed) job = Promise.reject(new Error('The offline data is being reset'))
      else if (d.type === 'tidemark:prefetch') job = prefetch(d.urls || [], d.budget)
      else if (d.type === 'tidemark:auto') job = autoSave(d.urls || [], d.budget)
      else if (d.type === 'tidemark:auto-stop') {
        var halt = autoHalt
        if (halt) halt()
        job = Promise.resolve({ stopped: !!halt })
      }
      else if (d.type === 'tidemark:probe') job = probe()
      else if (d.type === 'tidemark:claim') job = self.clients.claim()
      else if (d.type === 'tidemark:warm') job = warm(d.urls).then(function () { return { ok: true } })
      else if (d.type === 'tidemark:cached') job = sweep().then(function () { return cachedPages(life) }).then(function (urls) { return { urls: urls, online: online } })
      else return
      e.waitUntil(job.then(reply, function (err) { reply({ error: String((err && err.message) || err) }) }))
    })
  })()
}
