/* Round history: the Earlier rounds item of the More menu. At each Send to agent the server keeps a copy of the page
   file and the export it sent (a round, server/rounds.py); this item lists them and links to each one, which the
   server shows read-only at <page url>?round=N. The server puts this script and Rounds.page({api, page}) into the
   head of every page Send to agent serves (after agent-send.js, before report.js); a page opened as a file never loads it.
     Rounds.page(o)          boot: o.api (the API root), o.page (the page's id, as in POST /api/send)
     Rounds.rows(list)       pure: the dialog's rows from GET /api/rounds?page= (newest first): {n, href, label, meta,
                             exportHref}; the first is the latest
   The item waits for report.js to build #bn-menu, goes before its separator (with Send to agent, Export and Clear)
   and is hidden while the page has no round; opening the More menu asks again. */
(function () {
  'use strict';
  if (window.Rounds) return;
  var boot = null, item = null, box = null;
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
  function list() {
    return fetch(boot.api + 'rounds?page=' + encodeURIComponent(boot.page), { cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : { rounds: [] }; })
      .then(function (b) { return b.rounds || []; });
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
    var ul = box.appendChild(el('ul'));
    ul.style.cssText = 'list-style:none;margin:0;padding:0';
    r.forEach(function (x) {
      var li = ul.appendChild(el('li'));
      li.style.cssText = 'display:flex;gap:.75rem;align-items:baseline;padding:.3rem 0';
      var a = li.appendChild(el('a', '', x.label));
      a.href = x.href;
      li.appendChild(el('span', '', x.meta)).style.opacity = '.7';
      var ex = li.appendChild(el('a', '', 'export'));
      ex.href = x.exportHref;
    });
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
    document.addEventListener('click', function (e) {
      if (e.target && e.target.closest && e.target.closest('#bn-more')) refresh();
    }, true);
    refresh();
    return true;
  }
  function page(o) {
    boot = o && typeof o.page === 'string' && o.page ? { api: o.api || '/api/', page: o.page } : null;
    if (!boot) return;
    var start = function () {
      if (mount()) return;
      var obs = new MutationObserver(function () { if (mount()) obs.disconnect(); });
      obs.observe(document.documentElement, { childList: true, subtree: true });
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
    else start();
  }
  window.Rounds = { page: page, rows: rows };
})();
