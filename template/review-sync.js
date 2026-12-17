/* Review sync between devices: the server on the home server is the one store for what a reader types into a page.
   report.js keeps a page's answers, comments, notes and review rounds in localStorage
   (anno:<key>, anno:<key>:answers | :notes | :round | :prev, key = data-doc-id or the page's path). This file
   mirrors those keys to the server, which keeps them in <lessons>/_data/review/:
     TutorSync.page(opts)       a page the server serves: the server puts this script and a call with the stored state
                                into the page's head, before report.js, so the page starts from the newest state; then
                                it pushes every 1.5 s, when hidden or left, and pulls (reloading if needed) when it comes
                                back to the front, and at load when the app's service worker served it (its offline
                                copy may carry an older state). opts = {api, path: 'reviews/<id>' | 'lessons/<slug>/review',
                                state: {updated, data}, lesson, shared: [urls of other pages with the same data-doc-id]}
     TutorSync.pull(api, slug)  the library app (apps/ui), before a lesson page loads and when it comes back to the front;
                                resolves true when it changed what is stored on this device; for a lesson its frame
                                shows, it asks that page to catch up (the page reloads itself) and resolves false
     TutorSync.push(api, slug)  the app, after edits; for a lesson its frame shows, through that page (the page merges)
     TutorSync.follows()        whether the page catches up with its file by itself (live reload below runs and
                                report.js defined bn.liveUpdate); the app offers a reload only for a page that does not
   pull and push take an optional last argument `key`, the page's storage key, when it differs from the lesson slug.
   Last sync per page and device: localStorage tl-sync:<key> = {at: server time, sig: the data sent or received},
   the common base of the three-way merge when both sides changed. A push sends `at`; the server refuses it (409,
   {stale: true}) when another device saved since, and the device pulls and merges first.
   report.js keeps its own copy of the stored state and writes it back on every edit, so a page takes in a newer
   server state only when the reader is not typing, and reloads right after: until then it neither writes the
   storage nor pushes, and the meta keeps the old base for the merge. The same holds when another tab of this device
   (the page open twice, or the app beside it) writes the page's keys: the page stops pushing and, once the reader is
   not typing, merges what that tab stored with what was saved here since and reloads.
   The app never merges into the storage of a page its frame shows (report.js there would write its older copy
   back): its push and its pull for that key go through the page's own, which merges only as above.
   Accepted limitation: a comment saved while another device's newer save is pending (the reader was typing) reaches
   the server the next time the page is opened on this device; until then it stays in this device's storage. */
