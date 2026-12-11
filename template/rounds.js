/* Round history: the Earlier rounds item of the More menu. At each Send to agent the server keeps a copy of the page
   file and the export it sent (a round, server/rounds.py); this item lists them and links to each one, which the
   server shows read-only at <page url>?round=N. The server puts this script and Rounds.page({api, page}) into the
   head of every page Send to agent serves (after agent-send.js, before report.js); a page opened as a file never loads it.
     Rounds.page(o)          boot: o.api (the API root), o.page (the page's id, as in POST /api/send)
     Rounds.rows(list)       pure: the dialog's rows from GET /api/rounds?page= (newest first): {n, href, label, meta,
                             exportHref}; the first is the latest
     Rounds.compareHref(n, m) pure: the compare view of round m (none or '': the live page) against round n,
                             ?round=m&compare=n or ?compare=n; Rounds.changesHref(n): round n against n-1, '' for 1
     Rounds.findUrl(q), Rounds.find(q)   the rounds whose page or export holds every word of q (GET
                             /api/rounds?page=&q=): {n, href, label, meta, hits: [{in: page|export, snippet}]}
     The dialog links the changes since the latest round, each round's changes from the one before, any two rounds
     (From and to selects, Compare) and finds words in every round (its search box lists the rounds that hold them).
     The item waits for report.js to build #bn-menu, goes right after Restore (which follows Clear all wherever the
     bar settings put it)
     and is hidden while the page has no round; opening the More menu asks again. A live update of the page
     (tidemark:live-update) builds a new More menu and drops the dialog: the item goes into the new menu. */
