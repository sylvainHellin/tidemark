/* Send to agent: the reader's comment export goes straight back to the agent session that wrote the page.
   The server puts this script and AgentSend.page({api, page, new}) into the head of every page it serves with the
   review layer (after review-sync.js, before report.js): page is the page's id (/api/items, POST /api/send), new
   whether the server can start a new agent. A page opened as a file never loads it, so it has no Send button.
     AgentSend.controller(hooks)  report.js, once the review layer is built; null when the page has nothing to send
                                  to (no AgentSend.page(), or no tidemark-session meta and no new agent).
                                  hooks = {markdown(), exportable(), copy(text, done(ok)), snapshot?(), sent(snap),
                                  change?(state), confirm?(done(yes))}: the export, whether there is one, the
                                  clipboard copy, the review as the export carries it (taken with the export) and the
                                  mark Export uses with it, and the dialog asking whether to start a new agent.
                                  sent(snap) runs only once the export went out: a live queue took it, a delivery
                                  started, or a copy succeeded; never for confirm, failed or a copy that failed.
       .view({btn, line, again, copy?})  one place showing the send: the button, its status line, the second button
                                  (Start a new agent) and the line's Copy button; every view shows the same state
       .copyAgain()               Copy, shown after any copy that failed (No's copy or the offline one): Esc is not
                                  user activation in Safari and Firefox, a click on Copy is; the line keeps its
                                  "use Download .md" until a copy succeeds
       .send()                    POST /api/send {page, id, markdown}; answers at once with a route, then
                                  GET /api/sends?page= every POLL_MS while the send is not final, paused while the
                                  tab is hidden; the line says how long a send not final has waited
       .startNew()                the same with new: true, offered when no live session holds the page and while a
                                  send waits for a pi that is away
       .copyExport()              the export to the clipboard and the line saying so: the No of the confirmation
       .again()                   what the second button offers now: startNew()
     AgentSend.exported()         the reader copied or downloaded the export (Export, Download, No's copy, the offline
                                  copy, Copy on the line): POST /api/items/<page>/sent lists the page as sent from
                                  now, open again once its file changes. A delivered send posts nothing, since the
                                  server marks it when the delivery starts. Works without a controller (a page with
                                  no session to send to still has an entry in the list).
   Each time the page's entry in the list may have changed (an export marked it, a delivery started), the page fires
   tidemark:item on its window; the app reloads its list on it, as on the page's live update (review-sync.js), so
   the status in its bar follows.
   Confirmation: when the server answers confirm (no live session holds the page; it started nothing) and can start a
   new agent, the page asks once per send, through hooks.confirm, "No live session holds this page. Start a new
   one?": yes is startNew(), no (also Escape and the default button) is copyExport(), so the reader pastes the export
   into the session they work in. Without the hook, the line and its Start a new agent button stay.
   The buttons are disabled while the post is out and while the send is claimed (an agent or the server took it and
   delivers it); while it is still pending, a click is a new send and the server cancels the pending one. The send id is made here: a retry after a lost answer (offline) reuses it, so the server
   stores one send; a click after a final state is a new send. The send in flight is kept in localStorage
   bn-send:<page> until it is final, so a reload picks its state up again. Offline, the export is copied to the
   clipboard as Export does. */