(function () {
  'use strict';
  if (window.TutorSync) return;
  // items: read or archived state of each data-item-id element, {id: {s: 'read' | 'archived', at}}
  var PARTS = { c: '', answers: ':answers', notes: ':notes', round: ':round', prev: ':prev', items: ':items' };
  var busy = {};
  var behind = {}; // key -> true: the server holds a newer state than this device's base (a push was refused)
  var pages = {}; // key -> {send, catchUp} of the page() running here for that key
  function key(k, part) { return 'anno:' + k + PARTS[part]; }
  function read(k) {
    var d = {};
    Object.keys(PARTS).forEach(function (p) {
      try { var v = localStorage.getItem(key(k, p)); if (v != null) d[p] = JSON.parse(v); } catch (e) {}
    });
    return d;
  }
  function write(k, d) {
    Object.keys(PARTS).forEach(function (p) {
      try { if (d[p] == null) localStorage.removeItem(key(k, p)); else localStorage.setItem(key(k, p), JSON.stringify(d[p])); } catch (e) {}
    });
  }
  function meta(k) { try { return JSON.parse(localStorage.getItem('tl-sync:' + k)) || {}; } catch (e) { return {}; } }
  function setMeta(k, at, d) { try { localStorage.setItem('tl-sync:' + k, JSON.stringify({ at: at, sig: JSON.stringify(d) })); } catch (e) {} }
  function base(k) { try { return JSON.parse(meta(k).sig || 'null'); } catch (e) { return null; } }
  function empty(d) { return !Object.keys(d).length; }
  function same(a, b) { return JSON.stringify(a) === JSON.stringify(b); }
  function answered(a) { return !!a && ((a.choice && a.choice.length) || (a.text && String(a.text).trim()) || (a.other && String(a.other).trim())); }

  /* One item (a comment by id, an answer by question) seen by the base, the server and this device:
     gone from either side after the last sync = deleted there; changed on one side only = that side;
     changed on both = `pick`. Without a base nothing counts as deleted. */
  function three(b, s, l, pick) {
    if (b !== undefined && (s === undefined || l === undefined)) return undefined;
    if (s === undefined) return l;
    if (l === undefined) return s;
    if (b !== undefined && same(l, b)) return s;
    if (b !== undefined && same(s, b)) return l;
    return pick(s, l);
  }
  function byId(list) {
    var m = {};
    (list || []).forEach(function (c) { if (c && c.id) m[c.id] = c; });
    return m;
  }

  // Both sides changed since the last sync (base: what both had then, null when unknown).
  function merge(srv, loc, b) {
    srv = srv || {}; loc = loc || {}; b = b || null;
    var out = {}, k;
    var bc = b ? byId(b.c) : {}, sc = byId(srv.c), lc = byId(loc.c), order = [], seen = {};
    (srv.c || []).concat(loc.c || []).forEach(function (c) { if (c && c.id && !seen[c.id]) { seen[c.id] = 1; order.push(c.id); } });
    var cs = [];
    order.forEach(function (id) {
      var v = three(b ? bc[id] : undefined, sc[id], lc[id], function (s, l) { return l; });
      if (v) cs.push(v);
    });
    if (cs.length) out.c = cs;
    var ba = (b && b.answers) || {}, sa = srv.answers || {}, la = loc.answers || {}, ans = {};
    var qs = {};
    for (k in sa) qs[k] = 1;
    for (k in la) qs[k] = 1;
    for (k in qs) {
      var a = three(b ? ba[k] : undefined, sa[k], la[k], function (s, l) { return answered(l) || !answered(s) ? l : s; });
      if (a) ans[k] = a;
    }
    if (Object.keys(ans).length) out.answers = ans;
    // Item states: per item as answers are; an item set back to unread has no entry, so it counts as deleted.
    var bi = (b && b.items) || {}, si = srv.items || {}, li = loc.items || {}, its = {}, ids = {};
    for (k in si) ids[k] = 1;
    for (k in li) ids[k] = 1;
    for (k in ids) {
      var it = three(b ? bi[k] : undefined, si[k], li[k], function (s, l) { return (s.at || 0) > (l.at || 0) ? s : l; });
      if (it) its[k] = it;
    }
    if (Object.keys(its).length) out.items = its;
    var bn = ((b && b.notes) || '').trim(), sn = (srv.notes || '').trim(), ln = (loc.notes || '').trim(), n;
    if (b && ln === bn) n = sn;
    else if (b && sn === bn) n = ln;
    else n = !sn ? ln : !ln ? sn : sn.indexOf(ln) >= 0 ? sn : ln.indexOf(sn) >= 0 ? ln : sn + '\n\n' + ln;
    if (n) out.notes = n;
    var r = (loc.round && loc.round.sent) ? loc.round : (srv.round || loc.round);
    if (r) out.round = r;
    var pv = (srv.prev && loc.prev) ? ((srv.prev.at || 0) > (loc.prev.at || 0) ? srv.prev : loc.prev) : (srv.prev || loc.prev);
    if (pv) out.prev = pv;
    return out;
  }

  function req(api, path, opts) {
    return fetch(api + path, Object.assign({ cache: 'no-store' }, opts || {})).then(function (r) {
      if (r.ok) return r.json();
      var e = new Error('review sync ' + r.status);
      e.status = r.status;
      if (r.status !== 409) throw e;
      return r.json().then(function (b) { e.stale = !!(b && b.stale); throw e; }, function () { throw e; });
    });
  }
  function lessonPath(slug) { return 'lessons/' + encodeURIComponent(slug) + '/review'; }

  function pushTo(api, path, k, keepalive) {
    if (busy[k]) return Promise.resolve(false);
    var d = read(k), s = JSON.stringify(d), m = meta(k);
    if (s === (m.sig || '{}')) return Promise.resolve(false);
    busy[k] = true;
    var body = JSON.stringify({ data: d, at: m.at || 0 });
    return req(api, path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: body, keepalive: !!keepalive })
      .then(function (r) { setMeta(k, r.updated, d); return true; })
      .catch(function (e) { if (e && e.stale) behind[k] = true; return false; })
      .then(function (x) { busy[k] = false; return x; });
  }

  /* Bring the server's state into this device's storage. 'same' when nothing changed here,
     'wrote' when it changed what is stored, 'merged' when both sides changed (a push follows). */
  function apply(k, srv) {
    var m = meta(k), loc = read(k), sd = (srv && srv.data) || {};
    var dirty = JSON.stringify(loc) !== (m.sig || '{}');
    var newer = ((srv && srv.updated) || 0) > (m.at || 0);
    behind[k] = false;
    if (!newer) return dirty ? 'dirty' : 'same';
    if (!dirty || empty(loc)) {
      var changed = !same(loc, sd);
      write(k, sd); setMeta(k, srv.updated, sd);
      return changed ? 'wrote' : 'same';
    }
    write(k, merge(sd, loc, base(k)));
    setMeta(k, srv.updated, sd); // not yet sent: the next push uploads the merge
    return 'merged';
  }

  function pullFrom(api, path, k) {
    return req(api, path).then(function (srv) {
      var r = apply(k, srv);
      if (r === 'dirty') { pushTo(api, path, k); return false; }
      if (r === 'merged') return pushTo(api, path, k).then(function () { return true; });
      return r === 'wrote';
    }).catch(function () { return false; });
  }

  // The app's push: a refused one (another device saved since) pulls, merges and sends the merge.
  function pushMerge(api, path, k, keepalive) {
    return pushTo(api, path, k, keepalive).then(function (ok) {
      return ok || !behind[k] ? ok : pullFrom(api, path, k);
    });
  }
  // The TutorSync of a page in one of this window's frames (the app's reader) that runs page() for the key.
  function hostOf(k) {
    var fs = window.frames;
    for (var i = 0; fs && i < fs.length; i++) {
      try { var t = fs[i].TutorSync; if (t && t !== window.TutorSync && t.hosts && t.hosts(k)) return t; } catch (e) {}
    }
    return null;
  }
  function push(api, slug, keepalive, k) {
    if (!slug) return Promise.resolve(false);
    k = k || slug;
    var host = hostOf(k);
    if (!host) return pushMerge(api, lessonPath(slug), k, keepalive);
    // A frame copy without send (another version, as for catchUp below): the page there pushes on its own tick.
    if (typeof host.send !== 'function') return Promise.resolve(false);
    return Promise.resolve().then(function () { return host.send(k, keepalive); })
      .then(function (x) { return !!x; }, function () { return false; });
  }
  // The app's pull; for a page its frame shows, the page catches up itself (it waits while the reader types and
  // reloads when it took a newer state in), so the app has nothing to reload. A frame may run an older copy of
  // this file (the frame and the app load it from two URLs, two service-worker cache entries) without catchUp:
  // then nothing is pulled for that page, since writing its storage would be overwritten by report.js there.
  function pull(api, slug, k) {
    if (!slug) return Promise.resolve(false);
    k = k || slug;
    var host = hostOf(k);
    if (host) {
      if (typeof host.catchUp !== 'function') return Promise.resolve(false);
      return Promise.resolve().then(function () { return host.catchUp(k); })
        .then(function () { return false; }, function () { return false; });
    }
    return pullFrom(api, lessonPath(slug), k);
  }

  // The storage key report.js uses (docIdOf there).
  function pageKey() {
    var path = location.pathname || '';
    var id = document.documentElement.getAttribute('data-doc-id');
    return (!id || id === 'report-slug') ? path : id;
  }
  function editing() {
    var a = document.activeElement;
    return !!document.querySelector('.anno-pop') || !!(a && (a.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)));
  }

  /* Live reload: the server streams the revision of the page's file (GET <api>pages/events?url=, events hello,
     change and gone with data {rev}); a revision other than the one this copy shows fetches the page again
     (no-store, X-Tidemark-Live so the service worker never answers from its cache) and, when the answer's
     X-Tidemark-Revision is that revision, hands its HTML to window.bn.liveUpdate, which report.js defines to update
     the page in place. The hook may return a promise: the revision counts as shown once it resolves; a throw or a
     rejection logs and leaves it unshown (the next hello tries again), and no update starts while one runs.
     Without the hook it logs once and leaves the page alone; it never reloads, since the reader may be typing.
     TutorSync.follows() is true once the stream is set up (a live boot, EventSource, not file://) and the hook exists,
     and only while the page sits at the URL its boot was served for, never under a round or compare view (an older
     service worker answered those with the live page's cached copy, which then never catches up).
     A revision that fails to show (the fetch, its revision, or the hook) posts {type: 'tidemark:stale', url} to the
     app around the page (window.parent, same origin), which offers a reload (apps/ui/src/lib/page-hint.ts).
     Each revision the stream reports other than the last one seen fires tidemark:item on the window, shown or not:
     a Sent page is Open again once its file changed, and the app reloads its list on that event.
     Connections: the stream is held only while the page is visible (a hidden tab closes it; showing it again
     reconnects, and that hello catches up a change missed). Over HTTP/1.x the browser has six connections per host,
     so the pages of one origin share LIVE_SLOTS stream slots (navigator.locks, released when a tab hides or closes):
     a page takes the line (the lock tidemark-live-line, granted first come, first served), then a free slot or,
     all held, the first one freed, and only then lets the line go, so pages get slots in the order they asked; a
     page hidden while waiting leaves the line. Without navigator.locks (or AbortController) every visible page
     streams, with no cap. A stream the browser fails for good (readyState CLOSED: an HTTP error such as
     the 404 while the page is gone, or a proxy's 502 while the server is down) is reopened after a backoff of 2 s
     doubling up to 60 s, each wait cut at random to 75-100 %, and reset by the next hello; a connection dropped or
     refused at the network level stays CONNECTING and the browser retries it by itself, without that backoff. */
  var LIVE_SLOTS = 4, following = null; // the URL the live boot was served for, once its stream is set up
  // Calls granted(release) once this page holds a stream slot; returns cancel, which withdraws a request still
  // waiting (a slot already granted is let go by its release).
  function liveSlot(granted) {
    var locks = window.navigator && window.navigator.locks, Abort = window.AbortController, proto = '';
    try {
      var nav = window.performance && window.performance.getEntriesByType && window.performance.getEntriesByType('navigation')[0];
      proto = (nav && nav.nextHopProtocol) || '';
    } catch (x) { proto = ''; }
    if (/^h[23]/.test(proto) || !locks || typeof locks.request !== 'function' || typeof Abort !== 'function') {
      granted(function () {});
      return function () {};
    }
    var done = false, inLine = new Abort(), race = null, leave = null;
    function hold() { return new Promise(function (release) { granted(release); }); }
    // Only the page holding the line asks for a slot, so no page gets one before a page that asked earlier.
    locks.request('tidemark-live-line', { signal: inLine.signal }, function () {
      if (done) return;
      return new Promise(function (out) {
        leave = out;
        var i = 0;
        function waitForOne() { // all slots held: take the first one freed
          race = new Abort();
          var won = false;
          for (var j = 0; j < LIVE_SLOTS; j++) {
            locks.request('tidemark-live-' + j, { signal: race.signal }, function () {
              if (won || done) return; // two slots freed at once, or hidden meanwhile: let this one go
              won = true;
              race.abort();
              out();
              return hold();
            }).catch(function () {});
          }
        }
        (function next() { // a slot free now
          if (done) return;
          if (i >= LIVE_SLOTS) { waitForOne(); return; }
          locks.request('tidemark-live-' + i++, { ifAvailable: true }, function (lock) {
            if (!lock) { next(); return; }
            if (done) return;
            out();
            return hold();
          }).catch(function () {});
        })();
      });
    }).catch(function () {});
    return function cancel() {
      done = true;
      inLine.abort();
      if (race) race.abort();
      if (leave) leave();
    };
  }
  function live(api, o) {
    var doc = window.document;
    if (!o || !o.url || typeof window.EventSource !== 'function' || location.protocol === 'file:') return;
    following = o.url;
    var rev = o.rev, seen = o.rev, want = null, busy = false, told = false, failed = null;
    var es = null, release = null, cancel = null, timer = null, gen = 0, tries = 0, wanted = false;
    function visible() { return !doc || doc.visibilityState !== 'hidden'; }
    function update() {
      var hook = window.bn && window.bn.liveUpdate;
      if (typeof hook !== 'function') {
        if (!told) { told = true; console.info('tidemark: live reload: the page changed on disk; reload to see it (no bn.liveUpdate here)'); }
        return;
      }
      if (busy || !want || want === rev || want === failed) return;
      busy = true;
      var target = want;
      fetch(String(location.href).split('#')[0], { cache: 'no-store', credentials: 'same-origin', headers: { 'X-Tidemark-Live': '1' } })
        .then(function (r) {
          if (!r.ok) throw new Error('live reload: HTTP ' + r.status);
          var got = r.headers && r.headers.get('X-Tidemark-Revision');
          if (got !== target) throw new Error('live reload: got revision ' + got + ', not ' + target);
          return r.text();
        })
        .then(function (html) { return hook.call(window.bn, html); })
        .then(function () { rev = target; }, function (e) {
          failed = target;
          console.warn('tidemark: live reload: the new version was not shown:', e && e.message ? e.message : e);
          try {
            if (window.parent && window.parent !== window) {
              window.parent.postMessage({ type: 'tidemark:stale', url: String(location.href).split('#')[0] }, location.origin);
            }
          } catch (x) {}
        })
        .then(function () { busy = false; if (want !== target) update(); });
    }
    function on(e) {
      var d;
      try { d = JSON.parse(e.data); } catch (x) { return; }
      if (e.type === 'hello') { tries = 0; failed = null; }
      if (d && d.rev && d.rev !== seen) {
        seen = d.rev;
        try { window.dispatchEvent(new CustomEvent('tidemark:item')); } catch (x) {}
      }
      if (!d || !d.rev || d.rev === rev) return; // gone: nothing to show until the file comes back
      want = d.rev;
      update();
    }
    function stop() {
      gen++;
      if (timer) { clearTimeout(timer); timer = null; }
      if (es) { es.close(); es = null; }
      if (cancel) { cancel(); cancel = null; }
      if (release) { release(); release = null; }
      wanted = false;
    }
    function start() {
      if (wanted || !visible()) return;
      wanted = true;
      var g = ++gen;
      cancel = liveSlot(function (rel) {
        if (g !== gen) { rel(); return; }
        release = rel;
        es = new window.EventSource(api + 'pages/events?url=' + encodeURIComponent(o.url));
        es.addEventListener('hello', on);
        es.addEventListener('change', on);
        es.addEventListener('error', function () {
          if (g !== gen || !es || es.readyState !== 2) return; // CONNECTING: the browser retries by itself
          var wait = Math.min(60000, 2000 * Math.pow(2, tries++)) * (0.75 + Math.random() / 4);
          stop();
          timer = setTimeout(function () { timer = null; start(); }, Math.round(wait));
        });
      });
    }
    if (doc && doc.addEventListener) {
      doc.addEventListener('visibilitychange', function () { if (visible()) { if (!timer) start(); } else stop(); });
    }
    start();
  }

  function page(o) {
    var k = pageKey(), api = o.api || '/api/', path = o.path;
    live(api, o.live);
    if (o.shared && o.shared.length) {
      console.warn('tidemark: comments on this page stay on this device: its data-doc-id "' + k +
        '" is also used by ' + o.shared.join(', ') + '; give each page its own id');
      return;
    }
    var framed = window.parent !== window;
    // The app's service worker serves a page from its offline cache first, so the state in its head may be old:
    // nothing is pushed until the load-time pull has answered (a lesson in the app: the app pulled before loading it).
    var sw = window.navigator && window.navigator.serviceWorker;
    var waiting = !!(sw && sw.controller) && !(o.lesson && framed), pulling = false;
    // Another tab of this device (the page open twice, or the app's reader beside it) wrote this page's keys:
    // report.js here still holds the older copy and writes it back on the next edit. Until the reader is not typing,
    // nothing is pushed; then what the other tab stored is merged with what was saved here since, and the page reloads.
    // part -> {from: the value before the other tab's first change, to: its latest, mine: this page's save between}
    var foreign = null, partOf = {};
    Object.keys(PARTS).forEach(function (p) { partOf[key(k, p)] = p; });
    window.addEventListener('storage', function (e) {
      var p = e && partOf[e.key]; // only the data: a change to tl-sync:<key> alone leaves what report.js holds current
      if (!p || (e.storageArea && e.storageArea !== localStorage)) return;
      foreign = foreign || {};
      var f = foreign[p];
      if (!f) foreign[p] = { from: e.oldValue, to: e.newValue };
      else { if (e.oldValue !== f.to) f.mine = e.oldValue; f.to = e.newValue; }
    });
    function parse(v) { try { return v == null ? undefined : JSON.parse(v); } catch (x) { return undefined; } }
    // Resolves true when the other tab changed what this page shows (the page then has to reload).
    function absorb() {
      var f = foreign, loc = read(k), th = {}, bs = {}, mine = {}, changed = false;
      foreign = null;
      Object.keys(PARTS).forEach(function (p) {
        var x = f[p], now = localStorage.getItem(key(k, p));
        mine[p] = x && now === x.to && x.mine !== undefined ? parse(x.mine) : loc[p];
        if (x && x.from !== x.to) { changed = true; th[p] = parse(x.to); bs[p] = parse(x.from); }
        else { th[p] = bs[p] = mine[p]; }
      });
      if (!changed) return false;
      var out = merge(th, mine, bs);
      Object.keys(PARTS).forEach(function (p) { // a part the other tab left alone stays as saved here
        if (th[p] === mine[p]) { if (mine[p] == null) delete out[p]; else out[p] = mine[p]; }
      });
      if (!same(out, loc)) write(k, out);
      return true;
    }
    function send(keepalive) {
      if (waiting || behind[k] || foreign) return Promise.resolve(false);
      return pushTo(api, path, k, keepalive);
    }
    // Pull, and take a newer state in only while the reader is not typing (report.js would write its older copy
    // back over it); resolves true when the page has to reload to show what is stored now.
    function catchUp() {
      if (foreign) {
        if (editing()) return Promise.resolve(false);
        if (absorb()) { location.reload(); return Promise.resolve(true); } // the reloaded page syncs what is stored
      }
      pulling = true;
      return req(api, path).then(function (srv) {
        waiting = false;
        if (foreign) return false; // another tab wrote meanwhile: the next tick takes that in first
        var newer = ((srv && srv.updated) || 0) > (meta(k).at || 0);
        if (newer && editing()) { behind[k] = true; return false; }
        var r = apply(k, srv);
        if (r === 'dirty') send();
        return r === 'wrote' || r === 'merged'; // merged: the reloaded page pushes it
      }).catch(function () { waiting = false; return false; })
        .then(function (changed) { pulling = false; if (changed) location.reload(); return changed; });
    }
    pages[k] = { send: send, catchUp: function () { return pulling ? Promise.resolve(false) : catchUp(); } };
    if (o.state) {
      var r = apply(k, o.state); // before report.js reads the storage
      if (r === 'merged' || r === 'dirty') setTimeout(function () { send(); }, 0);
    }
    setInterval(function () {
      if (foreign) { if (!editing() && absorb()) location.reload(); }
      else if (!behind[k]) send();
      else if (!pulling && !editing()) catchUp();
    }, 1500);
    function back() {
      if (o.lesson && framed) return; // the app's reader asks the page to catch up when the app comes back
      if (!pulling) catchUp();
    }
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'hidden') send(true);
      else back();
    });
    window.addEventListener('pagehide', function () { send(true); });
    window.addEventListener('pageshow', function (e) { if (e && e.persisted) back(); });
    if (waiting) catchUp();
  }

  window.TutorSync = {
    pull: pull, push: push, read: read, merge: merge, page: page,
    hosts: function (k) { return !!pages[k]; },
    follows: function () {
      return !!following && location.pathname === following && !/(^|&)(round|compare)=/.test(location.search.slice(1)) &&
        typeof (window.bn && window.bn.liveUpdate) === 'function';
    },
    send: function (k, keepalive) { return pages[k] ? pages[k].send(keepalive) : Promise.resolve(false); },
    catchUp: function (k) { return pages[k] ? pages[k].catchUp() : Promise.resolve(false); }
  };
})();