(function () {
  'use strict';
  if (window.Rounds) return;
  var boot = null, item = null, box = null, hooked = false;
  var ICON = '<svg class="i" viewBox="0 0 24 24"><path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/></svg>';

  function pad(x) { return (x < 10 ? '0' : '') + x; }
  function when(at) {
    var d = new Date(at * 1000);
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
  }
  function rows(list) {
    return (list || []).map(function (r, i) {
      return {
        n: r.n,
        href: '?round=' + r.n,
        label: 'Round ' + r.n + (i === 0 ? ' (latest)' : ''),
        meta: when(r.at),
        exportHref: boot ? boot.api + 'rounds/' + boot.page + '/' + r.n + '/export' : '',
      };
    });
  }
  function compareHref(from, to) {
    return to == null || to === '' ? '?compare=' + from : '?round=' + to + '&compare=' + from;
  }
  function changesHref(n) { return n > 1 ? compareHref(n - 1, n) : ''; }
  function findUrl(q) {
    return boot.api + 'rounds?page=' + encodeURIComponent(boot.page) + '&q=' + encodeURIComponent(q);
  }
  function list(q) {
    return fetch(q ? findUrl(q) : boot.api + 'rounds?page=' + encodeURIComponent(boot.page), { cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : { rounds: [] }; })
      .then(function (b) { return b.rounds || []; });
  }
  function find(q) {
    return list(q).then(function (rs) {
      return rs.map(function (r) {
        return { n: r.n, href: '?round=' + r.n, label: 'Round ' + r.n, meta: when(r.at),
                 hits: (r.hits || []).map(function (h) { return { in: h.in, snippet: h.snippet }; }) };
      });
    });
  }
  function refresh() {
    if (!item) return;
    list().then(function (rs) { item.hidden = rs.length === 0; }, function () { /* offline: keep it as it is */ });
  }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function link(parent, text, href) {
    var a = parent.appendChild(el('a', '', text));
    a.href = href;
    return a;
  }
  function row(ul, cls, x) {
    var li = ul.appendChild(el('li', cls));
    li.style.cssText = 'display:flex;gap:.75rem;align-items:baseline;padding:.3rem 0';
    link(li, x.label, x.href);
    li.appendChild(el('span', '', x.meta)).style.opacity = '.7';
    return li;
  }
  /* a select of the rounds (newest first), with a last option for the live page when `live` names it */
  function pick(cls, label, r, live) {
    var s = el('select', cls);
    s.setAttribute('aria-label', label);
    r.forEach(function (x) {
      var o = s.appendChild(el('option', '', 'round ' + x.n));
      o.value = String(x.n);
    });
    if (live) s.appendChild(el('option', '', live)).value = '';
    s.value = live ? '' : String(r[0].n);
    return s;
  }
  function show(rs) {
    if (!box) {
      box = el('dialog', 'tm-rounds');
      box.setAttribute('data-bn-ui', '');
      box.setAttribute('aria-label', 'Earlier rounds');
      box.style.cssText = 'max-width:32rem;width:calc(100% - 2rem);padding:1rem 1.25rem;border:1px solid;border-radius:8px;' +
        'font:15px/1.5 system-ui,sans-serif;background:Canvas;color:CanvasText';
      box.addEventListener('click', function (e) { if (e.target === box) box.close(); });
      document.body.appendChild(box);
    }
    box.textContent = '';
    box.appendChild(el('h2', 'bn-notoc', 'Earlier rounds')).style.cssText = 'font-size:1.1rem;margin:0 0 .5rem';
    var r = rows(rs);
    if (!r.length) box.appendChild(el('p', '', 'No round yet: each Send to agent keeps the page as it was sent.'));
    else {
      /* the live page against the latest round; any two rounds, or a round and the live page */
      var top = box.appendChild(el('p'));
      top.style.cssText = 'margin:0 0 .5rem';
      link(top, 'Changes since round ' + r[0].n, compareHref(r[0].n));
      var cmp = box.appendChild(el('p'));
      cmp.style.cssText = 'display:flex;flex-wrap:wrap;gap:.4rem;align-items:baseline;margin:0 0 .5rem';
      cmp.appendChild(el('span', '', 'From'));
      var from = cmp.appendChild(pick('tm-from', 'Compare from round', r, null));
      cmp.appendChild(el('span', '', 'to'));
      var to = cmp.appendChild(pick('tm-to', 'Compare to', r, 'the live page'));
      var go = link(cmp, 'Compare', '');
      var sync = function () { go.href = compareHref(from.value, to.value); };
      from.addEventListener('change', sync);
      to.addEventListener('change', sync);
      sync();
      /* words in a round's page or export: the server finds them (GET /api/rounds?page=&q=) */
      var q = box.appendChild(el('input'));
      q.type = 'search';
      q.placeholder = 'Find words in every round';
      q.setAttribute('aria-label', 'Find words in every round');
      q.style.cssText = 'width:100%;box-sizing:border-box;margin:0 0 .5rem;padding:.3rem .5rem;font:inherit';
    }
    var ul = box.appendChild(el('ul'));
    ul.style.cssText = 'list-style:none;margin:0;padding:0';
    var plain = function () {
      ul.textContent = '';
      r.forEach(function (x) {
        var li = row(ul, 'tm-row', x);
        var ch = changesHref(x.n);
        if (ch) link(li, 'changes', ch).title = 'What changed from round ' + (x.n - 1) + ' to round ' + x.n;
        link(li, 'export', x.exportHref);
      });
    };
    plain();
    if (q) {
      var seq = 0, timer = 0;
      q.addEventListener('input', function () {
        var v = q.value.trim(), mine = ++seq;
        clearTimeout(timer);
        if (!v) { plain(); return; }
        timer = setTimeout(function () {
          find(v).then(function (hs) {
            if (mine !== seq) return;
            ul.textContent = '';
            if (!hs.length) ul.appendChild(el('li', 'tm-none', 'No round holds every word.')).style.opacity = '.7';
            hs.forEach(function (x) {
              var li = row(ul, 'tm-hit', x);
              li.style.flexWrap = 'wrap';
              x.hits.forEach(function (h) {
                var s = li.appendChild(el('span', 'tm-snippet'));
                s.style.cssText = 'flex-basis:100%;font-size:.9em';
                s.appendChild(el('span', '', (h.in === 'export' ? 'export: ' : 'page: '))).style.opacity = '.7';
                s.appendChild(document.createTextNode(h.snippet));
              });
            });
          }, function () { /* offline: keep the list */ });
        }, 200);
      });
    }
    var close = box.appendChild(el('button', '', 'Close'));
    close.type = 'button';
    close.style.marginTop = '.75rem';
    close.addEventListener('click', function () { box.close(); });
    if (!box.open) box.showModal();
  }
  function open() {
    list().then(show, function () { show(null); });
  }
  function mount() {
    var menu = document.getElementById('bn-menu');
    if (!menu || item) return !!item;
    item = el('button', 'bn-mi');
    item.id = 'bn-rounds';
    item.type = 'button';
    item.setAttribute('role', 'menuitem');
    item.title = 'The page and the export as each Send to agent sent them, read-only';
    item.innerHTML = ICON + '<span class="t">Earlier rounds\u2026</span>';
    item.hidden = true;
    item.addEventListener('click', open);
    /* right after Restore cleared round, which follows Clear all wherever the bar settings put it */
    var restore = document.getElementById('bn-restore');
    menu.insertBefore(item, restore ? restore.nextSibling : menu.querySelector('.bn-menu-sep'));
    if (!hooked) {
      hooked = true;
      document.addEventListener('click', function (e) {
        if (e.target && e.target.closest && e.target.closest('#bn-more')) refresh();
      }, true);
      window.addEventListener('tidemark:live-update', function () {
        if (box && !box.isConnected) box = null;
        if (item && !item.isConnected) { item = null; start(); }
      });
    }
    refresh();
    return true;
  }
  function start() {
    if (mount()) return;
    var obs = new MutationObserver(function () { if (mount()) obs.disconnect(); });
    obs.observe(document.documentElement, { childList: true, subtree: true });
  }
  function page(o) {
    boot = o && typeof o.page === 'string' && o.page ? { api: o.api || '/api/', page: o.page } : null;
    if (!boot) return;
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
    else start();
  }
  window.Rounds = { page: page, rows: rows, compareHref: compareHref, changesHref: changesHref, findUrl: findUrl,
                    find: find };
})();