(function () {
  'use strict';
  if (window.AgentSend) return;
  var POLL_MS = 3000, MISSES = 3;
  var boot = null;

  function page(o) { boot = o && typeof o.page === 'string' && o.page ? { api: o.api || '/api/', page: o.page, new: !!o.new } : null; }
  function sessions() {
    var m = document.querySelector('meta[name="tidemark-session"], meta[name="agent-pages-session"]');
    return m ? String(m.getAttribute('content') || '').trim().split(/\s+/).filter(Boolean) : [];
  }
  function available() { return !!boot && (sessions().length > 0 || boot.new); }

  function itemChanged() {
    try { window.dispatchEvent(new CustomEvent('tidemark:item')); } catch (e) {}
  }
  function exported() {
    if (!boot) return;
    fetch(boot.api + 'items/' + encodeURIComponent(boot.page) + '/sent', { method: 'POST', cache: 'no-store', keepalive: true })
      .then(function (r) { if (r.ok) itemChanged(); }, function () {});
  }

  function short(id) { return String(id || '').split('-')[0]; }
  function where(r) {
    if (r.harness === 'herdr') return r.where ? 'herdr ' + r.where : 'herdr';
    if (r.harness === 'paseo') return r.where ? 'Paseo agent ' + short(r.where) : 'Paseo';
    if (r.harness === 'pi') return r.host ? 'pi on ' + r.host : 'pi';
    if (r.harness === 'amp') return r.host ? 'Amp on ' + r.host : 'Amp';
    if (r.where === 'agents reconnecting') return 'agents to reconnect';
    return r.where || 'the agent';
  }
  function waited(r, now) {
    var s = Math.floor(now - Number(r.created));
    if (!r.created || !(s >= 60)) return '';
    var m = Math.floor(s / 60);
    if (m < 60) return ' for ' + m + ' min';
    return ' for ' + Math.floor(m / 60) + ' h' + (m % 60 ? ' ' + (m % 60) + ' min' : '');
  }
  /* A send record (POST /api/send's answer, an entry of GET /api/sends) as one line: {text, state, final, offerNew,
     offer, confirm}; state is the record's (confirm for a route confirm), offer the second button: 'new' (Start a
     new agent) or ''; confirm says no live session holds the page and nothing started. A confirm on a page without
     session ids says the page records none. none and held, from records stored before the confirm route, read as
     confirm. now: seconds. */
  function describe(r, now) {
    var st = r.state, route = r.route, canNew = !!(boot && boot.new);
    if (now == null) now = Date.now() / 1000;
    if (st === 'confirm' || st === 'none' || st === 'held' || ((route === 'confirm' || route === 'none') && !st)) {
      var none = sessions().length ? 'No live session holds this page' : 'This page records no agent session';
      return { text: canNew ? none : none + ': use Export', state: 'confirm', final: true, offerNew: canNew, offer: canNew ? 'new' : '', confirm: true };
    }
    if (st === 'failed' || route === 'failed') return { text: 'Failed: ' + (r.error || 'no reason given'), state: 'failed', final: true, offerNew: false, offer: '' };
    if (st === 'started') return { text: 'Sent', state: st, final: true, offerNew: false, offer: '' };
    if (st === 'cancelled') return { text: 'Replaced by a newer send', state: st, final: true, offerNew: false, offer: '' };
    var text = route === 'live' ? 'Queued in ' + where(r)
      : route === 'pending' ? 'Waiting for ' + where(r)
      : route === 'paseo' ? 'Sending to ' + where(r)
      : route === 'new' ? 'Starting a new agent'
      : 'Sending';
    // a send waiting for a pi that is away may wait long: a new agent stays one click away
    var away = route === 'pending' && st !== 'claimed' && canNew;
    return { text: text + waited(r, now), state: st || '', final: false, offerNew: away, offer: away ? 'new' : '' };
  }

  function newId() {
    var b = new Uint8Array(8), s = '';
    try { window.crypto.getRandomValues(b); } catch (e) { for (var i = 0; i < b.length; i++) b[i] = Math.floor(Math.random() * 256); }
    for (var j = 0; j < b.length; j++) s += (b[j] < 16 ? '0' : '') + b[j].toString(16);
    return 's' + Date.now().toString(36) + '-' + s;
  }

  function controller(h) {
    if (!available()) return null;
    var api = boot.api, pg = boot.page, KEY = 'bn-send:' + pg;
    var views = [], cur = null, text = '', offer = '', timer = null, misses = 0;
    // a copy that failed: {md, snap, done (the line once a copy succeeds), out (a copy is out)}; Copy retries it
    var blocked = null;
    // claimed: the server cancels only a pending send, so a new click would deliver the export twice
    // copying: No's clipboard write is out, and its answer finishes this send, not a newer one
    function busy() { return !!cur && (cur.phase === 'posting' || cur.phase === 'copying' || (cur.phase === 'waiting' && cur.state === 'claimed')); }
    function snap() { return h.snapshot ? h.snapshot() : null; }
    /* The export this page posted reached an agent: a connected pi's or Amp thread's queue (route live) takes it at
       once; a waiting send, a Paseo delivery or a new agent once it started, since a wait can still end as confirm.
       Marked once, with the review as it was when the export was built, never by a page that reloaded meanwhile. */
    function mark(r, d) {
      if (!cur || !cur.posted) return;
      if (d.state === 'started' && !cur.listed) {
        cur.listed = true;
        itemChanged(); // the server listed it as sent when the delivery started, maybe polls after the local mark
      }
      if (cur.marked) return;
      if (d.state === 'started' || (!d.final && r.route === 'live')) {
        cur.marked = true;
        h.sent(cur.snap);
      }
    }
    function save() {
      try {
        if (cur && cur.phase !== 'final' && cur.phase !== 'copying') localStorage.setItem(KEY, JSON.stringify({ id: cur.id, isNew: cur.isNew, phase: cur.phase }));
        else localStorage.removeItem(KEY);
      } catch (e) {}
    }
    function render() {
      var b = busy();
      views.forEach(function (v) {
        v.btn.hidden = false;
        v.btn.disabled = b;
        v.line.textContent = text;
        v.line.hidden = !text;
        if (v.again) {
          v.again.hidden = !offer;
          v.again.disabled = b;
          if (offer) v.again.textContent = 'Start a new agent';
        }
        if (v.copy) {
          v.copy.hidden = !blocked;
          v.copy.disabled = b || !!(blocked && blocked.out);
        }
      });
      if (h.change) h.change({ text: text, busy: b, final: !!cur && cur.phase === 'final', offerNew: !!offer, offer: offer, copy: !!blocked });
    }
    function set(phase, t, o, st) {
      cur.phase = phase;
      cur.state = st || '';
      text = t;
      offer = o || '';
      save();
      render();
    }
    function apply(r) {
      var d = describe(r); // a stored none or held (a retried id) reads as confirm here, before anything is marked
      misses = 0;
      mark(r, d);
      set(d.final ? 'final' : 'waiting', d.text, d.offer, d.state);
      if (!d.final) schedule(POLL_MS);
      else if (d.confirm) ask();
    }
    /* No live session holds the page: ask once for this send whether to start a new agent; no copies the export. */
    function ask() {
      if (!h.confirm || !boot.new || !cur || cur.asked) return;
      cur.asked = true;
      var id = cur.id;
      h.confirm(function (yes) {
        if (!cur || cur.id !== id || busy()) return; // another send since
        if (yes) startNew();
        else copyExport();
      });
    }
    /* Send stays busy until the copy settles; only a copy that succeeded marks the review it carried as sent. */
    function copyExport() {
      if (busy() || !h.exportable()) return;
      var md = h.markdown(), s = snap();
      var mine = cur = { id: null, isNew: false, phase: 'copying', asked: true };
      blocked = null;
      set('copying', 'Copying the export', '');
      h.copy(md, function (ok) {
        if (cur !== mine) return;
        if (ok) { h.sent(s); exported(); }
        else blocked = { md: md, snap: s, done: 'Export copied: paste it into your session' };
        set('final', ok ? 'Export copied: paste it into your session' : 'Copy blocked: use Download .md', '');
      });
    }
    /* Copy on the line after a copy failed: the click is user activation, which the Esc that chose No is not in
       Safari and Firefox. The export is the one that failed, with the review it carried. */
    function copyAgain() {
      var mine = blocked;
      if (!mine || mine.out || busy()) return;
      mine.out = true;
      render();
      h.copy(mine.md, function (ok) {
        if (blocked !== mine) return; // a newer send or copy since
        mine.out = false;
        if (!ok) return render();
        blocked = null;
        h.sent(mine.snap);
        exported();
        set(cur.phase, mine.done, '', cur.state);
      });
    }
    function schedule(ms) {
      if (timer) clearTimeout(timer);
      timer = null;
      if (document.visibilityState === 'hidden') return;
      timer = setTimeout(poll, ms);
    }
    function poll() {
      timer = null;
      if (!cur || cur.phase !== 'waiting' || document.visibilityState === 'hidden') return;
      var id = cur.id;
      fetch(api + 'sends?page=' + encodeURIComponent(pg), { cache: 'no-store' })
        .then(function (r) { if (!r.ok) throw new Error('sends ' + r.status); return r.json(); })
        .then(function (j) {
          if (!cur || cur.id !== id || cur.phase !== 'waiting') return;
          var r = ((j && j.sends) || []).filter(function (s) { return s && s.id === id; })[0];
          if (r) return apply(r);
          if (++misses >= MISSES) set('retry', 'Not received: send again'); // the id is kept for the retry
          else schedule(POLL_MS);
        })
        .catch(function () { if (cur && cur.id === id && cur.phase === 'waiting') schedule(POLL_MS); });
    }
    function offline(md, s) {
      var mine = cur;
      h.copy(md, function (ok) {
        if (cur !== mine) return;
        if (ok) { h.sent(s); exported(); }
        else blocked = { md: md, snap: s, done: 'Offline: export copied' };
        set('offline', ok ? 'Offline: export copied' : 'Offline: copy blocked, use Download .md');
      });
    }
    function post(id, isNew) {
      var md = h.markdown(), s = snap(), body = { page: pg, id: id, markdown: md };
      cur = { id: id, isNew: !!isNew, phase: 'posting', posted: true, snap: s };
      blocked = null;
      misses = 0;
      set('posting', isNew ? 'Starting a new agent' : 'Sending');
      if (isNew) body['new'] = true;
      fetch(api + 'send', { method: 'POST', cache: 'no-store', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
        .then(function (r) {
          return r.json().catch(function () { return {}; }).then(function (j) {
            if (!cur || cur.id !== id) return;
            if (r.ok) return apply(j);
            if (r.status === 409 && !(j && j.urls)) { set('waiting', 'Sending'); return schedule(POLL_MS); } // being routed
            set('final', 'Failed: ' + ((j && j.error) || 'the server answered ' + r.status));
          });
        }, function () { if (cur && cur.id === id) offline(md, s); });
    }
    function send() {
      if (busy()) return;
      if (!h.exportable()) {
        cur = { id: null, isNew: false, phase: 'final' };
        blocked = null;
        return set('final', 'Nothing to send yet');
      }
      var retry = cur && cur.id && (cur.phase === 'offline' || cur.phase === 'retry');
      post(retry ? cur.id : newId(), retry ? cur.isNew : false);
    }
    function startNew() {
      if (busy() || !boot.new) return;
      post(newId(), true);
    }
    function again() { return startNew(); }
    function onVisible() {
      if (document.visibilityState === 'hidden') { if (timer) clearTimeout(timer); timer = null; }
      else if (cur && cur.phase === 'waiting' && !timer) poll();
    }
    document.addEventListener('visibilitychange', onVisible);
    // a send this page made before a reload: its state again, or its id for a retry
    var saved = null;
    try { saved = JSON.parse(localStorage.getItem(KEY) || 'null'); } catch (e) {}
    if (saved && typeof saved.id === 'string') {
      cur = { id: saved.id, isNew: !!saved.isNew, phase: saved.phase };
      if (saved.phase === 'posting' || saved.phase === 'waiting') {
        cur.phase = 'waiting';
        text = 'Checking';
        poll();
      } else if (saved.phase !== 'offline' && saved.phase !== 'retry') cur = null;
    }
    return {
      // a view is a button, its status line and its second button; the returned function takes it out again, for a
      // page that builds its controls anew (bn.liveUpdate)
      view: function (v) {
        views.push(v);
        render();
        return function () { var i = views.indexOf(v); if (i !== -1) views.splice(i, 1); };
      },
      views: function () { return views.length; },
      // stops the poll and the visibility listener, for a page done with this controller
      dispose: function () {
        if (timer) clearTimeout(timer);
        timer = null;
        views = [];
        document.removeEventListener('visibilitychange', onVisible);
      },
      send: send,
      startNew: startNew,
      copyExport: copyExport,
      copyAgain: copyAgain,
      again: again,
      state: function () { return { id: cur && cur.id, phase: cur ? cur.phase : 'idle', text: text, busy: busy(), offerNew: !!offer, offer: offer }; }
    };
  }

  window.AgentSend = { page: page, available: available, controller: controller, describe: describe, exported: exported };
})();
