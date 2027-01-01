/* report.js: behaviour of the HTML report template.
   A page carries only content: <html data-doc-id>, <title>, report.css, this script and a <main>.
   This script builds the top bar, outline, collapsible sections, change marks since the last read (block and
   word diff against a baseline in localStorage), search, figure lightbox, code colours and copy buttons, question controls
   and the review layer (text comments, element picker, general notes, answers, Markdown export (Cmd+Shift+X),
   Send to agent next to Export on a page tidemark serves (agent-send.js),
   Vim keys in every review text box, on by default, and an in-page confirmation dialog). Every page command,
   with its keys (single keys n c / ? ] [ d), sits in one command list that the keys, the ? dialog and
   window.bn.commands read.
   Vanilla JS, no dependencies; works from file:// and inlined by bundle.py.
   Load it from <head> without defer: the theme is then set before the first paint, and everything
   else waits for DOMContentLoaded anyway.
   ?theme=dark or ?theme=light in the URL forces a mode without storing it. */
(function () {
  'use strict';
  var root = document.documentElement;
  /* The compare view (data-tm-compare) is read-only: the server hides its notes, comments, pick, highlight, export,
     download, clear and Customize bar controls and the comment box (COMPARE_STYLE), so neither their keys nor the
     palette offer them, nor Comment on the selection. */
  function reviewable() { return !root.hasAttribute('data-tm-compare'); }

  /* The compare view is sandboxed, so the app that shows it in its frame cannot reach into it: once the app has said
     that it is there, a link to a page (a round and a compare view too) goes to the app, which opens it. The view prints
     itself when the app asks, after an answer, without which the app prints its own window. */
  if (!reviewable() && window.parent !== window) (function () {
    var app = false;
    window.addEventListener('message', function (e) {
      if (e.source !== window.parent) return;
      if (e.data === 'tidemark:reader') app = true;
      if (e.data === 'tidemark:print' && e.ports[0]) {
        e.ports[0].postMessage('printing');
        setTimeout(function () { window.print(); }, 50);
      }
    });
    window.addEventListener('keydown', function (e) {
      var mac = /Mac|iP(hone|ad|od)/.test(navigator.platform);
      if (!app || e.defaultPrevented || e.key.toLowerCase() !== 'p' || e.altKey || e.shiftKey) return;
      if (mac ? !e.metaKey || e.ctrlKey : !e.ctrlKey || e.metaKey) return;
      e.preventDefault();
      window.print();
    });
    window.addEventListener('click', function (e) {
      var a = e.target.closest && e.target.closest('a[href]');
      if (!app || !a || e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      if (a.target || a.hasAttribute('download')) return;
      if (a.origin !== location.origin || !/(\/|\.html?|\/p\/[^\/]+)$/i.test(a.pathname)) return; /* another site, a file */
      if (a.pathname === location.pathname && a.search === location.search) return; /* a section of the view */
      e.preventDefault();
      window.parent.postMessage({ tidemarkOpen: a.href }, '*');
    });
  })();

  /* ---------- Theme before the first paint (when loaded without defer): ?theme= wins, then the stored toggle, then the OS ---------- */
  (function () {
    var t = null, src = 'os';
    try {
      var m = /[?&]theme=(light|dark)\b/.exec(location.search);
      if (m) { t = m[1]; src = 'url'; }
      else { t = localStorage.getItem('bn-theme'); if (t) src = 'stored'; }
    } catch (e) {}
    if (t !== 'light' && t !== 'dark') {
      t = window.matchMedia && matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
      src = 'os';
    }
    root.setAttribute('data-theme', t);
    root.setAttribute('data-theme-src', src);
  })();

  /* ---------- Shared helpers ---------- */
  function $(id) { return document.getElementById(id); }
  function norm(s) { return String(s == null ? '' : s).replace(/\s+/g, ' ').trim(); }
  function clip(s, n) { return s.length > n ? s.slice(0, n - 1) + '\u2026' : s; }
  /* ---------- Formulas: a MathML element written out as linear text for the export ----------
     score = ∑_(t ∈ q) idf(t) ⋅ tf~/(k_1 + tf~): scripts with _ and ^, fractions with /, an accent after its base,
     a part of several tokens in parentheses, spaces around relations and binary operators. */
  var MATH_OPS = /^(=|\+|-|\u2212|\u00b1|\u2213|\u00d7|\u00f7|\u00b7|\u22c5|\u2217|<|>|\u2264|\u2265|\u2260|\u2248|\u2261|\u221d|\u223c|\u2208|\u2209|\u2282|\u2286|\u2283|\u2287|\u222a|\u2229|\u2227|\u2228|\u2192|\u2190|\u2194|\u21d2|\u21d0|\u21d4|\u21a6|:=)$/;
  var MATH_BIG = /^[\u2211\u220f\u2210\u222b\u222c\u222d\u222e\u22c0\u22c1\u22c2\u22c3]$/;
  function isMath(n) { return !!n && n.nodeType === 1 && n.namespaceURI === 'http://www.w3.org/1998/Math/MathML'; }
  /* The <math> element holding node n, or null. */
  function outerMath(n) {
    var e = n && (n.nodeType === 1 ? n : n.parentNode), m = null;
    for (; e && e.nodeType === 1; e = e.parentNode) { if (isMath(e) && e.localName === 'math') m = e; }
    return m;
  }
  function mathText(n) {
    function kids(e) { return [].filter.call(e.children, function (c) { return isMath(c); }); }
    function row(es) { return es.map(lin).join(''); }
    function wrap(s) { s = norm(s); return /[\s\/]/.test(s) ? '(' + s + ')' : s; }
    function part(e) { return wrap(e ? lin(e) : ''); }
    function big(e) { return !!e && MATH_BIG.test(norm(e.textContent)); }
    function lin(e) {
      var k = kids(e), t = e.localName, s;
      switch (t) {
        case 'mi': case 'mn': case 'mtext': case 'ms': return norm(e.textContent);
        case 'mo': s = norm(e.textContent); return MATH_OPS.test(s) ? ' ' + s + ' ' : s;
        case 'mspace': return ' ';
        case 'annotation': case 'annotation-xml': case 'mprescripts': case 'none': return '';
        case 'semantics': return k.length ? lin(k[0]) : '';
        case 'mfrac': return part(k[0]) + '/' + part(k[1]);
        case 'msqrt': return '\u221a' + wrap(row(k));
        case 'mroot': return '\u221a[' + norm(k[1] ? lin(k[1]) : '') + ']' + part(k[0]);
        case 'msub': case 'munder': s = part(k[0]) + '_' + part(k[1]); return big(k[0]) ? s + ' ' : s;
        case 'msup': s = part(k[0]) + '^' + part(k[1]); return big(k[0]) ? s + ' ' : s;
        case 'msubsup': case 'munderover': s = part(k[0]) + '_' + part(k[1]) + '^' + part(k[2]); return big(k[0]) ? s + ' ' : s;
        case 'mover':
          s = norm(k[1] ? lin(k[1]) : '');
          return (e.getAttribute('accent') === 'true' || s.length === 1 && !/[\p{L}\p{N}]/u.test(s)) ? part(k[0]) + s : part(k[0]) + '^' + part(k[1]);
        case 'mtable': return '[' + k.map(function (r) { return kids(r).map(function (c) { return norm(lin(c)); }).join(', '); }).join('; ') + ']';
        default: return row(k);
      }
    }
    return norm(lin(n)).replace(/\( /g, '(').replace(/ \)/g, ')');
  }
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function ui(n) { n.setAttribute('data-bn-ui', ''); return n; }
  /* Storage key of the page: data-doc-id, else the file path; the skeleton's placeholder never keys storage. */
  function docIdOf() {
    var path = location.pathname || '';
    var base = (decodeURIComponent(path.split('/').pop() || '') || 'document').replace(/\.x?html?$/i, '') || 'document';
    var id = root.getAttribute('data-doc-id');
    return (!id || id === 'report-slug') ? (path || base) : id;
  }
  function editable(t) {
    return t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName));
  }
  function copyText(text, done) {
    function fallback() {
      var ta = document.createElement('textarea');
      ta.value = text; ta.style.position = 'fixed'; ta.style.top = '-1000px';
      document.body.appendChild(ta); ta.select();
      var ok = false; try { ok = document.execCommand('copy'); } catch (e) {}
      document.body.removeChild(ta); done(ok);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { done(true); }, fallback);
    } else fallback();
  }

  /* ---------- In-page dialog in place of window.confirm: palette styles, focus kept inside, Esc and a backdrop click cancel ---------- */
  var modal = null, dlgSeq = 0;
  /* true while a bar button clicks its twin in the More menu, which then leaves the menu and the focus alone */
  var barProxy = false;
  function dialog(o) {
    if (modal) modal.close(o.cancel);
    var prev = document.activeElement, done = false;
    var wrap = ui(el('div', 'bn-modal'));
    var box = el('div', 'bn-dialog' + (o.cls ? ' ' + o.cls : ''));
    var id = 'bn-dlg-' + (++dlgSeq);
    box.setAttribute('role', o.role || 'dialog');
    box.setAttribute('aria-modal', 'true');
    box.setAttribute('aria-labelledby', id + '-t');
    box.setAttribute('aria-describedby', id + '-b');
    var h = el('h2', 'bn-notoc bn-dialog-t', o.title);
    h.id = id + '-t';
    var body = el('div', 'bn-dialog-b');
    body.id = id + '-b';
    (o.body || []).forEach(function (n) { body.appendChild(typeof n === 'string' ? el('p', null, n) : n); });
    var row = el('div', 'bn-dialog-row'), btns = [], first = null;
    (o.buttons || [{ label: 'Close', value: o.cancel }]).forEach(function (b) {
      var x = el('button', 'anno-btn' + (b.cls ? ' ' + b.cls : ''), b.label);
      x.type = 'button';
      /* keep: the button runs b.run and leaves the dialog open (Reset to default) */
      x.addEventListener('click', function () { if (b.keep) b.run(); else close(b.value); });
      row.appendChild(x); btns.push(x);
      if (b.focus) first = x;
    });
    first = first || btns[0];
    box.appendChild(h); box.appendChild(body); box.appendChild(row);
    wrap.appendChild(box);
    function onKey(e) {
      /* Capture phase on document: no page shortcut or Vim key runs while the dialog is open. */
      e.stopPropagation();
      if (e.key === 'Escape' || (o.toggleKey && e.key === o.toggleKey)) { e.preventDefault(); close(o.cancel); }
      else if (e.key === 'Tab') {
        /* Tab cycles the buttons, or with tabAll every control in the dialog */
        e.preventDefault();
        var its = o.tabAll ? [].slice.call(box.querySelectorAll('button, input, select, textarea, a[href], [tabindex]'))
          .filter(function (n) { return !n.disabled && n.tabIndex >= 0 && n.getClientRects().length; }) : btns;
        var i = its.indexOf(document.activeElement);
        var j = i === -1 ? (e.shiftKey ? its.length - 1 : 0) : (i + (e.shiftKey ? -1 : 1) + its.length) % its.length;
        its[j].focus();
      }
    }
    function onFocus(e) { if (!box.contains(e.target)) first.focus({ preventScroll: true }); }
    wrap.addEventListener('mousedown', function (e) { if (e.target === wrap) e.preventDefault(); });
    wrap.addEventListener('click', function (e) { if (e.target === wrap) close(o.cancel); });
    function close(v) {
      if (done) return;
      done = true;
      document.removeEventListener('keydown', onKey, true);
      document.removeEventListener('focusin', onFocus, true);
      if (wrap.parentNode) wrap.parentNode.removeChild(wrap);
      modal = null;
      if (prev && prev !== document.body && prev.focus && document.contains(prev)) prev.focus({ preventScroll: true });
      if (o.onClose) o.onClose(v);
    }
    document.addEventListener('keydown', onKey, true);
    document.addEventListener('focusin', onFocus, true);
    document.body.appendChild(wrap);
    first.focus({ preventScroll: true });
    modal = { close: close, box: box, wrap: wrap, buttons: btns };
    return modal;
  }
  /* ---------- Commands: every page command in one list, read by the key dispatcher, the ? dialog and window.bn.commands ----------
     An entry: id, name, keys ('n', '?', 'Mod+Shift+X'; Mod is Cmd on macOS, Ctrl elsewhere; empty when no key runs it),
     help (the ? dialog's text, else the name), when() (whether it can run now), run().
     A bare key runs only while no text box has focus and no Cmd, Ctrl or Alt is held; a Mod key runs everywhere.
     The dispatcher ignores a held key's repeats unless the entry says repeat. A false when() leaves the key to the next
     command with it (Enter comments in visual mode, else opens what the cursor is on), else to the browser.
     vim: true, the keys exist only with Vim keys on; without them the entry has none, in bn.commands and the ? dialog
     too. A list instead: the keys with Vim keys on, in place of keys (']d' for ']').
     A key of two characters ('dd', ']c') is a sequence the page cursor reads (setupCursor).
     local: the keys belong to a box or mode (Esc, Cmd+Enter in a comment box), whose own handlers read them; the
     dispatcher skips them, the dialog still lists them and run() sends the key to the focused element.
     ime: the bare key also runs while an input method composes. order: the dialog's and the list's order (an entry
     without one comes after, in the order it was added). row: entries with the same row text share one dialog row.
     keyHelp: a key with its own dialog row and text (Ctrl+S saves only a comment, Cmd+Enter also leaves a box).
     leader: the keys after Space with Vim keys, one character each ('c', 'md' for m then d); see Leader keys below.
     when() is true exactly when the page shows the command's control (or its key would act), so a list of commands
     offers only what the page offers; run() does nothing while when() is false. */
  var commands = [];
  function command(c) {
    c.keys = c.keys || [];
    c.when = c.when || function () { return true; };
    c.order = c.order == null ? 1000 : c.order;
    if (scope && !c.ext) c.boot = true; /* the page's own, made again by each build (bn.liveUpdate) */
    var act = c.run;
    c.run = function () { if (c.when()) act(); };
    var i = 0;
    while (i < commands.length && commands[i].order <= c.order) i++;
    commands.splice(i, 0, c);
  }
  /* A control the user can reach: laid out, visible, and not behind an open dialog or the figure viewer. */
  function shown(n) {
    if (!n || !n.getClientRects().length || getComputedStyle(n).visibility === 'hidden') return false;
    var lb = $('bn-lightbox'), over = modal ? modal.wrap : lb && !lb.hidden ? lb : null;
    return !over || over.contains(n);
  }
  /* A key as the user would press it, sent to the focused element: a local command runs through the same handlers. */
  function press(key, ctrl) {
    (document.activeElement || document.body).dispatchEvent(new KeyboardEvent('keydown',
      { key: key, code: key, ctrlKey: !!ctrl, bubbles: true, cancelable: true }));
  }
  /* A bare key matches outside a text box; a bare Enter also leaves a focused link or button to press itself. */
  function keyMatches(e, key, ime) {
    var parts = key.split('+'), k = parts.pop(), t = e.target;
    if (parts.indexOf('Mod') === -1) {
      return e.key === k && !e.metaKey && !e.ctrlKey && !e.altKey && (ime || !e.isComposing) && !editable(t) &&
        !(k === 'Enter' && t.closest && t.closest('a[href], button, summary, [role=button]'));
    }
    return (e.metaKey || e.ctrlKey) && (parts.indexOf('Shift') === -1 || e.shiftKey) &&
      (e.key.toLowerCase() === k.toLowerCase() || e.code === 'Key' + k.toUpperCase());
  }
  /* With Vim keys a bare key that repeats the command's leader (c, d, n, ?) gives way to the page cursor's keys:
     Space and the key run the command instead. */
  function bareKeys(c) {
    return vimKeys() && c.leader ? c.keys.filter(function (k) { return k !== c.leader; }) : ownKeys(c);
  }
  function ownKeys(c) {
    if (!c.vim) return c.keys;
    if (vimKeys()) return c.vim === true ? c.keys : c.vim;
    return c.vim === true ? [] : c.keys;
  }
  document.addEventListener('keydown', function (e) {
    for (var i = 0; i < commands.length; i++) {
      var c = commands[i];
      if (c.local || !bareKeys(c).some(function (k) { return keyMatches(e, k, c.ime); })) continue;
      if (!c.when()) continue;
      e.preventDefault();
      if (!e.repeat || c.repeat) c.run();
      return;
    }
  });
  function keysHtml(keys) {
    return keys.map(function (k) {
      return k.split('+').map(function (p) { return '<kbd>' + (p === 'Mod' ? 'Cmd' : p) + '</kbd>'; }).join(' ');
    }).join(' or ');
  }
  function leaderHtml(l) {
    return ['Space'].concat(l.split('')).map(function (k) { return '<kbd>' + k + '</kbd>'; }).join(' ');
  }
  /* window.bn.commands: a frozen copy of the list, made again whenever the list changes. */
  function publish() {
    if (!window.bn) return;
    window.bn.commands = Object.freeze(commands.map(function (c) {
      return Object.freeze({ id: c.id, name: c.name, keys: Object.freeze(ownKeys(c).slice()), help: c.help || c.name,
                             row: c.row || null, keyHelp: Object.freeze(Object.assign({}, c.keyHelp)),
                             leader: c.leader || null, local: !!c.local, when: c.when, run: c.run });
    }));
  }
  /* bn.addCommand({ id, name, run, when?, help?, keys?, leader?, order? }): a command from outside the page (the app
     adds its page-bar actions), listed in the palette and bn.commands like the page's own. The same id replaces the
     entry; the returned function removes it. */
  function addCommand(o) {
    if (!o || !o.id || !o.name || typeof o.run !== 'function') throw new Error('bn.addCommand needs id, name and run');
    removeCommand(o.id);
    var c = { id: o.id, name: o.name, help: o.help, keys: (o.keys || []).slice(), leader: o.leader, when: o.when,
              run: o.run, order: o.order, ext: true };
    command(c);
    publish();
    return function () { if (commands.indexOf(c) !== -1) { removeCommand(c.id); publish(); } };
  }
  function removeCommand(id) {
    commands = commands.filter(function (c) { return c.id !== id; });
  }

  /* ---------- Command palette: Cmd+K (Ctrl+K), or : with Vim keys while no text box has focus ----------
     It lists the commands whose when() is true as it opens, but for those marked palette: false, recent ones first
     (localStorage bn-palette-recent), filtered by a fuzzy match on the name, the id and the help. Up and Down,
     Ctrl+N and Ctrl+P (and Ctrl+J and Ctrl+K with Vim keys) move; Enter closes it, returns focus where it was and
     runs the command; Esc only closes it. */
  var PAL_RECENT = 'bn-palette-recent', vimKeys = function () { return false; }, pal = null, palSeq = 0;
  function recentIds() {
    try { var a = JSON.parse(localStorage.getItem(PAL_RECENT) || '[]'); return Array.isArray(a) ? a : []; }
    catch (e) { return []; }
  }
  function noteRecent(id) {
    var a = recentIds().filter(function (x) { return x !== id; });
    a.unshift(id);
    try { localStorage.setItem(PAL_RECENT, JSON.stringify(a.slice(0, 12))); } catch (e) {}
  }
  /* Letters of q in order in s: higher for letters at a word start and in runs, -1 when q does not fit. */
  function fuzzy(q, s) {
    s = s.toLowerCase();
    var score = 0, j = 0, run = 0;
    for (var i = 0; i < s.length && j < q.length; i++) {
      if (s[i] !== q[j]) { run = 0; continue; }
      score += 1 + (i === 0 || /[^a-z0-9]/.test(s[i - 1]) ? 3 : 0) + 2 * run;
      run++; j++;
    }
    return j === q.length ? score - s.length / 100 : -1;
  }
  /* The name and the id match fuzzily; the help, a sentence, only when it holds the letters as typed (spaces aside). */
  function palScore(q, c) {
    var help = (c.help || '').replace(/<[^>]*>/g, '').toLowerCase().replace(/\s+/g, '');
    return Math.max(2 * fuzzy(q, c.name), 1.5 * fuzzy(q, c.id), help.indexOf(q) !== -1 ? q.length : -1);
  }
  function palKey(e) { return (e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && (e.key.toLowerCase() === 'k' || e.code === 'KeyK'); }
  /* The Mod chord of a page command that can run now (Cmd+Shift+X): a dialog that keeps the page's keys from the
     page (the general notes) lets it through to the dispatcher. */
  function modCommand(e) {
    return commands.some(function (c) {
      return !c.local && ownKeys(c).some(function (k) { return k.split('+').indexOf('Mod') !== -1 && keyMatches(e, k); }) && c.when();
    });
  }
  function openPalette(o) {
    o = o || {};
    if (pal) return pal;
    var lb = $('bn-lightbox');
    /* A dialog marked under (the general notes) keeps its place below the palette and gets it back after. */
    if ((modal && !modal.under) || (lb && !lb.hidden)) return null;
    var below = modal;
    /* The palette's box takes the focus and with it the page's selection; close() gives both back, so a command
       listed for the selection (Comment on the selection) runs on it. */
    var prev = document.activeElement, rank = {}, pageSel = window.getSelection();
    var keep = pageSel && pageSel.rangeCount && !pageSel.isCollapsed ? pageSel.getRangeAt(0).cloneRange() : null;
    recentIds().forEach(function (id, i) { rank[id] = i; });
    var avail = commands.filter(function (c) { return c.palette !== false && c.when(); });
    function byRecent(a, b) {
      var ra = a.id in rank ? rank[a.id] : 1e9, rb = b.id in rank ? rank[b.id] : 1e9;
      return ra - rb || avail.indexOf(a) - avail.indexOf(b);
    }
    var id = 'bn-pal-' + (++palSeq), shownCmds = [], sel = 0;
    var wrap = ui(el('div', 'bn-modal bn-pal-modal'));
    var box = el('div', 'bn-dialog bn-pal');
    box.setAttribute('role', 'dialog');
    box.setAttribute('aria-modal', 'true');
    box.setAttribute('aria-label', 'Commands');
    var q = el('input', 'bn-pal-q');
    q.type = 'text';
    q.placeholder = 'Type a command';
    q.autocomplete = 'off';
    q.spellcheck = false;
    q.setAttribute('role', 'combobox');
    q.setAttribute('aria-expanded', 'true');
    q.setAttribute('aria-controls', id + '-l');
    q.setAttribute('aria-autocomplete', 'list');
    var list = el('div', 'bn-pal-list');
    list.id = id + '-l';
    list.setAttribute('role', 'listbox');
    list.setAttribute('aria-label', 'Commands');
    var empty = el('p', 'bn-pal-empty', 'No command matches');
    var foot = el('p', 'bn-pal-foot');
    foot.innerHTML = '<kbd>\u2191</kbd> <kbd>\u2193</kbd> move <kbd>Enter</kbd> runs <kbd>Esc</kbd> closes';
    box.appendChild(q); box.appendChild(list); box.appendChild(empty); box.appendChild(foot);
    wrap.appendChild(box);
    function render() {
      var s = q.value.toLowerCase().replace(/\s+/g, '');
      if (!s) shownCmds = avail.slice().sort(byRecent);
      else {
        var scored = avail.map(function (c) { return { c: c, s: palScore(s, c) }; })
          .filter(function (x) { return x.s >= 0; });
        scored.sort(function (a, b) { return b.s - a.s || byRecent(a.c, b.c); });
        shownCmds = scored.map(function (x) { return x.c; });
      }
      sel = 0;
      list.textContent = '';
      shownCmds.forEach(function (c, i) {
        var opt = el('div', 'bn-pal-opt');
        opt.id = id + '-' + i;
        opt.setAttribute('role', 'option');
        opt.appendChild(el('span', 'bn-pal-name', c.name));
        var kh = keysHtml(bareKeys(c)), lead = c.leader && vimKeys() ? leaderHtml(c.leader) : '';
        kh = kh && lead ? kh + ' or ' + lead : kh || lead;
        if (kh) { var k = el('span', 'bn-pal-keys'); k.innerHTML = kh; opt.appendChild(k); }
        opt.addEventListener('mousemove', function () { if (sel !== i) select(i); });
        opt.addEventListener('click', function () { select(i); runSel(); });
        list.appendChild(opt);
      });
      empty.hidden = shownCmds.length > 0;
      select(0);
    }
    function select(i) {
      var opts = list.children;
      if (!opts.length) { q.removeAttribute('aria-activedescendant'); return; }
      sel = (i + opts.length) % opts.length;
      for (var j = 0; j < opts.length; j++) opts[j].setAttribute('aria-selected', j === sel ? 'true' : 'false');
      q.setAttribute('aria-activedescendant', opts[sel].id);
      opts[sel].scrollIntoView({ block: 'nearest' });
    }
    function runSel() {
      var c = shownCmds[sel];
      if (!c) return;
      close(true);
      noteRecent(c.id);
      c.run();
    }
    function onKey(e) {
      /* Capture phase on document, as in the dialog: no page shortcut or Vim key runs while the palette is open. */
      e.stopPropagation();
      if (e.isComposing) return; /* the input method's own keys: arrows pick a candidate, Esc cancels it */
      var k = e.key, ctrl = e.ctrlKey && !e.metaKey && !e.altKey, vimNow = vimKeys();
      var lower = k.length === 1 ? k.toLowerCase() : k;
      if (k === 'Escape') { e.preventDefault(); close(false); }
      else if (k === 'Enter') { e.preventDefault(); runSel(); }
      else if (k === 'ArrowDown' || (ctrl && (lower === 'n' || (vimNow && lower === 'j')))) { e.preventDefault(); select(sel + 1); }
      else if (k === 'ArrowUp' || (ctrl && (lower === 'p' || (vimNow && lower === 'k')))) { e.preventDefault(); select(sel - 1); }
      else if ((e.metaKey || e.ctrlKey) && !e.altKey && (lower === 'k' || e.code === 'KeyK')) { e.preventDefault(); close(false); }
      else if (k === 'Tab') e.preventDefault();
    }
    function onFocus(e) { if (!box.contains(e.target)) q.focus({ preventScroll: true }); }
    wrap.addEventListener('mousedown', function (e) { if (e.target === wrap) e.preventDefault(); });
    wrap.addEventListener('click', function (e) { if (e.target === wrap) close(false); });
    q.addEventListener('input', render);
    var done = false;
    function close(ran) {
      if (done) return;
      done = true;
      document.removeEventListener('keydown', onKey, true);
      document.removeEventListener('focusin', onFocus, true);
      if (wrap.parentNode) wrap.parentNode.removeChild(wrap);
      modal = below && below.wrap.parentNode ? below : null; pal = null;
      if (prev && prev !== document.body && prev.focus && document.contains(prev)) prev.focus({ preventScroll: true });
      if (keep && document.contains(keep.commonAncestorContainer)) {
        var s = window.getSelection();
        if (s) { s.removeAllRanges(); s.addRange(keep); }
      }
      if (!ran && o.onCancel) o.onCancel();
    }
    document.addEventListener('keydown', onKey, true);
    document.addEventListener('focusin', onFocus, true);
    document.body.appendChild(wrap);
    render();
    /* Active before the query takes the focus: a dialog below (the general notes) keeps the focus inside it only
       while no palette is open, so it would pull the focus, and the typing, back to itself. */
    pal = modal = { close: close, box: box, wrap: wrap, buttons: [] };
    q.focus({ preventScroll: true });
    return pal;
  }
  document.addEventListener('keydown', function (e) {
    if (pal || (modal && !modal.under) || e.isComposing) return;
    var modK = palKey(e);
    var colon = e.key === ':' && !e.metaKey && !e.ctrlKey && !e.altKey && vimKeys() && !editable(e.target);
    if (!modK && !colon) return;
    e.preventDefault();
    if (!e.repeat) openPalette();
  });

  /* ---------- Leader keys: with Vim keys, Space outside a text box, then the keys of a command's `leader` ----------
     After a short pause a hint lists the next keys of the commands the page offers now (when() true); a group (m:
     Mark as read, and the app's status keys) shows its own keys and opens on its key. The last key runs the command;
     Esc, an unbound key, a Cmd, Ctrl or Alt key, or a click cancels. With Vim keys Ctrl+D, Ctrl+U and Ctrl+F also
     scroll down half a page, up half a page and down a page, carrying the page cursor (Page cursor in setupPage). The
     listener sits on window in the capture phase, so a leader's keys reach no other handler (the app's Esc among them). */
  var LEAD_GROUPS = { m: 'Mark' }, lead = null;
  /* The keys that can follow seq: { key, cmd } for a command, { key, subs } for a group; letters first. Of two
     commands offered on one sequence the page's own keeps it over one bn.addCommand added, then the first in order. */
  function leadNext(seq) {
    var out = [], at = {};
    commands.forEach(function (c) {
      var l = c.leader;
      if (!l || l.length <= seq.length || l.slice(0, seq.length) !== seq || !c.when()) return;
      var k = l.charAt(seq.length), x = at[k];
      if (!x) { x = at[k] = { key: k, cmd: null, subs: [] }; out.push(x); }
      if (l.length === seq.length + 1) { if (!x.cmd || (x.cmd.ext && !c.ext)) x.cmd = c; }
      else x.subs.push(l.charAt(seq.length + 1));
    });
    function letter(k) { return /[a-z]/i.test(k) ? 0 : 1; }
    return out.sort(function (a, b) {
      return letter(a.key) - letter(b.key) || (letter(a.key) ? 0 : a.key.localeCompare(b.key));
    });
  }
  function leadShow() {
    if (!lead) return;
    var h = lead.hint;
    if (!h) {
      h = lead.hint = ui(el('div', 'bn-lead'));
      h.setAttribute('role', 'status');
      h.setAttribute('aria-label', 'Leader keys');
      document.body.appendChild(h);
    }
    h.textContent = '';
    var t = el('p', 'bn-lead-t');
    t.innerHTML = leaderHtml(lead.seq) + ' <span>then</span>';
    var list = el('div', 'bn-lead-list');
    leadNext(lead.seq).forEach(function (x) {
      var it = el('div', 'bn-lead-item' + (x.cmd ? '' : ' grp'));
      it.appendChild(el('kbd', null, x.key));
      it.appendChild(el('span', 'bn-lead-name', x.cmd ? x.cmd.name : LEAD_GROUPS[lead.seq + x.key] || '\u2026'));
      if (!x.cmd) {
        var s = el('span', 'bn-lead-sub');
        x.subs.forEach(function (k) { s.appendChild(el('kbd', null, k)); });
        it.appendChild(s);
      }
      list.appendChild(it);
    });
    var foot = el('p', 'bn-lead-foot');
    foot.innerHTML = '<kbd>Esc</kbd> cancels';
    h.appendChild(t); h.appendChild(list); h.appendChild(foot);
  }
  /* While a sequence is pending html carries data-bn-lead, so a host page's own Esc (the app's bar) leaves it alone. */
  function leadStart() {
    lead = { seq: '', hint: null, t: setTimeout(leadShow, 200) };
    document.documentElement.setAttribute('data-bn-lead', '');
  }
  function leadEnd() {
    if (!lead) return;
    clearTimeout(lead.t);
    if (lead.hint && lead.hint.parentNode) lead.hint.parentNode.removeChild(lead.hint);
    document.documentElement.removeAttribute('data-bn-lead');
    lead = null;
  }
  /* Without Vim keys, under a dialog, the palette, the figure viewer or an open menu (More, the app's Status), Space
     and Ctrl+D, U or F stay the browser's. */
  function leadBlocked() {
    var lb = $('bn-lightbox');
    return !vimKeys() || !!modal || !!pal || !!(lb && !lb.hidden) ||
      [].some.call(document.querySelectorAll('[role=menu]'), function (m) { return m.getClientRects().length > 0; });
  }
  /* So do they in a text box, while an input method composes and on a control Space presses (a button, a menu item,
     a question card's option, which Space chooses). */
  function leadOff(e) {
    var t = e.target;
    return leadBlocked() || e.isComposing || e.keyCode === 229 || editable(t) ||
      !!(t && t.closest && t.closest('button, summary, select, [role=button], [role^=menuitem], [role=option], ' +
                                      '[role=checkbox], [role=radio], [role=switch], [role=tab]'));
  }
  /* The code of the key that ended a sequence: its auto-repeats go nowhere until its keyup, so a held ] that cancels
     does not then step to the next change. html carries it as data-bn-held, so a host page's Esc skips them too. */
  var held = null, pageCursor = null;
  function hold(code) {
    held = code;
    if (code) document.documentElement.setAttribute('data-bn-held', code);
    else document.documentElement.removeAttribute('data-bn-held');
  }
  window.addEventListener('keydown', function (e) {
    var mods = e.metaKey || e.ctrlKey || e.altKey;
    if (held && e.repeat && e.code === held) {
      e.preventDefault();
      e.stopImmediatePropagation();
      return;
    }
    if (lead) {
      if (/^(Shift|Control|Alt|Meta|CapsLock)$/.test(e.key)) return;
      if (mods || e.isComposing || e.keyCode === 229) leadEnd(); /* and on: Ctrl+D, U or F scrolls below */
      else {
        e.preventDefault();
        e.stopImmediatePropagation();
        if (e.repeat) return;
        hold(e.code);
        var x = e.key === 'Escape' ? null : leadNext(lead.seq).filter(function (n) { return n.key === e.key; })[0];
        if (!x) leadEnd();
        else if (x.cmd) { leadEnd(); x.cmd.run(); }
        else { lead.seq += e.key; if (lead.hint) leadShow(); }
        return;
      }
    }
    var k = e.key.toLowerCase();
    if (e.key === ' ' && !mods && !e.shiftKey && !leadOff(e)) {
      e.preventDefault();
      e.stopImmediatePropagation();
      if (!e.repeat) leadStart();
    }
    else if (e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey && (k === 'd' || k === 'u' || k === 'f') && !leadOff(e)) {
      e.preventDefault();
      e.stopImmediatePropagation();
      var bar = document.querySelector('.bn-bar'), h = window.innerHeight - (bar ? bar.offsetHeight : 0);
      var dy = k === 'd' ? h / 2 : k === 'u' ? -h / 2 : h - 40;
      if (pageCursor) pageCursor.scroll(dy);
      else window.scrollBy({ top: dy, behavior: 'instant' });
    }
  }, true);
  window.addEventListener('keyup', function (e) { if (e.code === held) hold(null); }, true);
  window.addEventListener('mousedown', leadEnd, true);
  window.addEventListener('blur', function () { leadEnd(); hold(null); });

  /* ---------- Boot scope: what one build of the page hangs on window, document and observers ----------
     The page's own code registers its window, document and media-query listeners with listen() and its observers with
     track(), so bn.liveUpdate can take one build down completely before it builds the next. */
  var scope = null;
  var vimOf = new WeakMap(); /* a box's Vim keys: bn.liveUpdate keeps a box in NORMAL in NORMAL */
  function listen(t, type, fn, o) {
    t.addEventListener(type, fn, o);
    if (scope) scope.off.push(function () { t.removeEventListener(type, fn, o); });
  }
  function track(obs) {
    if (scope) scope.off.push(function () { obs.disconnect(); });
    return obs;
  }
  /* What bn.liveUpdate waits for: an input method composing, a mouse button held (a drag, a selection being made).
     A native drag of a link or an image ends with dragend instead of mouseup; it stays pressed until then. */
  var composing = false, pressed = false;
  document.addEventListener('compositionstart', function () { composing = true; }, true);
  document.addEventListener('compositionend', function () { composing = false; }, true);
  window.addEventListener('mousedown', function () { pressed = true; }, true);
  window.addEventListener('mouseup', function () { pressed = false; }, true);
  window.addEventListener('dragend', function () { pressed = false; }, true);
  window.addEventListener('blur', function () { pressed = false; });
  /* Send to agent: one controller for the page's life, since agent-send.js gives each controller its own poll and
     visibility listener; every build of the page hands it its hooks. */
  var sendCtl = null, sendHooks = null;
  function liveSender(h) {
    sendHooks = h;
    if (!sendCtl && window.AgentSend && window.AgentSend.controller) {
      var via = {};
      Object.keys(h).forEach(function (k) {
        via[k] = typeof h[k] === 'function' ? function () { return sendHooks[k].apply(null, arguments); } : h[k];
      });
      sendCtl = window.AgentSend.controller(via);
    }
    return sendCtl;
  }

  var ICON = {
    toc: '<svg class="i" viewBox="0 0 24 24"><path d="M3 12h.01"/><path d="M3 18h.01"/><path d="M3 6h.01"/><path d="M8 12h13"/><path d="M8 18h13"/><path d="M8 6h13"/></svg>',
    /* the reading progress: setupProgress fills the ring; 35 % where it stands for the action (Customize bar) */
    progress: '<svg class="i" viewBox="0 0 24 24"><circle class="bn-ring-bg" cx="12" cy="12" r="9"/>' +
      '<circle class="bn-ring" cx="12" cy="12" r="9" pathLength="100" stroke-dasharray="35 100"/></svg>',
    search: '<svg class="i" viewBox="0 0 24 24"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>',
    up: '<svg class="i" viewBox="0 0 24 24"><path d="m18 15-6-6-6 6"/></svg>',
    down: '<svg class="i" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>',
    fold: '<svg class="i" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>',
    filter: '<svg class="i" viewBox="0 0 24 24"><path d="M22 3H2l8 9.46V19l4 2v-8.54L22 3z"/></svg>',
    sun: '<svg class="i sun" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg>',
    moon: '<svg class="i moon" viewBox="0 0 24 24"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>',
    pick: '<svg class="i" viewBox="0 0 24 24"><path d="M5 3a2 2 0 0 0-2 2"/><path d="M19 3a2 2 0 0 1 2 2"/><path d="M5 21a2 2 0 0 1-2-2"/><path d="M9 3h1"/><path d="M9 21h2"/><path d="M14 3h1"/><path d="M3 9v1"/><path d="M21 9v2"/><path d="M3 14v1"/><path d="m12 12 4 10 1.7-4.3L22 16Z"/></svg>',
    highlight: '<svg class="i" viewBox="0 0 24 24"><path d="m9 11-6 6v3h9l3-3"/><path d="m22 12-4.6 4.6a2 2 0 0 1-2.8 0l-5.2-5.2a2 2 0 0 1 0-2.8L14 4"/></svg>',
    comment: '<svg class="i" viewBox="0 0 24 24"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>',
    question: '<svg class="i" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><path d="M12 17h.01"/></svg>',
    close: '<svg class="i" viewBox="0 0 24 24"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>',
    send: '<svg class="i" viewBox="0 0 24 24"><path d="M14.54 21.69a.5.5 0 0 0 .94-.03l6.5-19a.5.5 0 0 0-.64-.64l-19 6.5a.5.5 0 0 0-.03.94l7.93 3.18a2 2 0 0 1 1.11 1.11z"/><path d="m21.85 2.15-10.94 10.94"/></svg>',
    copy: '<svg class="i" viewBox="0 0 24 24"><rect width="8" height="4" x="8" y="2" rx="1" ry="1"/><path d="M8 4H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/><path d="M16 4h2a2 2 0 0 1 2 2v4"/><path d="M21 14H11"/><path d="m15 10-4 4 4 4"/></svg>',
    trash: '<svg class="i" viewBox="0 0 24 24"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/><path d="M10 11v6"/><path d="M14 11v6"/></svg>',
    diff: '<svg class="i" viewBox="0 0 24 24"><path d="M12 3v14"/><path d="M5 10h14"/><path d="M5 21h14"/></svg>',
    more: '<svg class="i" viewBox="0 0 24 24"><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/></svg>',
    keys: '<svg class="i" viewBox="0 0 24 24"><path d="M10 8h.01"/><path d="M12 12h.01"/><path d="M14 8h.01"/><path d="M16 12h.01"/><path d="M18 8h.01"/><path d="M6 8h.01"/><path d="M7 16h10"/><path d="M8 12h.01"/><rect width="20" height="16" x="2" y="4" rx="2"/></svg>',
    check: '<svg class="i ck" viewBox="0 0 24 24"><path d="M20 6 9 17l-5-5"/></svg>',
    notes: '<svg class="i" viewBox="0 0 24 24"><path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M8 13h8"/><path d="M8 17h5"/></svg>',
    download: '<svg class="i" viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5"/><path d="M12 15V3"/></svg>',
    undo: '<svg class="i" viewBox="0 0 24 24"><path d="M3 7v6h6"/><path d="M21 17a9 9 0 0 0-9-9 9 9 0 0 0-6 2.3L3 13"/></svg>',
    read: '<svg class="i" viewBox="0 0 24 24"><path d="M18 6 7 17l-5-5"/><path d="m22 10-7.5 7.5L13 16"/></svg>',
    sliders: '<svg class="i" viewBox="0 0 24 24"><path d="M21 4h-7"/><path d="M10 4H3"/><path d="M21 12h-9"/><path d="M8 12H3"/><path d="M21 20h-5"/><path d="M12 20H3"/><path d="M14 2v4"/><path d="M8 10v4"/><path d="M16 18v4"/></svg>'
  };

  function ready(fn) {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', fn);
    else fn();
  }
  /* Revision of a page: FNV-1a hash of <main> as written, taken before any decoration */
  function hashStr(s) {
    var h = 0x811c9dc5;
    for (var i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193); }
    return (h >>> 0).toString(36);
  }
  /* ================= Code colours: a small tokenizer, and CSS highlights that leave the page's nodes alone =================
     codeTokens(lang, text) cuts a code block into coloured pieces; colourCode(main) hands them to the CSS Custom
     Highlight API, which paints ranges of text and adds no element, so comments, copies, search hits and change marks
     read the block as written. Each language is one regular expression, tried at every place in a fixed order of
     groups, and at most one function for its words. Every pattern runs in linear time: two alternatives of a loop
     never start with the same character, a string or comment left open ends at the line or the text, and what must
     be closed to count (${, an f-string's field, a regular expression, #[) is looked for over a short stretch. */
  var CODE = ['comment', 'string', 'keyword', 'number', 'name', 'ref'];
  var COMMENT = 0, STRING = 1, KEYWORD = 2, NUMBER = 3, NAME = 4, REF = 5;
  var GROUPS = ['skip', 'comment', 'string', 'regex', 'block', 'ref', 'name', 'key', 'number', 'punct', 'word'];
  var LETTER = 'A-Za-z_\\u00C0-\\u024F\\u0370-\\u1FFF\\u3040-\\uD7FF';
  var WORD = '[' + LETTER + '$][' + LETTER + '\\d$]*';
  var DQ = /"[^"\\\n]*(?:\\[\s\S][^"\\\n]*)*"?/.source, SQ = DQ.replace(/"/g, "'"); /* on one line, \ escapes */
  var DQ3 = /"""[^"\\]*(?:(?:\\[\s\S]|"(?!""))[^"\\]*)*(?:""")?/.source, SQ3 = DQ3.replace(/"/g, "'");
  /* An f-string on one line: the quotes in a field's braces do not end it, the string's own included (Python 3.12) */
  var FIELD = /\{\{|\{(?:[^{}"'\n]|"[^"\n]{0,100}"|'[^'\n]{0,100}'|\{[^{}"'\n]{0,100}\}){0,200}\}/.source;
  var FDQ = /"(?!"")[^"\\\n{]*(?:(?:FIELD|\{|\\[\s\S])[^"\\\n{]*)*"?/.source.replace('FIELD', function () { return FIELD; });
  var FSQ = /'(?!'')[^'\\\n{]*(?:(?:FIELD|\{|\\[\s\S])[^'\\\n{]*)*'?/.source.replace('FIELD', function () { return FIELD; });
  var BLOCK = /\/\*[\s\S]*?(?:\*\/|(?![\s\S]))/.source; /* a C comment, to the end when left open */
  var NUM = /(?:0[xX][\da-fA-F_]+n?|0[bB][01_]+|0[oO][0-7_]+|(?:\d[\d_]*(?:\.(?![.\w])|\.\d[\d_]*)?|\.\d[\d_]*)(?:[eE][+-]?\d+)?(?:[iuf]\d+|[iu]size|[jJn])?)/.source;
  var SHREF = /\$(?:[A-Za-z_]\w*|\d+|\{[^}\n]{0,200}\}|[?#@*!$-](?![\w']))/.source;
  var CALL = /\(/y, SPACED_CALL = /\s*\(/y, NO_ARGS = /[ \t]*\([ \t]*\)/y, COLON = /\s*:/y, EQUALS = /[ \t]*=/y;

  function wordSet(s) {
    var o = Object.create(null);
    s.split(' ').forEach(function (w) { o[w] = 1; });
    return o;
  }
  /* The regular expression of a language from its groups; g to walk the text, m so ^ is the start of a line */
  function grammar(o) {
    o.re = new RegExp(GROUPS.map(function (g) { return '(' + (o[g] || '(?!)') + ')'; }).join('|'), 'gm');
    return o;
  }
  function at(re, text, i) { re.lastIndex = i; return re.test(text); }
  function lineStart(text, i) { return i ? text.lastIndexOf('\n', i - 1) + 1 : 0; }
  /* The place of the last character before i that is no space or tab, -1 when there is none */
  function lastInk(text, i) {
    while (--i >= 0 && (text[i] === ' ' || text[i] === '\t')) { /* go on */ }
    return i;
  }

  /* A word of most languages: a name after def, class, CREATE TABLE; a keyword; a function where the language asks */
  function plainWord(L, st, text, i, end) {
    var t = text.slice(i, end), k = L.anyCase ? t.toLowerCase() : t, kw = L.kw[k];
    var named = st.def >= 0 && /^[\s*!]*$/.test(text.slice(st.def, i));
    st.def = -1;
    if (text[i - 1] === '.' && text[i - 2] !== '.' && k !== 'await') kw = 0; /* a property: x.default, t.order */
    if (kw && L.notKey && !L.notKey[k] && at(COLON, text, end)) kw = 0; /* a key: { class: 1 } */
    if (kw && L.soft && L.soft[k] && !at(L.soft[k], text, end)) kw = 0;
    if (kw) {
      if ((L.def && L.def[k]) || (named && L.anyCase)) st.def = end; /* CREATE TABLE IF NOT EXISTS x */
      return KEYWORD;
    }
    return named || (L.call && at(L.call, text, end)) ? NAME : -1;
  }
  /* SPARQL and Turtle: a prefixed name, coloured as the type after a (or rdf:type), or as a function before ( */
  function rdfWord(L, st, text, i, end) {
    var t = text.slice(i, end), typed = st.type >= 0 && /^[\s,]*$/.test(text.slice(st.type, i));
    st.type = -1;
    if (t === 'a' || t === 'rdf:type') { st.type = end; return t === 'a' ? KEYWORD : -1; }
    if (t.indexOf(':') < 0) return plainWord(L, st, text, i, end);
    if (typed) st.type = end; /* a ex:Wall, ex:Element */
    return typed || (L.call && at(L.call, text, end)) ? NAME : -1;
  }
  /* Shell: a keyword counts only where a command starts, so the words of "echo wait for it" stay plain */
  function shellWord(L, st, text, i, end) {
    var t = text.slice(i, end), b = lastInk(text, i), p = text[b];
    var named = st.def >= 0 && b === st.def - 1;
    var cmd = b < 0 || (p === '\n' ? text[b - 1] !== '\\' : /[;|&(){`!$]/.test(p)) || b === st.cmd - 1;
    st.def = -1;
    if (named) return NAME;
    if (t === 'in' && st.loop) { st.loop = false; return KEYWORD; }
    if (cmd && L.kw[t]) {
      if (/^(?:for|case|select)$/.test(t)) st.loop = true;
      if (/^(?:if|then|elif|else|while|until|do|time)$/.test(t)) st.cmd = end;
      if (t === 'function') st.def = end;
      return KEYWORD;
    }
    if (/^\d+(?:\.\d+)?$/.test(t)) return NUMBER;
    return cmd && at(NO_ARGS, text, end) ? NAME : -1;
  }
  /* A here-document's body stays plain, and so do the bodies of the others on its line, one after the other; the rest
     of the line is shell */
  function heredoc(L, st, text, i, end, out) {
    if (st.noHere) return end;
    var word = /[A-Za-z_]\w*/.exec(text.slice(i, end))[0];
    if (st.words) { st.words.push(word); return end; } /* the rest of a line, read below */
    var nl = text.indexOf('\n', end), pos = bodyEnd(text, nl, word), words = [];
    st.noHere = pos < 0; /* once per block: a text of open ones is not read again and again */
    if (st.noHere) return end;
    var rest = scan(L, text.slice(end, nl), words);
    for (var k = 0; k < rest.length; k += 3) out.push(rest[k] + end, rest[k + 1] + end, rest[k + 2]);
    for (k = 0; k < words.length && !st.noHere; k++) {
      var next = bodyEnd(text, pos, words[k]);
      if (next < 0) st.noHere = true; else pos = next;
    }
    return pos;
  }
  /* The end of the line that holds only the word, after the line break at nl; -1 when there is none */
  function bodyEnd(text, nl, word) {
    var stop = new RegExp('^[\\t ]*' + word + '[\\t ]*$', 'gm');
    stop.lastIndex = nl + 1;
    return nl >= 0 && stop.test(text) ? stop.lastIndex : -1;
  }
  /* JSON, TOML, YAML: the words that are values */
  function valueWord(L, st, text, i, end) {
    var t = text.slice(i, end);
    if (L.keyAfter && at(L.keyAfter, text, end)) {
      var p = text[lastInk(text, i)];
      if (p === undefined || p === '\n' || p === '{' || p === ',') return KEYWORD;
    }
    return /^(?:true|false|null|~|[+-]?(?:0x[\da-fA-F_]+|\d[\d_]*(?:\.\d*)?(?:[eE][+-]?\d+)?))$/.test(t) ? NUMBER : -1;
  }
  /* YAML's | and > texts stay plain: every line indented deeper than the key (or the dash) they belong to */
  function yamlText(L, st, text, i, end) {
    var from = lineStart(text, i), lead = /^[ \t]*(?:-[ \t]+)*/.exec(text.slice(from, i))[0];
    var depth = from + lead.length === i ? Math.max(lead.lastIndexOf('-'), -1) : lead.length, pos = end;
    while (pos < text.length) { /* pos is at a line's end */
      var next = text.indexOf('\n', pos + 1), line = text.slice(pos + 1, next < 0 ? text.length : next);
      if (/\S/.test(line) && /^[ \t]*/.exec(line)[0].length <= depth) break;
      pos = next < 0 ? text.length : next;
    }
    return pos;
  }
  function stepWord(L, st, text, i, end) {
    var t = text.slice(i, end);
    if (L.kw[t.toUpperCase()]) return KEYWORD;
    return /^IFC[A-Z]/i.test(t) || at(SPACED_CALL, text, end) ? NAME : -1;
  }
  /* Rust's r#"…"#, with any number of # */
  function rawString(L, st, text, i, end, out) {
    var stop = text.indexOf('"' + text.slice(text.indexOf('#', i), end - 1), end), to = stop < 0 ? text.length : stop + end - text.indexOf('#', i);
    out.push(i, to, STRING);
    return to;
  }
  /* Cypher: labels and relationship types after a colon, which inside { } is a map's */
  function cypherWord(L, st, text, i, end) {
    var inMap = st.open[st.open.length - 1] === '{', p = text[i - 1];
    if (inMap && at(COLON, text, end)) return -1;
    if (!inMap && (p === ':' || (p === '|' && st.open.length && !/[.(]/.test(text.charAt(end))))) return NAME;
    return plainWord(L, st, text, i, end);
  }
  var REGEX = /^\/(?:[^\\\/\[\n]|\\.|\[(?:[^\]\\\n]|\\.)*\])+\/[a-z]*/;
  /* A / starts a regular expression after an operator, an opening bracket or return, else it divides */
  function regexHere(text, i) {
    var b = i;
    while (--b >= 0 && /\s/.test(text[b])) { /* go on */ }
    if (b < 0 || /[(,=:[!&|?{};+*%~^-]/.test(text[b]) || (text[b] === '>' && text[b - 1] === '=')) return true;
    return /(?:^|[^\w$.])(?:return|typeof|case|in|of|do|else|void|delete)$/.test(text.slice(Math.max(0, b - 10), b + 1));
  }
  /* A # starts a comment at the start of a word, not in a#b or a URL */
  function wordStart(text, i) { return i === 0 || /[\s;|&()]/.test(text[i - 1]); }

  var CLANG = { comment: '//[^\\n]*|' + BLOCK };
  var IRI = /<(?!\?)[^<>"{}|^`\\\s]*>/.source;
  var PNAME = '(?:[' + LETTER + '][' + LETTER + '\\d.-]{0,60})?:(?:[' + LETTER + '\\d.%:-]*[' + LETTER + '\\d%:-])?|[' + LETTER + '][' + LETTER + '\\d-]*';
  var CODE_LANGS = {
    python: { comment: '#[^\\n]*', name: '^[ \\t]*@[\\w.]+', number: NUM, word: WORD,
      string: '(?:[fFtT][rR]?|[rR][fFtT])(?:' + FDQ + '|' + FSQ + ')|(?:[rRbBuUfFtT]{1,2})?(?:' + [DQ3, SQ3, DQ, SQ].join('|') + ')',
      kw: wordSet('False None True and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield'),
      def: wordSet('def class') },
    bash: { skip: '\\\\[\\s\\S]|<<<', comment: '#', commentAt: wordStart,
      string: "\\$'[^'\\\\]*(?:\\\\[\\s\\S][^'\\\\]*)*'|'[^']*'|" + '"[^"\\\\]*(?:\\\\[\\s\\S][^"\\\\]*)*"',
      inString: new RegExp('\\\\[\\s\\S]|(' + SHREF + ')', 'g'),
      block: '<<-?[ \\t]*(?:"[A-Za-z_]\\w*"|\'[A-Za-z_]\\w*\'|[A-Za-z_]\\w*)', onBlock: heredoc,
      ref: SHREF, word: '[' + LETTER + '\\d./:@%+,~=-]+', onWord: shellWord,
      kw: wordSet('if then elif else fi for while until do done case esac select function time return break continue exit export local readonly declare unset source set shift trap eval exec') },
    sql: { skip: '::|"[^"\\n]*"?|`[^`\\n]*`?', comment: '--[^\\n]*|' + BLOCK, string: "'[^']*'?", number: NUM,
      ref: '[:@][A-Za-z_]\\w*|\\$\\w+', word: WORD, anyCase: true, call: CALL,
      kw: wordSet('select from where and or not in is null like ilike between exists all any distinct as on using join inner left right full outer cross lateral natural group by order having limit offset union intersect except with recursive insert into values update set delete create replace alter drop table view index function procedure trigger schema database temp temporary materialized if primary foreign key references unique check default constraint cascade case when then else end asc desc nulls first last over partition rows range unbounded preceding following current row filter qualify window returning conflict do nothing begin commit rollback transaction explain analyze pragma attach copy to true false returns declare grant revoke truncate add column rename cast fetch interval'),
      def: wordSet('table view index function procedure trigger schema database') },
    sparql: { comment: '#[^\\n]*', string: [IRI, DQ3, SQ3, DQ, SQ].join('|'), ref: '[?$][' + LETTER + '\\d]+|_:[\\w.-]+',
      skip: '@[A-Za-z][\\w-]*', number: NUM, word: PNAME, onWord: rdfWord, anyCase: true, call: SPACED_CALL,
      kw: wordSet('base prefix select distinct reduced construct describe ask from named where order by asc desc group having limit offset values undef optional graph union minus filter bind as service silent exists not in insert delete data into with using load clear drop create add move copy to default all separator true false') },
    turtle: { comment: '#[^\\n]*', string: [IRI, DQ3, SQ3, DQ, SQ].join('|'), ref: '_:[\\w.-]+',
      key: '@(?:prefix|base)\\b', skip: '@(?!(?:prefix|base)\\b)[A-Za-z][\\w-]*', number: NUM, word: PNAME, onWord: rdfWord,
      anyCase: true, kw: wordSet('prefix base graph true false') },
    json: { comment: CLANG.comment, string: DQ, stringKey: COLON, number: '-?' + NUM, word: WORD, onWord: valueWord },
    toml: { comment: '[#;]', commentAt: function (text, i) { return text[i] === '#' ? wordStart(text, i) : i === 0 || text[i - 1] === '\n'; },
      string: [DQ3, SQ3, DQ, "'[^'\\n]*'"].join('|'), stringKey: EQUALS,
      name: '^[ \\t]*\\[\\[?[^\\]\\[\\n,]*\\]\\]?(?=[ \\t]*(?:$|[#;]))',
      word: '[' + LETTER + '\\d.+-]+', onWord: valueWord, keyAfter: EQUALS },
    yaml: { comment: '#', commentAt: wordStart, string: DQ + "|'[^'\\n]*'", stringKey: /:(?:[ \t]|$)/my,
      key: '^[ \\t]*(?:-[ \\t]+)*(?!-[ \\t])(?:"[^"\\n]*"|\'[^\'\\n]*\'|[^\\s"\'#\\[\\]{},&*!|>%@`][^\\n#]*?)(?=:(?:[ \\t]|$))',
      block: '[|>][+-]?\\d?[+-]?[ \\t]*$', onBlock: yamlText,
      ref: '[&*][A-Za-z][\\w-]*(?=[ \\t,\\]}]|$)', name: '![\\w!/.:-]+', word: '[^\\s"\'#,\\[\\]{}:][^\\s,\\[\\]{}:]*', onWord: valueWord, keyAfter: /:[ \t]/y },
    js: { skip: '\\.{2,}', comment: CLANG.comment, string: [DQ, SQ, DQ.replace(/"/g, '`').replace(/\\n/g, '')].join('|'),
      regex: '\\/', number: NUM, word: WORD,
      kw: wordSet('break case catch class const continue debugger default delete do else export extends false finally for function if import in instanceof let new null return static super switch this throw true try typeof undefined var void while with yield async await of from as type interface enum implements namespace declare readonly abstract satisfies keyof infer private protected public'),
      notKey: wordSet('default null true false undefined this super'), def: wordSet('class function interface enum namespace type'),
      soft: { type: /\s+[A-Za-z_$][\w$]*\s*[=<]/y, of: /\s+[^\s:=,)]/y, from: /\s*["'`]/y, as: /\s+[\w{*]/y, async: /\s*(?:\(|[A-Za-z_$])/y } },
    ifc: { comment: BLOCK, string: "'[^'\\n]*'?|\"[^\"\\n]*\"?", ref: '#\\d+', key: '\\.[A-Za-z_]\\w*\\.',
      number: '[+-]?\\d+(?:\\.\\d*)?(?:[eE][+-]?\\d+)?', word: '[A-Za-z_][\\w-]*', onWord: stepWord,
      kw: wordSet('ISO-10303-21 END-ISO-10303-21 HEADER DATA ENDSEC') },
    cypher: { skip: '`[^`\\n]*`?|\\.{2,}', comment: CLANG.comment, string: DQ + '|' + SQ, ref: '\\$\\w+', number: NUM, punct: '[()\\[\\]{}]',
      word: WORD, onWord: cypherWord, anyCase: true, call: CALL,
      kw: wordSet('match optional where return with create merge set delete detach remove unwind as order by skip limit union all distinct and or not xor in starts ends contains is null true false case when then else end call yield on asc desc foreach exists using index constraint for require load csv from headers') },
    rust: { skip: '\\.{2,}=?', comment: CLANG.comment, number: NUM, word: WORD, ref: "'[A-Za-z_]\\w*", name: '#!?\\[[^\\]\\n]{0,300}\\]',
      block: 'b?r#+"', onBlock: rawString,
      string: ['b?r"[^"]*"?',
        'b?"[^"\\\\]*(?:\\\\[\\s\\S][^"\\\\]*)*"?',
        "b?'(?:[^'\\\\\\n\\uD800-\\uDFFF]|[\\uD800-\\uDBFF][\\uDC00-\\uDFFF]|\\\\(?:u\\{[\\da-fA-F_]*\\}|x[\\da-fA-F]{2}|.))'"].join('|'),
      kw: wordSet('as async await break const continue crate dyn else enum extern false fn for if impl in let loop macro_rules match mod move mut pub ref return self Self static struct super trait true type unsafe use where while'),
      def: wordSet('fn struct enum trait mod type macro_rules') }
  };
  var CODE_NAMES = { py: 'python', python3: 'python', sh: 'bash', shell: 'bash', zsh: 'bash', rq: 'sparql', ttl: 'turtle', jsonc: 'json',
    ini: 'toml', yml: 'yaml', javascript: 'js', mjs: 'js', jsx: 'js', ts: 'js', tsx: 'js', typescript: 'js', step: 'ifc', stp: 'ifc', rs: 'rust' };
  function codeLang(name) {
    var n = String(name || '').trim().toLowerCase();
    if (Object.prototype.hasOwnProperty.call(CODE_NAMES, n)) n = CODE_NAMES[n];
    return Object.prototype.hasOwnProperty.call(CODE_LANGS, n) ? n : '';
  }
  /* The coloured pieces of a text as a flat list: start, end, class (an index in CODE), start, end, class, … */
  function scan(L, text, words) {
    var re = L.re || grammar(L).re, out = [], st = { def: -1, type: -1, cmd: -1, open: [], words: words }, pos = 0, m;
    while (pos < text.length) {
      re.lastIndex = pos; /* set each time: a here-document reads its first line with the same expression */
      if (!(m = re.exec(text))) break;
      var i = m.index, end = i + m[0].length, g = 1, c = -1;
      while (m[g] === undefined) g++;
      pos = Math.max(end, i + 1);
      switch (GROUPS[g - 1]) {
        case 'comment':
          c = COMMENT;
          if (!L.commentAt) break;
          if (!L.commentAt(text, i)) c = -1; /* only now to the end of the line: many # in one word are read once */
          else { end = text.indexOf('\n', i); if (end < 0) end = text.length; pos = end; }
          break;
        case 'string':
          c = L.stringKey && at(L.stringKey, text, end) ? KEYWORD : STRING;
          if (L.inString && text[i] === '"') { inString(L, text, i, end, out); c = -1; }
          break;
        case 'regex':
          if (regexHere(text, i) && (m = REGEX.exec(text.slice(i, i + 400)))) { c = STRING; pos = end = i + m[0].length; }
          break;
        case 'block': pos = Math.max(pos, L.onBlock(L, st, text, i, end, out)); break;
        case 'ref': c = REF; break;
        case 'name': c = NAME; break;
        case 'key': c = KEYWORD; break;
        case 'number': c = NUMBER; break;
        case 'punct': if (/[([{]/.test(m[0])) st.open.push(m[0]); else st.open.pop(); break;
        case 'word': c = (L.onWord || plainWord)(L, st, text, i, end); break;
      }
      if (c < 0) continue;
      if (c === NAME || c === KEYWORD) i += /^[ \t]*(?:-[ \t]+)*/.exec(m[0])[0].length; /* a line's indent and YAML's dashes */
      if (i < end) out.push(i, end, c);
    }
    return out;
  }
  /* A shell string in double quotes, its variables apart */
  function inString(L, text, i, end, out) {
    var re = L.inString, s = text.slice(i, end), from = 0, m;
    re.lastIndex = 0;
    while ((m = re.exec(s))) {
      if (!m[1]) continue;
      if (m.index > from) out.push(i + from, i + m.index, STRING);
      from = re.lastIndex;
      out.push(i + m.index, i + from, REF);
    }
    if (from < s.length) out.push(i + from, end, STRING);
  }
  /* bn.codeTokens: [class, text] of every coloured piece, [] for a language without colours */
  function codeTokens(lang, text) {
    var n = codeLang(lang), t = n ? scan(CODE_LANGS[n], text) : [], out = [];
    for (var k = 0; k < t.length; k += 3) out.push([CODE[t[k + 2]], text.slice(t[k], t[k + 1])]);
    return out;
  }
  window.bn = window.bn || {};
  window.bn.codeTokens = codeTokens;

  /* Paints the page's code blocks. A block is read when it comes near the window (or the page prints), and again when
     its nodes change: a comment, a search hit or a change mark splits its text nodes, and a range knows its place only
     in the nodes it was made for. The change is seen before the next paint, so the colours never flicker. */
  var IN_LINE = /[ -~](?=[\w ])|\n(?=[\s\S])/g;
  var MAX_NODE = 20000, MAX_RANGES = 50000; /* what is above stays plain: a text without a place to cut, a class with more pieces on one page */
  function colourCode(main) {
    window.bn.paintCode = function () {}; /* paints the blocks no reader has come near yet, for a picture of the whole page */
    var reg = window.CSS && CSS.highlights;
    if (!reg || !window.Highlight || !window.StaticRange || !window.IntersectionObserver) return;
    CODE.forEach(function (c) { reg.delete('bn-code-' + c); }); /* what the build before this one painted */
    var blocks = new Map(), todo = new Set();
    [].forEach.call(main.querySelectorAll('pre[data-lang]'), function (pre) {
      var lang = codeLang(pre.getAttribute('data-lang'));
      if (lang) blocks.set(pre, { pre: pre, lang: lang, text: null, tokens: [], ranges: null });
    });
    if (!blocks.size) return;

    /* Where to cut a long text, 0 for nowhere: at a line's end, else in the line between two ASCII characters, the second
       a letter, digit or space, so that no emoji, accent or ligature such as => is cut in two */
    function cutPlace(s) {
      var nl = s.slice(2000, 6000).indexOf('\n');
      if (nl >= 0) return 2001 + nl;
      IN_LINE.lastIndex = 2000;
      return IN_LINE.test(s) ? IN_LINE.lastIndex : 0;
    }
    /* The text as the author wrote it: a deleted word that a change mark shows is no part of the code */
    function textNodes(pre) {
      var w = document.createTreeWalker(pre, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
        acceptNode: function (n) {
          return n.nodeType === 1 && n.matches('.bn-del, [data-bn-ui]') ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
        }
      }), list = [], n;
      while ((n = w.nextNode())) {
        if (n.nodeType !== 3) continue;
        /* WebKit paints a range in time that grows with the length of its text node: 12 s for 2,000 lines in one node,
           0.3 s in pieces */
        while (n.nodeValue.length > 6000) {
          var cut = cutPlace(n.nodeValue);
          if (!cut) break;
          var rest = n.splitText(cut);
          list.push(n);
          w.currentNode = n = rest;
        }
        list.push(n);
      }
      return list;
    }
    function read(b) {
      var nodes = textNodes(b.pre), text = nodes.map(function (n) { return n.nodeValue; }).join('');
      if (text !== b.text) {
        b.text = text;
        try { b.tokens = scan(CODE_LANGS[b.lang], text); } catch (e) { b.tokens = []; } /* an engine's limit on a freak line */
      }
      b.ranges = CODE.map(function () { return []; });
      var t = b.tokens, k = 0, from = 0;
      nodes.forEach(function (n) {
        var to = from + n.nodeValue.length, long = n.nodeValue.length > MAX_NODE;
        for (; k < t.length && t[k] < to; k += 3) {
          if (!long) b.ranges[t[k + 2]].push(new StaticRange({ startContainer: n, startOffset: Math.max(t[k], from) - from,
                                                    endContainer: n, endOffset: Math.min(t[k + 1], to) - from }));
          if (t[k + 1] > to) break; /* it goes on in the next node */
        }
        from = to;
      });
    }
    /* New Highlight objects every time, each made with all its ranges: WebKit's add() compares a range with every one
       before it, 1.3 s for 50,000, and its delete() is slow too. An engine limits the arguments of a call (WebKit: 65,536). */
    function paint() {
      if (!todo.size) return;
      todo.forEach(read);
      todo.clear();
      mo.takeRecords(); /* the cuts made above */
      CODE.forEach(function (c, i) {
        var all = [];
        blocks.forEach(function (b) { if (b.ranges) all = all.concat(b.ranges[i]); });
        reg.set('bn-code-' + c, Reflect.construct(Highlight, all.slice(0, MAX_RANGES)));
      });
    }
    function near(b) {
      var r = b.pre.getBoundingClientRect(), h = window.innerHeight;
      return r.height > 0 && r.bottom > -h && r.top < 2 * h;
    }
    var mo = track(new MutationObserver(function (records) {
      records.forEach(function (r) {
        var e = r.target.nodeType === 1 ? r.target : r.target.parentNode, b = e && blocks.get(e.closest('pre[data-lang]'));
        if (b && b.ranges) todo.add(b);
      });
      paint();
    }));
    var io = track(new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (!e.isIntersecting) return;
        io.unobserve(e.target);
        var b = blocks.get(e.target);
        if (!b.ranges) todo.add(b);
      });
      paint();
    }, { rootMargin: '100% 0px' }));
    window.bn.paintCode = function () {
      blocks.forEach(function (b) { if (!b.ranges) todo.add(b); });
      paint();
    };
    listen(window, 'beforeprint', window.bn.paintCode);
    blocks.forEach(function (b, pre) {
      mo.observe(pre, { childList: true, characterData: true, subtree: true });
      io.observe(pre);
    });
    /* The blocks in view before the first paint, once the rest of the page is built and its marks are in place */
    Promise.resolve().then(function () {
      if (!main.isConnected) return;
      blocks.forEach(function (b) { if (!b.ranges && near(b)) todo.add(b); });
      paint();
    });
  }

  /* One build of the page: chrome, page behaviour and review layer, with what it hangs on window and document in scope */
  var live = null;
  function boot(main) {
    root.setAttribute('data-bn-ready', '');
    var rev = hashStr(main.innerHTML);
    scope = { off: [] };
    buildChrome(main);
    var page = setupPage(main, rev);
    live = { main: main, page: page, review: setupReview(main, page, rev) };
  }
  ready(function () {
    var main = document.querySelector('main');
    if (!main || root.hasAttribute('data-bn-ready')) return;
    boot(main);
    window.bn = window.bn || {};
    window.bn.liveUpdate = liveUpdate;
    window.bn.reloadBlock = reloadBlock;
    window.bn.scrollState = scrollState;
    window.bn.scrollRestore = scrollRestore;
  });

  /* ================= Live reload: a new version of the page shown in place =================
     bn.liveUpdate(html) (review-sync.js calls it when the page's file changes) takes the current build down (its
     listeners, observers, commands and the nodes it added to body), puts the new <main> where the old one was, builds
     the page again and gives back what the reader had: the folds, open details, the panel, the search and its filter,
     the outline, a comment box being typed (on its text, else with a note that the text is gone), the focus and caret
     (a box in Vim NORMAL stays in NORMAL),
     and last the scroll position, kept on the blocks that were in view. Answers and notes come back from storage.
     Highlight mode, when on, stays on. It waits while the reader is in the middle of something (a dialog, the palette, the
     figure viewer, a menu, a leader key, an input method composing, a mouse button held or a highlight drag, the
     element picker, a text selection, an image uploading into a box), runs one update at a time and resolves once
     the new version shows; scripts that add to the page (rounds.js) hear tidemark:live-update on window. */
  var liveQ = Promise.resolve();
  function liveUpdate(html) {
    var p = liveQ.then(function () { return whenIdle(); }).then(function () { swapIn(String(html)); });
    liveQ = p.catch(function () {});
    return p;
  }
  function busyNow() {
    var lb = $('bn-lightbox'), sel = window.getSelection();
    return !!(modal || pal || lead || composing || pressed || (lb && !lb.hidden) ||
      (window.bn && bn.review && bn.review.picking && bn.review.picking()) ||
      document.body.classList.contains('bn-hl-drag') || /* a touch or pen highlight drag, which sends no mouse events */
      document.querySelector('dialog[open], textarea[aria-busy="true"]') || /* another script's dialog (Earlier rounds), an image uploading */
      [].some.call(document.querySelectorAll('[role=menu]'), function (m) { return m.getClientRects().length > 0; }) ||
      (sel && !sel.isCollapsed && sel.rangeCount && live && live.main.contains(sel.getRangeAt(0).commonAncestorContainer)));
  }
  /* What reloading the whole page would lose or interrupt: the app reloads itself onto a new version of the app only
     when this says '' and, while the app is hidden, only when it does not say 'lose' (apps/ui/src/lib/app-update.ts).
     'lose': a comment typed and not saved, an image uploading into a box, a Send to agent under way; 'busy': what
     bn.liveUpdate waits for, a finger on the screen, the focus in a text box. */
  var touching = false;
  ['touchstart', 'touchend', 'touchcancel'].forEach(function (t) {
    window.addEventListener(t, function (e) { touching = e.touches.length > 0; }, { capture: true, passive: true });
  });
  function typingBox(t) {
    if (!t) return false;
    if (t.isContentEditable) return true;
    if (t.tagName === 'TEXTAREA') return !t.readOnly && !t.disabled;
    return t.tagName === 'INPUT' && /^(text|search|email|url|tel|password|number)$/.test(t.type) && !t.readOnly && !t.disabled;
  }
  function reloadBlock() {
    var c = live && live.review ? live.review.capture() : null, p = c && c.pop;
    if (p && p.value.trim()) {
      var had = p.id && window.bn.review ? window.bn.review.comments().filter(function (x) { return x.id === p.id; })[0] : null;
      if (!had || (had.body || '') !== p.value) return 'lose';
    }
    if (document.querySelector('textarea[aria-busy="true"]') || (sendCtl && sendCtl.state().busy)) return 'lose';
    return busyNow() || touching || typingBox(document.activeElement) ? 'busy' : '';
  }
  function whenIdle() {
    return new Promise(function (done) {
      (function check() { if (busyNow()) setTimeout(check, 200); else done(); })();
    });
  }
  var BLOCKS = 'h1, h2, h3, h4, h5, h6, p, li, pre, blockquote, figure, table, dt, dd, summary, .question, .callout';
  function liveText(n) {
    if (!n.querySelector('[data-bn-ui], .bn-del')) return norm(n.textContent).slice(0, 120);
    var c = n.cloneNode(true);
    [].forEach.call(c.querySelectorAll('[data-bn-ui], .bn-del'), function (b) { if (b.parentNode) b.parentNode.removeChild(b); });
    return norm(c.textContent).slice(0, 120);
  }
  function liveBlocks(main) {
    return [].filter.call(main.querySelectorAll(BLOCKS), function (n) {
      var u = n.parentNode.closest('[data-bn-ui]');
      return !(u && main.contains(u));
    });
  }
  /* The block's text and its place among the blocks with the same tag and text */
  function liveKey(n, all) {
    var k = n.tagName + '|' + liveText(n), ord = 0;
    for (var i = 0; i < all.length && all[i] !== n; i++) {
      if (all[i].tagName === n.tagName && liveText(all[i]) === k.slice(n.tagName.length + 1)) ord++;
    }
    return { key: k, ord: ord };
  }
  function liveFind(main, a) {
    if (a.id) { var t = document.getElementById(a.id); if (t && main.contains(t)) return t; }
    var all = liveBlocks(main), hits = [];
    all.forEach(function (n) { if (n.tagName + '|' + liveText(n) === a.key) hits.push(n); });
    return hits[Math.min(a.ord, hits.length - 1)] || null;
  }
  /* The scroll position as the blocks in view, top first, with the offsets as a fallback; bn.scrollState and
     bn.scrollRestore also give it to the app, which keeps it across its own reload onto a new version (JSON-safe). */
  function scrollState() {
    var main = live.main, top = live.page.barH();
    var all = liveBlocks(main), seen = [];
    for (var i = 0; i < all.length && seen.length < 8; i++) {
      var r = all[i].getBoundingClientRect();
      if (!all[i].getClientRects().length || r.bottom <= top || r.top >= window.innerHeight) continue;
      if (r.top < top && all[i].children.length > 2) continue; /* a big container cut by the bar: its children say more */
      var k = all[i].id ? { key: '', ord: 0 } : liveKey(all[i], all);
      seen.push({ id: all[i].id || null, key: k.key, ord: k.ord, top: r.top });
    }
    return { anchors: seen, y: window.pageYOffset, x: window.pageXOffset };
  }
  /* The first block still on the page keeps its place on screen, else the offset */
  function scrollRestore(s) {
    if (!s || !live) return;
    var y = Number(s.y) || 0, anchors = s.anchors || [];
    for (var j = 0; j < anchors.length; j++) {
      var n = liveFind(live.main, anchors[j]);
      if (n && n.getClientRects().length) { y = window.pageYOffset + n.getBoundingClientRect().top - anchors[j].top; break; }
    }
    window.scrollTo({ top: Math.max(0, y), left: Number(s.x) || 0, behavior: 'instant' });
  }
  function liveCapture() {
    var main = live.main, page = live.page, s = {};
    s.scroll = scrollState();
    var a = document.activeElement, f = null;
    if (a && a !== document.body) {
      var card = a.closest('.question[data-id]');
      if (a.closest('.anno-pop')) f = { pop: true };
      else if (card) f = { q: card.getAttribute('data-id'), at: [].indexOf.call(card.querySelectorAll('textarea, input, button, select'), a) };
      else if (a.id) f = { id: a.id };
      if (f && vimOf.has(a) && vimOf.get(a).mode() === 'normal') f.normal = true;
      if (f && 'selectionStart' in a) {
        try { f.s = a.selectionStart; f.e = a.selectionEnd; f.d = a.selectionDirection; f.st = a.scrollTop; } catch (e) {}
      }
    }
    s.focus = f;
    s.folds = window.bnFold ? bnFold.state() : [];
    var sigs = {};
    s.details = [].map.call(main.querySelectorAll('details'), function (d) {
      var sm = d.querySelector('summary'), k = sm ? norm(sm.textContent) : '';
      sigs[k] = (sigs[k] || 0) + 1;
      return { key: k, ord: sigs[k] - 1, open: d.open };
    });
    var q = $('bn-q'), st = page.search.state();
    s.search = { q: q ? q.value : '', filter: st.filtering, cur: st.cur };
    s.toc = document.body.classList.contains('bn-toc-open');
    s.review = live.review.capture();
    return s;
  }
  function swapIn(html) {
    var doc = new DOMParser().parseFromString(html, 'text/html'), fresh = doc.querySelector('main');
    if (!fresh) throw new Error('the new version has no <main>');
    var s = liveCapture(), old = live.main, layout = old.closest('.bn-layout') || old, body = document.body;
    /* take the current build down */
    if (modal) modal.close(modal.cancel);
    leadEnd(); hold(null);
    if (scope) scope.off.forEach(function (off) { off(); });
    scope = null;
    for (var i = commands.length - 1; i >= 0; i--) if (commands[i].boot) commands.splice(i, 1);
    pageCursor = null;
    fresh = document.importNode(fresh, true);
    layout.parentNode.insertBefore(fresh, layout);
    [].slice.call(body.children).forEach(function (n) { if (n.hasAttribute('data-bn-ui') && n !== fresh) body.removeChild(n); });
    if (layout.parentNode) layout.parentNode.removeChild(layout);
    [].slice.call(body.classList).forEach(function (c) { if (/^bn-/.test(c)) body.classList.remove(c); });
    root.removeAttribute('data-bn-ready');
    /* build it again and give the reader's state back; the scroll goes last, as a search or a fold may move it */
    boot(fresh);
    var page = live.page;
    if (page.fold && page.fold.set) page.fold.set(s.folds);
    var sigs = {}, want = {};
    s.details.forEach(function (d) { want[d.key + '\u0000' + d.ord] = d.open; });
    [].forEach.call(fresh.querySelectorAll('details'), function (d) {
      var sm = d.querySelector('summary'), k = sm ? norm(sm.textContent) : '';
      sigs[k] = (sigs[k] || 0) + 1;
      var w = want[k + '\u0000' + (sigs[k] - 1)];
      if (w !== undefined && d.open !== w) d.open = w;
    });
    if (s.toc) page.tocOpen(true);
    if (s.search.q) page.search.restore(s.search.q, s.search.filter, s.search.cur);
    live.review.restore(s.review);
    var f = s.focus, t = null;
    if (f && f.pop) t = document.querySelector('.anno-pop textarea');
    else if (f && f.q) {
      var card = fresh.querySelector('.question[data-id="' + f.q.replace(/["\\]/g, '\\$&') + '"]');
      t = card && card.querySelectorAll('textarea, input, button, select')[f.at];
    } else if (f && f.id) t = document.getElementById(f.id);
    if (t && t.focus) {
      t.focus({ preventScroll: true }); /* a box takes the focus in INSERT */
      if (f.normal && vimOf.has(t)) vimOf.get(t).normal(); /* the caret below puts the block cursor back */
      if (f.s != null && t.setSelectionRange) {
        try { t.setSelectionRange(f.s, f.e, f.d || 'none'); t.scrollTop = f.st; } catch (e) {}
      }
    }
    if (doc.title) document.title = doc.title;
    publish();
    try { window.dispatchEvent(new CustomEvent('tidemark:live-update')); } catch (e) {}
    scrollRestore(s.scroll);
  }

  /* The app's window around a page in its reader (a frame of the same origin, with the review-sync.js the server puts
     in); null for a page from disk. */
  function appWindow() {
    try { return window.TutorSync && window.parent !== window && window.parent.location.href ? window.parent : null; } catch (err) { return null; }
  }
  function inApp() { return !!appWindow(); }

  /* ================= Chrome: skip link, top bar, layout, outline, lightbox ================= */
  function buildChrome(main) {
    var body = document.body;
    if (!main.id) main.id = 'content';
    main.classList.add('bn-main');
    var skip = ui(el('a', 'bn-skip', 'Skip to content'));
    skip.href = '#' + main.id;
    var bar = ui(el('header', 'bn-bar'));
    bar.id = 'top';
    bar.innerHTML =
      '<div class="bn-bar-in">' +
      '<button class="bn-btn bn-toc-btn" id="bn-toc-btn" type="button" aria-label="Contents" aria-expanded="false" title="Contents">' + ICON.toc + '</button>' +
      '<div class="bn-doc"><a class="bn-doc-title" id="bn-doc-title" href="#top" title="Back to top"></a></div>' +
      /* The actions: setupBar shows each one here or in the More menu, as the Customize bar dialog sets it. */
      '<span class="bn-acts" id="bn-acts">' +
      '<button class="bn-btn" id="bn-progress" type="button" aria-label="Reading progress" title="Reading progress">' + ICON.progress + '</button>' +
      '<div class="bn-search" id="bn-search" role="search">' + ICON.search +
      '<input id="bn-q" type="search" placeholder="Search this page" autocomplete="off" spellcheck="false" aria-label="Search this page">' +
      '<kbd>/</kbd><span class="bn-q-ctl"><span class="bn-count" id="bn-count" aria-live="polite"></span>' +
      '<button class="bn-btn" id="bn-prev" type="button" title="Previous match (Shift+Enter)" aria-label="Previous match">' + ICON.up + '</button>' +
      '<button class="bn-btn" id="bn-next" type="button" title="Next match (Enter)" aria-label="Next match">' + ICON.down + '</button>' +
      '<button class="bn-btn" id="bn-filter" type="button" aria-pressed="false" title="Show only matching rows and entries" aria-label="Filter to matches">' + ICON.filter + '</button>' +
      '</span></div>' +
      '<span class="bn-chg" id="bn-chg" hidden>' +
      '<button class="bn-btn bn-chg-tog" id="bn-chg-tog" type="button" aria-pressed="false" title="Show or hide the changes since you last read this page (d)">' + ICON.diff + '<span class="n" id="bn-chg-n"></span></button>' +
      '</span>' +
      '<button class="bn-btn bn-chg-step" id="bn-chg-prev" type="button" hidden title="Previous change ([)" aria-label="Previous change">' + ICON.up + '</button>' +
      '<button class="bn-btn bn-chg-step" id="bn-chg-next" type="button" hidden title="Next change (])" aria-label="Next change">' + ICON.down + '</button>' +
      '<button class="bn-btn bn-chg-read" id="bn-chg-read" type="button" hidden title="Mark this version as read: the marks go away and the next revision is compared against this one" aria-label="Mark as read">' + ICON.read + '</button>' +
      '<button class="bn-btn bn-pick" id="bn-pick" type="button" aria-pressed="false" aria-label="Pick" title="Pick: comment on an element (Cmd+Shift+E)">' + ICON.pick + '</button>' +
      '<button class="bn-btn bn-hl" id="bn-hl" type="button" aria-pressed="false" aria-label="Highlight" title="Highlight: drag over text with the pen or the mouse to comment on it; a finger still scrolls">' + ICON.highlight + '</button>' +
      /* The panel button: the comment symbol, or on a page with question cards the answered count in its place. */
      '<button class="bn-btn bn-comments" id="bn-comments" type="button" aria-pressed="false" title="Questions and comments (c)"><span class="bn-cicon">' + ICON.comment + '</span><span class="bn-qcount" id="bn-q-wrap" hidden>' + ICON.question + '<span class="n" id="bn-q-n">0/0</span></span></button>' +
      '</span>' +
      /* The actions not on the bar sit in the More menu, which stays at the right end; the app adds its own items
         to #bn-menu-app. */
      '<span class="bn-more-wrap" id="bn-more-wrap">' +
      '<button class="bn-btn bn-more" id="bn-more" type="button" aria-haspopup="menu" aria-expanded="false" aria-controls="bn-menu" aria-label="More" title="More actions and settings">' + ICON.more + '</button>' +
      '<div class="bn-menu" id="bn-menu" role="menu" aria-label="More" hidden>' +
      '<button class="bn-mi" id="bn-open-notes" type="button" role="menuitem" title="Notes on the whole page, not tied to one place">' + ICON.notes + '<span class="t">General notes</span><kbd>n</kbd></button>' +
      '<button class="bn-mi bn-send" id="bn-send" type="button" role="menuitem" hidden title="Send comments, answers and notes to the agent session that wrote this page">' + ICON.send + '<span class="t">Send to agent</span></button>' +
      '<button class="bn-mi" id="bn-export" type="button" role="menuitem" title="Copy comments, answers and notes as Markdown to the clipboard">' + ICON.copy + '<span class="t">Export Markdown</span><kbd>\u2318\u21e7X</kbd></button>' +
      '<button class="bn-mi" id="bn-download" type="button" role="menuitem" title="Save comments, answers and notes as a Markdown file">' + ICON.download + '<span class="t">Download Markdown</span></button>' +
      '<button class="bn-mi" id="bn-restore" type="button" role="menuitem" hidden title="Bring back the comments, answers and notes that the last revision cleared after your export">' + ICON.undo + '<span class="t">Restore cleared round</span></button>' +
      '<button class="bn-mi danger" id="bn-clear" type="button" role="menuitem" title="Clear all comments, answers and notes on this page">' + ICON.trash + '<span class="t">Clear all\u2026</span></button>' +
      '<button class="bn-mi bn-theme" id="bn-theme" type="button" role="menuitem">' + ICON.sun + ICON.moon + '<span class="t">Dark mode</span></button>' +
      '<button class="bn-mi" id="bn-vim" type="button" role="menuitemcheckbox" aria-checked="false" title="Vim keys in comment boxes, answers and general notes">' + ICON.keys + '<span class="t">Vim keys</span>' + ICON.check + '</button>' +
      '<div class="bn-menu-app" id="bn-menu-app" role="group"></div>' +
      '<div class="bn-menu-sep" role="separator"></div>' +
      '<button class="bn-mi" id="bn-customize" type="button" role="menuitem" title="Choose which actions sit on the bar and in which order">' + ICON.sliders + '<span class="t">Customize bar\u2026</span></button>' +
      '</div></span>' +
      '</div>';
    var layout = ui(el('div', 'bn-layout'));
    var toc = ui(el('nav', 'bn-toc'));
    toc.id = 'bn-toc';
    toc.setAttribute('aria-label', 'Contents');
    toc.innerHTML = '<p class="bn-toc-h">Contents</p><ol id="bn-toc-list"></ol>';
    main.parentNode.insertBefore(layout, main);
    layout.appendChild(toc);
    layout.appendChild(main);
    body.insertBefore(bar, body.firstChild);
    body.insertBefore(skip, bar);
    var lb = ui(el('div', 'bn-lightbox'));
    lb.id = 'bn-lightbox';
    lb.hidden = true;
    body.appendChild(lb);
  }

  /* ================= The bar's actions: on the bar or in the More menu, chosen per browser ================= */
  /* Each action has a bar form (a .bn-btn in #bn-acts, data-bar-item) and a menu form (a .bn-mi in the More menu,
     data-menu-item): one is the control the page wires up, the other a twin that clicks it and mirrors its state.
     localStorage bn-bar holds {order, bar} for this browser; without it the defaults follow the screen. The bar shows
     the ticked actions in order; while they do not fit, the last ones move into the menu, so More stays on screen.
     An action whose control is hidden (Send without a server, Changes without a baseline) is in neither place. */
  var BAR_ITEMS = [
    { id: 'progress', name: 'Reading progress', bar: 'bn-progress', icon: 'progress' },
    { id: 'search', name: 'Search', bar: 'bn-search', icon: 'search' },
    { id: 'changes', name: 'Changes', bar: 'bn-chg', act: 'bn-chg-tog', icon: 'diff' },
    { id: 'pick', name: 'Pick', bar: 'bn-pick', icon: 'pick' },
    { id: 'highlight', name: 'Highlight', bar: 'bn-hl', icon: 'highlight' },
    { id: 'panel', name: 'Comments panel', bar: 'bn-comments', icon: 'comment' },
    { id: 'notes', name: 'General notes', menu: 'bn-open-notes', icon: 'notes' },
    { id: 'send', name: 'Send to agent', menu: 'bn-send', icon: 'send' },
    { id: 'export', name: 'Export Markdown', menu: 'bn-export', icon: 'copy' },
    { id: 'download', name: 'Download Markdown', menu: 'bn-download', icon: 'download' },
    { id: 'clear', name: 'Clear all', menu: 'bn-clear', icon: 'trash' },
    { id: 'changes.prev', name: 'Previous change', bar: 'bn-chg-prev', icon: 'up' },
    { id: 'changes.next', name: 'Next change', bar: 'bn-chg-next', icon: 'down' },
    { id: 'changes.read', name: 'Mark as read', bar: 'bn-chg-read', icon: 'read' },
    { id: 'theme', name: 'Dark mode', menu: 'bn-theme', icon: 'moon' },
    { id: 'vim', name: 'Vim keys', menu: 'bn-vim', icon: 'keys' }
  ];
  /* A page with items (data-item-id): Mark as read there is the item's, so the change view's command says what it clears. */
  function hasItems() { return !!document.querySelector('main [data-item-id]'); }
  function readName() { return hasItems() ? 'Mark changes as read' : 'Mark as read'; }
  function barDefault() {
    var sw = (window.screen && screen.width) || innerWidth, sh = (window.screen && screen.height) || innerHeight;
    var coarse = !!(window.matchMedia && matchMedia('(pointer: coarse)').matches);
    if (Math.min(sw, sh) < 600) return ['progress', 'highlight', 'panel'];
    if (sw < 1100 || coarse) return ['progress', 'search', 'changes', 'highlight', 'panel'];
    return ['progress', 'search', 'changes', 'pick', 'highlight', 'panel'];
  }
  function setupBar() {
    var KEY = 'bn-bar', inner = document.querySelector('.bn-bar-in'), acts = $('bn-acts'), menu = $('bn-menu');
    var app = $('bn-menu-app'), moreWrap = $('bn-more-wrap'), byId = Object.create(null);
    /* this build's copy of the list, which it fills with its own controls (bn.liveUpdate builds the bar again) */
    var items = BAR_ITEMS.map(function (s) { var it = {}; for (var k in s) it[k] = s[k]; return it; });
    items.forEach(function (it) {
      if (it.id === 'changes.read') { it.name = readName(); $(it.bar).setAttribute('aria-label', it.name); }
      byId[it.id] = it;
      var own = $(it.bar || it.menu), act = $(it.act || it.bar || it.menu), twin;
      it.own = own; it.act = act;
      if (it.bar) {
        /* a menu item for a bar control: a check mark when the control is a toggle */
        var toggle = act.hasAttribute('aria-pressed');
        twin = el('button', 'bn-mi');
        twin.type = 'button';
        twin.setAttribute('role', toggle ? 'menuitemcheckbox' : 'menuitem');
        twin.innerHTML = ICON[it.icon] + '<span class="t"></span>' + (it.id === 'changes' ? '<span class="n"></span>' : '') +
          (toggle ? ICON.check : '');
        twin.querySelector('.t').textContent = it.name;
        twin.title = act.title || it.name;
        twin.addEventListener('click', function () {
          if (it.id !== 'search') { act.click(); return; }
          var c = commands.filter(function (x) { return x.id === 'search'; })[0];
          if (c) c.run();
        });
        it.barForm = own; it.menuForm = twin;
      } else {
        /* a bar button for a menu item: clicking it leaves the menu closed (barProxy) */
        twin = el('button', 'bn-btn' + (it.id === 'theme' ? ' bn-theme' : ''));
        twin.type = 'button';
        twin.innerHTML = it.id === 'theme' ? ICON.sun + ICON.moon : ICON[it.icon];
        twin.setAttribute('aria-label', it.id === 'theme' ? 'Dark or light mode' : it.name);
        if (own.getAttribute('role') === 'menuitemcheckbox') twin.setAttribute('aria-pressed', 'false');
        twin.addEventListener('click', function () {
          barProxy = true;
          try { own.click(); } finally { barProxy = false; }
        });
        it.barForm = twin; it.menuForm = own;
      }
      it.barForm.setAttribute('data-bar-item', it.id);
      it.menuForm.setAttribute('data-menu-item', it.id);
      mirror(it);
    });
    /* The twin follows its control: hidden, disabled, pressed or checked, the title and the count of changes. */
    function mirror(it) {
      var own = it.own, act = it.act;
      if (it.bar) {
        var m = it.menuForm;
        if (m.hidden !== own.hidden) m.hidden = own.hidden;
        if (m.disabled !== !!act.disabled) m.disabled = !!act.disabled;
        if (act.hasAttribute('aria-pressed')) m.setAttribute('aria-checked', act.getAttribute('aria-pressed'));
        var n = m.querySelector('.n'), src = act.querySelector('.n');
        if (n && src && n.textContent !== src.textContent) n.textContent = src.textContent;
      } else {
        var b = it.barForm;
        if (b.hidden !== own.hidden) b.hidden = own.hidden;
        if (b.disabled !== !!own.disabled) b.disabled = !!own.disabled;
        if (b.hasAttribute('aria-pressed')) b.setAttribute('aria-pressed', own.getAttribute('aria-checked') || 'false');
        var t = own.title || it.name;
        if (b.title !== t) b.title = t;
      }
    }
    var mo = track(new MutationObserver(function () { items.forEach(mirror); schedule(); }));
    items.forEach(function (it) {
      mo.observe(it.own, { attributes: true, attributeFilter: ['hidden', 'disabled', 'aria-pressed', 'aria-checked', 'title'] });
      if (it.act !== it.own) mo.observe(it.act, { attributes: true, attributeFilter: ['disabled', 'aria-pressed'] });
    });
    mo.observe($('bn-chg-n'), { childList: true, characterData: true, subtree: true });

    /* Settings: the stored order with unknown ids dropped and new ones appended (to the menu), else the defaults. The
       reading progress is only of use in sight, so a choice stored before it existed gets it first on the bar. */
    var order, onBar;
    function load() {
      var s = null;
      try { s = JSON.parse(localStorage.getItem(KEY) || 'null'); } catch (e) { s = null; }
      var ids = items.map(function (it) { return it.id; });
      if (s && Array.isArray(s.order) && Array.isArray(s.bar)) {
        order = s.order.filter(function (id, i) { return byId[id] && s.order.indexOf(id) === i; });
        ids.forEach(function (id) { if (order.indexOf(id) === -1) order.push(id); });
        onBar = {};
        s.bar.forEach(function (id) { if (byId[id]) onBar[id] = true; });
        if (s.order.indexOf('progress') === -1) {
          order.splice(order.indexOf('progress'), 1);
          order.unshift('progress');
          onBar.progress = true;
        }
      } else {
        order = ids;
        onBar = {};
        barDefault().forEach(function (id) { onBar[id] = true; });
      }
    }
    function save() {
      var s = { order: order.slice(), bar: order.filter(function (id) { return onBar[id]; }) };
      try { localStorage.setItem(KEY, JSON.stringify(s)); } catch (e) {}
    }
    load();

    function avail(id) { return !byId[id].own.hidden; }
    /* Puts nodes in this order before ref, moving nothing when they already are (a moved node loses the focus). */
    function arrange(parent, nodes, ref) {
      var now = [].slice.call(parent.children).filter(function (n) { return nodes.indexOf(n) !== -1; });
      var same = now.length === nodes.length && nodes.every(function (n, i) { return now[i] === n; }) &&
        (!ref || !nodes.length || nodes[nodes.length - 1].nextElementSibling === ref);
      if (!same) nodes.forEach(function (n) { parent.insertBefore(n, ref || null); });
    }
    function overflows() {
      /* the app zooms the bar against the text size: the padding is in the bar's own px, the rects in the screen's */
      var r = inner.getBoundingClientRect(), zoom = r.width / inner.offsetWidth || 1;
      var pad = (parseFloat(getComputedStyle(inner).paddingRight) || 0) * zoom;
      return moreWrap.getBoundingClientRect().right > r.right - pad + 0.5;
    }
    var placed = [];
    function place(ids) {
      items.forEach(function (it) {
        var b = ids.indexOf(it.id) !== -1;
        it.barForm.classList.toggle('bn-off', !b);
        it.menuForm.classList.toggle('bn-off', b);
      });
      placed = ids;
    }
    function layout() {
      items.forEach(mirror);
      arrange(acts, order.map(function (id) { return byId[id].barForm; }), null);
      /* the menu: the forms in order, Restore cleared round and other unmanaged items right after Clear all */
      var forms = order.map(function (id) { return byId[id].menuForm; });
      var extras = [], k = menu.firstElementChild;
      for (; k && k !== app; k = k.nextElementSibling) if (forms.indexOf(k) === -1) extras.push(k);
      var at = forms.indexOf(byId.clear.menuForm) + 1;
      arrange(menu, forms.slice(0, at).concat(extras, forms.slice(at)), app);
      var want = order.filter(function (id) { return onBar[id] && avail(id); });
      place(want);
      while (want.length && overflows()) { want = want.slice(0, -1); place(want); }
    }
    var queued = false;
    function schedule() {
      if (queued) return;
      queued = true;
      requestAnimationFrame(function () { queued = false; layout(); });
    }
    /* Measured again when the bar changes size (window, orientation), an action changes width (a count, a label) or
       the app adds to the bar. Each layout starts from the full wanted set, so the result is the same every time. */
    if (window.ResizeObserver) {
      var ro = track(new ResizeObserver(schedule)), watch = function () {
        [].forEach.call(inner.children, function (c) { if (c !== acts && !c.classList.contains('bn-doc')) ro.observe(c); });
      };
      ro.observe(inner);
      items.forEach(function (it) { ro.observe(it.barForm); });
      watch();
      track(new MutationObserver(function () { watch(); schedule(); })).observe(inner, { childList: true });
    }
    listen(window, 'resize', schedule);
    listen(window, 'orientationchange', schedule);
    layout();

    /* ---------- Customize bar dialog: one row per action, ticked ones sit on the bar; Up and Down order them ---------- */
    function openCustomize() {
      var list = el('ul', 'bn-bar-list');
      list.setAttribute('aria-label', 'Actions');
      function row(id, i) {
        var it = byId[id], li = el('li', 'bn-bar-row' + (avail(id) ? '' : ' off'));
        li.setAttribute('data-id', id);
        var ic = el('span', 'ic');
        ic.innerHTML = ICON[it.icon];
        var lab = el('label', 'nm');
        var box = el('input');
        box.type = 'checkbox';
        box.checked = !!onBar[id];
        box.setAttribute('aria-label', it.name + ' on the bar');
        box.addEventListener('change', function () {
          if (box.checked) onBar[id] = true; else delete onBar[id];
          save(); layout();
        });
        lab.appendChild(box);
        lab.appendChild(el('span', 't', it.name));
        if (!avail(id)) {
          lab.title = 'Not offered on this page';
          lab.appendChild(el('span', 'na', 'not on this page'));
        }
        li.appendChild(ic); li.appendChild(lab);
        [['up', -1, ICON.up], ['down', 1, ICON.down]].forEach(function (d) {
          var b = el('button', 'bn-btn mv ' + d[0]);
          b.type = 'button';
          b.innerHTML = d[2];
          b.setAttribute('aria-label', 'Move ' + it.name + ' ' + d[0]);
          b.title = d[0] === 'up' ? 'Move up' : 'Move down';
          b.disabled = d[1] < 0 ? i === 0 : i === order.length - 1;
          b.addEventListener('click', function () { move(id, d[1], d[0]); });
          li.appendChild(b);
        });
        return li;
      }
      function render(focusSel) {
        list.textContent = '';
        order.forEach(function (id, i) { list.appendChild(row(id, i)); });
        if (focusSel) {
          var li = list.querySelector('[data-id="' + focusSel[0] + '"]');
          var b = li && li.querySelector('.mv.' + focusSel[1]);
          if (b && b.disabled) b = li.querySelector('.mv:not(:disabled)');
          if (b) b.focus({ preventScroll: true });
          if (li && li.scrollIntoView) li.scrollIntoView({ block: 'nearest' });
        }
      }
      function move(id, d, dir) {
        var i = order.indexOf(id), j = i + d;
        if (j < 0 || j >= order.length) return;
        order = order.slice();
        order.splice(i, 1);
        order.splice(j, 0, id);
        save(); layout(); render([id, dir]);
      }
      function reset() {
        try { localStorage.removeItem(KEY); } catch (e) {}
        load(); layout(); render();
        var f = list.querySelector('input');
        if (f) f.focus({ preventScroll: true });
      }
      render();
      var d = dialog({
        title: 'Customize bar', cls: 'bn-bar-dlg', tabAll: true, cancel: false,
        body: ['Ticked actions sit on the bar in this order, the others in the More menu. When the bar is too narrow, the last ones move into the menu.', list],
        buttons: [{ label: 'Reset to default', keep: true, run: reset }, { label: 'Done', value: true, cls: 'primary', focus: true }]
      });
      var first = list.querySelector('input');
      if (first) first.focus({ preventScroll: true });
      return d;
    }
    $('bn-customize').addEventListener('click', function () { openCustomize(); });
    command({ id: 'bar.customize', name: 'Customize bar', help: 'Choose which actions sit on the bar and in which order',
              when: reviewable, run: function () { openCustomize(); } });

    return {
      state: function () {
        var ids = order.filter(avail);
        return {
          order: ids,
          bar: ids.filter(function (id) { return placed.indexOf(id) !== -1; }),
          menu: ids.filter(function (id) { return placed.indexOf(id) === -1; })
        };
      },
      open: function () { return !!openCustomize(); },
      layout: layout
    };
  }

  /* ================= Reading progress: a ring on the bar, filled as far as the screen's lower edge has come ================= */
  /* The ring counts what has come into view, so it is full at the end of the page, and its fill at the top already tells a
     short page from a long one. The time left is that share of the page's visible words at 200 a minute; a press says it
     in the toast. The label is not the title: a changing title would lay the bar out again on every scroll. */
  function setupProgress(main, say) {
    var btn = $('bn-progress'), words = -1, queued = false;
    var vv = window.visualViewport; // a pinch or the on-screen keyboard shrinks only this one
    function read() {
      var r = main.getBoundingClientRect(), edge = vv ? vv.offsetTop + vv.height : window.innerHeight;
      var end = r.bottom - edge < 2, part = end || !r.height ? 1 : (edge - r.top) / r.height; // 2 px: rounded scroll places
      if (words < 0) words = (main.innerText.match(/\S+/g) || []).length;
      part = Math.min(1, Math.max(0, part));
      var pct = end ? 100 : Math.min(99, Math.round(part * 100)), min = Math.round(words * (1 - part) / 200);
      return { pct: pct, left: end ? '' : min ? 'about ' + min + ' min left' : 'less than a minute left' };
    }
    function show() {
      queued = false;
      var p = read(), dash = p.pct + ' 100';
      [].forEach.call(document.querySelectorAll('.bn-bar .bn-ring'), function (c) {
        if (c.getAttribute('stroke-dasharray') !== dash) c.setAttribute('stroke-dasharray', dash);
      });
      btn.setAttribute('aria-label', 'Reading progress: ' + p.pct + ' %' + (p.left ? ', ' + p.left : ''));
    }
    function queue() {
      if (queued) return;
      queued = true;
      requestAnimationFrame(show);
    }
    function tell() {
      var p = read();
      say(p.left ? p.left.charAt(0).toUpperCase() + p.left.slice(1) + ', ' + p.pct + ' % read' : 'You are at the end of the page');
    }
    btn.addEventListener('click', tell);
    command({ id: 'progress', name: 'Reading progress', help: 'Say how much of the page is left to read', run: tell });
    listen(window, 'scroll', queue, { passive: true });
    listen(window, 'resize', queue);
    if (vv) { listen(vv, 'scroll', queue); listen(vv, 'resize', queue); }
    /* a section folded or opened, an image loaded: another length and other words in view; the root as well, for what
       moves the page without resizing it (the app's text size), and toggle for a fold that leaves it as long */
    function recount() { words = -1; queue(); }
    listen(main, 'toggle', recount, true);
    if (window.ResizeObserver) {
      var ro = track(new ResizeObserver(recount));
      ro.observe(main);
      ro.observe(document.documentElement);
    }
    queue();
  }

  /* ================= Changes since the last read: block and word diff against a stored baseline ================= */
  /* The baseline is the page text as last read in this browser (an export or Mark read); a first visit stores one
     silently. Every paragraph, list item, row and similar block is compared with it: a changed block marks inserted
     words and shows deleted ones struck through, a new block gets a green bar, removed blocks a red chip. Deleted
     text sits in data-bn-ui elements and insertions in inline marks, so the revision hash, comment anchors and the
     export still see the page as written. Runs on the clean page, before setupPage adds wrappers and controls. */
  function setupChanges(main, rev, links, nav) {
    var BLOCK = 'h1, h2, h3, h4, h5, h6, p, li, dt, dd, tr, pre, blockquote, figcaption, summary, caption, label, ' +
      '.kpi, .callout, .card, div, section, details, figure, math[display="block"]';
    var SKIPTXT = 'script, style, svg, textarea, noscript, [data-bn-ui], .bn-del';
    var BKEY = 'bn-read:' + docIdOf(), LKEY = 'bn-read-lru', KEEP = 40;
    var WORD = /[\p{L}\p{N}_]+|[^\s\p{L}\p{N}_]/gu, WORDONLY = /[\p{L}\p{N}_]+/gu;
    var body = document.body, group = $('bn-chg'), tog = $('bn-chg-tog'), cnt = $('bn-chg-n');
    /* The marks start off; the toggle (button, d, the menu) is remembered for every page in localStorage bn-chg-on. */
    var OKEY = 'bn-chg-on';
    function pref() { try { return localStorage.getItem(OKEY) === '1'; } catch (e) { return false; } }
    var stops = [], cur = -1, on = pref(), items = [], marked = [], pop = null, collapse = false;

    /* ---------- Storage: one baseline per page, the 40 most recently opened kept (their folds too) ---------- */
    function readJson(k) { try { return JSON.parse(localStorage.getItem(k) || 'null'); } catch (e) { return null; } }
    function lru() { var l = readJson(LKEY); return (l && typeof l === 'object') ? l : {}; }
    function evictOldest(l) {
      var ids = Object.keys(l).filter(function (k) { return 'bn-read:' + k !== BKEY; });
      if (!ids.length) return false;
      ids.sort(function (a, b) { return l[a] - l[b]; });
      try { localStorage.removeItem('bn-read:' + ids[0]); localStorage.removeItem('bn-fold:' + ids[0]); } catch (e) {}
      delete l[ids[0]];
      return true;
    }
    function touch() {
      var l = lru();
      l[BKEY.slice(8)] = Date.now();
      while (Object.keys(l).length > KEEP && evictOldest(l)) {}
      try { localStorage.setItem(LKEY, JSON.stringify(l)); } catch (e) {}
    }
    function saveBase(v) {
      var s = JSON.stringify(v), l = lru();
      for (var k = 0; k < 12; k++) {
        try { localStorage.setItem(BKEY, s); break; } catch (e) { if (!evictOldest(l)) break; }
      }
      try { localStorage.setItem(LKEY, JSON.stringify(l)); } catch (e) {}
      touch();
    }

    /* ---------- Blocks: own text of each block, whitespace collapsed, with a map back to the text nodes ---------- */
    var inl = new Map();
    /* The compare view (tidemark's <page url>?round=M&compare=N) gives the earlier round's page in the JSON block
       #bn-compare-base: its <main>, stripped of scripts, styles, frames and sources, sits off view a moment for its
       blocks, which are the baseline instead of the stored last read; nothing is stored or marked read. */
    var cmp = compareBase(), SINCE = cmp ? 'since ' + cmp.label : 'since your last read';
    function compareBase() {
      var s = document.querySelectorAll('script#bn-compare-base'), v;
      if (!s.length || !root.hasAttribute('data-tm-compare')) return null;
      try { v = JSON.parse(s[s.length - 1].textContent); } catch (e) { return null; }
      if (!v || typeof v.html !== 'string') return null;
      var doc = new DOMParser().parseFromString(v.html, 'text/html'), src = doc.querySelector('main') || doc.body;
      [].slice.call(src.querySelectorAll('script, style, link, iframe, frame, object, embed, template'))
        .forEach(function (e) { e.parentNode.removeChild(e); });
      [].slice.call(src.querySelectorAll('[src], [srcset], [poster]')).forEach(function (e) {
        e.removeAttribute('src'); e.removeAttribute('srcset'); e.removeAttribute('poster');
      });
      var box = document.createElement('main');
      box.hidden = true; box.style.display = 'none';
      while (src.firstChild) box.appendChild(document.adoptNode(src.firstChild));
      main.parentNode.insertBefore(box, main.nextSibling);
      var blocks = extract(box).map(function (m) { return [m.tag, m.str]; });
      box.parentNode.removeChild(box);
      return { label: String(v.label || 'the earlier round'), blocks: blocks };
    }
    function boxOf(n, b) {
      while (n && n !== b) {
        var d = inl.get(n);
        if (d === undefined) { d = /^inline/.test(getComputedStyle(n).display); inl.set(n, d); }
        if (!d) return n;
        n = n.parentNode;
      }
      return b;
    }
    function feed(m, t) {
      var s = t.nodeValue, box = boxOf(t.parentNode, m.el), i, ch;
      if (m.last && box !== m.last && !m.sp) { m.str += ' '; m.nodes.push(null); m.offs.push(0); m.sp = true; }
      m.last = box;
      for (i = 0; i < s.length; i++) {
        ch = s.charAt(i);
        if (/\s/.test(ch)) { if (m.sp) continue; m.str += ' '; m.sp = true; }
        else { m.str += ch; m.sp = false; }
        m.nodes.push(t); m.offs.push(i);
      }
    }
    function extract(top) {
      var out = [], byEl = new Map(), t, p, sk, b, m;
      top = top || main;
      var w = document.createTreeWalker(top, NodeFilter.SHOW_TEXT, null, false);
      while ((t = w.nextNode())) {
        p = t.parentNode;
        if (!p || !p.closest) continue;
        sk = p.closest(SKIPTXT);
        if (sk && top.contains(sk)) continue;
        b = p.closest(BLOCK);
        if (!b || !top.contains(b)) b = top;
        m = byEl.get(b);
        if (!m) {
          m = { el: b, tag: b.tagName.toLowerCase(), str: '', nodes: [], offs: [], sp: true, last: null };
          byEl.set(b, m); out.push(m);
        }
        feed(m, t);
      }
      return out.filter(function (x) {
        while (x.str.charAt(x.str.length - 1) === ' ') { x.str = x.str.slice(0, -1); x.nodes.pop(); x.offs.pop(); }
        return !!x.str;
      });
    }
    function tokens(s) {
      var out = [], m;
      WORD.lastIndex = 0;
      while ((m = WORD.exec(s))) out.push({ t: m[0], s: m.index, e: m.index + m[0].length });
      return out;
    }

    /* ---------- Diff: LCS with common prefix and suffix trimmed; null middle when it would be too large ---------- */
    function lcs(a, b, limit) {
      var n = a.length, m = b.length, s = 0, head = [], tail = [], mid = [], e1 = n, e2 = m, i, j;
      while (s < n && s < m && a[s] === b[s]) { head.push([s, s]); s++; }
      while (e1 > s && e2 > s && a[e1 - 1] === b[e2 - 1]) { e1--; e2--; tail.unshift([e1, e2]); }
      var N = e1 - s, M = e2 - s, big = false;
      if (N && M) {
        if (N * M > limit) big = true;
        else {
          var W = M + 1, dp = new Uint16Array((N + 1) * W);
          for (i = N - 1; i >= 0; i--) {
            for (j = M - 1; j >= 0; j--) {
              dp[i * W + j] = a[s + i] === b[s + j] ? dp[(i + 1) * W + j + 1] + 1 : Math.max(dp[(i + 1) * W + j], dp[i * W + j + 1]);
            }
          }
          i = 0; j = 0;
          while (i < N && j < M) {
            if (a[s + i] === b[s + j]) { mid.push([s + i, s + j]); i++; j++; }
            else if (dp[(i + 1) * W + j] >= dp[i * W + j + 1]) i++;
            else j++;
          }
        }
      }
      return { pairs: head.concat(mid, tail), big: big, s: s, e1: e1, e2: e2 };
    }
    function interner() {
      var ids = new Map();
      return function (k) { var v = ids.get(k); if (!v) { v = ids.size + 1; ids.set(k, v); } return v; };
    }
    function bag(s) {
      var m = new Map(), n = 0;
      (s.toLowerCase().match(WORDONLY) || []).forEach(function (w) { m.set(w, (m.get(w) || 0) + 1); n++; });
      return { m: m, n: n };
    }
    function dice(x, y) {
      var A = bag(x), B = bag(y), c = 0;
      if (!A.n || !B.n) return x === y ? 1 : 0;
      A.m.forEach(function (v, k) { var u = B.m.get(k); if (u) c += Math.min(u, v); });
      return 2 * c / (A.n + B.n);
    }
    /* Block alignment of any size: exact LCS while the middle stays small, else patience anchors (blocks that
       occur once on each side, longest increasing run) and the same again between consecutive anchors. */
    function align(a, b, s1, e1, s2, e2, out) {
      while (s1 < e1 && s2 < e2 && a[s1] === b[s2]) { out.push([s1, s2]); s1++; s2++; }
      var tail = [];
      while (e1 > s1 && e2 > s2 && a[e1 - 1] === b[e2 - 1]) { e1--; e2--; tail.unshift([e1, e2]); }
      if (e1 > s1 && e2 > s2) {
        if ((e1 - s1) * (e2 - s2) <= 4e6) {
          lcs(a.slice(s1, e1), b.slice(s2, e2), Infinity).pairs.forEach(function (p) { out.push([p[0] + s1, p[1] + s2]); });
        } else {
          var ca = new Map(), cb = new Map(), at = new Map(), x, j;
          for (x = s1; x < e1; x++) { ca.set(a[x], (ca.get(a[x]) || 0) + 1); at.set(a[x], x); }
          for (j = s2; j < e2; j++) cb.set(b[j], (cb.get(b[j]) || 0) + 1);
          var cand = [];
          for (j = s2; j < e2; j++) if (ca.get(b[j]) === 1 && cb.get(b[j]) === 1) cand.push([at.get(b[j]), j]);
          /* longest run of candidates increasing on the old side, patience sorting */
          var piles = [], back = [];
          cand.forEach(function (c, k) {
            var lo = 0, hi = piles.length;
            while (lo < hi) { var mid = (lo + hi) >> 1; if (cand[piles[mid]][0] < c[0]) lo = mid + 1; else hi = mid; }
            back[k] = lo ? piles[lo - 1] : -1;
            piles[lo] = k;
          });
          var chain = [];
          for (var k = piles.length ? piles[piles.length - 1] : -1; k >= 0; k = back[k]) chain.unshift(cand[k]);
          var px = s1, py = s2;
          chain.forEach(function (c) {
            align(a, b, px, c[0], py, c[1], out);
            out.push(c);
            px = c[0] + 1; py = c[1] + 1;
          });
          /* no anchor left: the gap stays unaligned and its blocks show as removed and new */
          if (chain.length) align(a, b, px, e1, py, e2, out);
        }
      }
      tail.forEach(function (p) { out.push(p); });
      return out;
    }
    /* Block level: status[j] is 'mod' or 'new' (else unchanged); removed groups sit after a new block index. */
    function diffBlocks(old, now) {
      var id = interner(), status = [], oldOf = [], removed = [];
      var a = old.map(function (o) { return id(o[0] + '|' + o[1]); });
      var b = now.map(function (c) { return id(c.tag + '|' + c.str); });
      var pairs = align(a, b, 0, a.length, 0, b.length, []);
      function gap(o0, o1, n0, n1) {
        var k = o0, rem = [], j, x, hit;
        var pairing = (o1 - o0) * (n1 - n0) <= 40000;
        for (j = n0; j < n1; j++) {
          hit = -1;
          if (pairing) {
            for (x = k; x < o1; x++) {
              if (old[x][0] === now[j].tag && dice(old[x][1], now[j].str) >= 0.4) { hit = x; break; }
            }
          }
          if (hit < 0) { status[j] = 'new'; continue; }
          for (x = k; x < hit; x++) rem.push(x);
          if (rem.length) { removed.push({ after: j - 1, items: rem }); rem = []; }
          status[j] = 'mod'; oldOf[j] = hit; k = hit + 1;
        }
        for (x = k; x < o1; x++) rem.push(x);
        if (rem.length) removed.push({ after: n1 - 1, items: rem });
      }
      var pi = -1, pj = -1;
      pairs.concat([[a.length, b.length]]).forEach(function (p) {
        gap(pi + 1, p[0], pj + 1, p[1]);
        pi = p[0]; pj = p[1];
      });
      return { status: status, oldOf: oldOf, removed: removed };
    }
    /* Word level inside a changed block: inserted ranges and deleted runs, positions in the new block string. */
    function wordOps(oldStr, m) {
      var to = tokens(oldStr), tn = tokens(m.str), id = interner();
      var r = lcs(to.map(function (t) { return id(t.t); }), tn.map(function (t) { return id(t.t); }), 1e6);
      var ops = [], pi = -1, pj = -1;
      r.pairs.concat([[to.length, tn.length]]).forEach(function (p) {
        var o0 = pi + 1, o1 = p[0], n0 = pj + 1, n1 = p[1];
        pi = p[0]; pj = p[1];
        if (n1 > n0) ops.push({ k: 'ins', at: tn[n0].s, e: tn[n1 - 1].e });
        if (o1 <= o0) return;
        var txt = oldStr.slice(to[o0].s, to[o1 - 1].e);
        /* next to an insertion: before it, or after it when the insertion clings to the previous word ("Kim, and") */
        if (n1 > n0 && n0 > 0 && tn[n0 - 1].e === tn[n0].s) ops.push({ k: 'del', at: tn[n1 - 1].e, txt: txt, pre: true });
        else if (n1 > n0) ops.push({ k: 'del', at: tn[n0].s, txt: txt, post: true });
        else if (o0 > 0 && n0 > 0 && to[o0 - 1].e === to[o0].s) ops.push({ k: 'del', at: tn[n0 - 1].e, txt: txt });
        else if (n1 < tn.length) ops.push({ k: 'del', at: tn[n1].s, txt: txt, post: true });
        else ops.push({ k: 'del', at: m.str.length, txt: txt, pre: true });
      });
      return ops;
    }

    /* ---------- Decoration ---------- */
    /* An HTML mark or del inside a formula breaks its layout: a change inside a <math> marks the whole formula. */
    function inMath(n) {
      var f = outerMath(n);
      if (f) f.classList.add('bn-chg-math');
      return !!f;
    }
    function wrapIns(m, s, e) {
      var segs = [], j = s;
      while (j < e) {
        var n = m.nodes[j];
        if (!n || inMath(n)) { j++; continue; }
        var a = m.offs[j], z = a;
        while (j + 1 < e && m.nodes[j + 1] === n) { j++; z = m.offs[j]; }
        segs.push([n, a, z + 1]); j++;
      }
      for (var g = segs.length - 1; g >= 0; g--) {
        var node = segs[g][0], mid = node;
        if (segs[g][1] > 0) mid = node.splitText(segs[g][1]);
        if (mid.nodeValue.length > segs[g][2] - segs[g][1]) mid.splitText(segs[g][2] - segs[g][1]);
        var mk = el('mark', 'bn-ins');
        mid.parentNode.insertBefore(mk, mid);
        mk.appendChild(mid);
      }
    }
    function insertDel(m, p, op) {
      var d = ui(el('del', 'bn-del')), t = null, o = 0, k;
      if (op.pre) d.appendChild(document.createTextNode(' '));
      d.appendChild(el('span', 'bn-del-t', op.txt));
      if (op.post) d.appendChild(document.createTextNode(' '));
      if (p >= m.nodes.length) {
        for (k = m.nodes.length - 1; k >= 0 && !t; k--) { if (m.nodes[k]) { t = m.nodes[k]; o = m.offs[k] + 1; } }
      } else {
        for (k = p; k < m.nodes.length && !t; k++) { if (m.nodes[k]) { t = m.nodes[k]; o = m.offs[k]; } }
      }
      if (!t) { m.el.appendChild(d); return; }
      if (inMath(t)) return;
      var par = t.parentNode;
      if (o <= 0) {
        /* the node itself moved into an insertion mark: the deletion goes before that mark */
        if (par.classList && par.classList.contains('bn-ins') && par.firstChild === t) par.parentNode.insertBefore(d, par);
        else par.insertBefore(d, t);
      } else if (o >= t.nodeValue.length) par.insertBefore(d, t.nextSibling);
      else par.insertBefore(d, t.splitText(o));
    }
    function decorate(m, ops) {
      ops.sort(function (x, y) { return y.at - x.at || (x.k === 'ins' ? -1 : 1); });
      ops.forEach(function (op) { if (op.k === 'ins') wrapIns(m, op.at, op.e); else insertDel(m, op.at, op); });
    }

    /* ---------- Gutter: bars beside changed and new blocks, chips where blocks were removed ---------- */
    var gutter = ui(el('div', 'bn-chgbars'));
    body.appendChild(gutter);
    function bar(e, kind) {
      var d = el('div', 'bn-chgbar ' + kind);
      gutter.appendChild(d);
      items.push({ el: e, d: d, kind: kind });
      marked.push(e);
    }
    function chip(anchor, below, texts) {
      var b = el('button', 'bn-chgrm', '\u2212');
      b.type = 'button';
      b.title = texts.length === 1 ? 'Removed text: click to read it' : texts.length + ' removed blocks: click to read them';
      b.setAttribute('aria-label', b.title);
      b.addEventListener('click', function (e) { e.stopPropagation(); if (pop && pop._for === b) closePop(); else openPop(b, texts); });
      gutter.appendChild(b);
      items.push({ el: anchor, d: b, kind: 'rm', below: below });
      marked.push(anchor);
      return b;
    }
    function place() {
      if (!items.length) return;
      var sx = window.pageXOffset, sy = window.pageYOffset, x = main.getBoundingClientRect().left + sx - 8;
      items.forEach(function (it) {
        var show = on && it.el.getClientRects().length > 0;
        it.d.hidden = !show;
        if (!show) return;
        var r = it.el.getBoundingClientRect();
        if (it.kind === 'rm') {
          it.d.style.left = (x - 6) + 'px';
          it.d.style.top = ((it.below ? r.bottom : r.top) + sy - 7) + 'px';
        } else {
          it.d.style.left = x + 'px';
          it.d.style.top = (r.top + sy) + 'px';
          it.d.style.height = Math.max(r.height, 6) + 'px';
        }
      });
      if (pop) placePop();
    }
    var placing = false;
    function schedule() {
      if (placing) return;
      placing = true;
      requestAnimationFrame(function () { placing = false; place(); });
    }
    function openPop(b, texts) {
      closePop();
      pop = ui(el('div', 'bn-chg-pop'));
      pop._for = b;
      pop.appendChild(el('p', 'h', texts.length === 1 ? 'Removed' : 'Removed, ' + texts.length + ' blocks'));
      texts.forEach(function (t) { pop.appendChild(el('p', 'x', clip(t, 800))); });
      body.appendChild(pop);
      placePop();
    }
    function placePop() {
      var r = pop._for.getBoundingClientRect(), sx = window.pageXOffset, sy = window.pageYOffset;
      var vw = document.documentElement.clientWidth, w = pop.offsetWidth;
      pop.style.left = Math.max(sx + 8, Math.min(r.right + sx + 6, sx + vw - w - 8)) + 'px';
      pop.style.top = (r.bottom + sy + 4) + 'px';
    }
    function closePop() { if (pop) { pop.parentNode.removeChild(pop); pop = null; } }

    /* ---------- Stops, outline counts, navigation, toggle ---------- */
    function linkFor(n) {
      var best = null;
      for (var i = 0; i < links.length; i++) {
        var h = links[i]._head, pos = h.compareDocumentPosition(n);
        if (h === n || (pos & 4) || (pos & 16)) best = links[i]; else break;
      }
      return best;
    }
    function counts() {
      links.forEach(function (a) { a._chg = 0; });
      stops.forEach(function (s) { var a = linkFor(s.el); if (a) a._chg++; });
      links.forEach(function (a) {
        var c = a.querySelector('.c');
        if (!a._chg) { if (c) c.parentNode.removeChild(c); return; }
        if (!c) { c = el('span', 'c'); a.insertBefore(c, a.lastChild); }
        c.textContent = String(a._chg);
        c.title = a._chg + (a._chg === 1 ? ' change' : ' changes') + ' ' + SINCE;
      });
    }
    function render() {
      body.classList.toggle('bn-diff-off', !on && stops.length > 0);
      group.hidden = !stops.length;
      ['bn-chg-prev', 'bn-chg-next', 'bn-chg-read'].forEach(function (id) { $(id).hidden = !stops.length; });
      tog.setAttribute('aria-pressed', on ? 'true' : 'false');
      cnt.textContent = (on && cur >= 0 ? (cur + 1) + '/' : '') + stops.length;
      tog.setAttribute('aria-label', (on ? 'Hide' : 'Show') + ' ' + stops.length + (stops.length === 1 ? ' change' : ' changes') + ' ' + SINCE);
    }
    function setOn(v) {
      on = !!v;
      if (!on) closePop();
      render(); place();
    }
    function go(i) {
      if (!stops.length) return;
      if (!on) setOn(true);
      cur = (i + stops.length) % stops.length;
      var s = stops[cur], t = s.el;
      var det = t.closest('details');
      while (det) { det.open = true; det = det.parentNode.closest ? det.parentNode.closest('details') : null; }
      nav.reveal(t);
      t.scrollIntoView({ block: 'center', behavior: 'smooth' });
      (s.els || [t]).concat(s.chip ? [s.chip] : []).forEach(function (e) {
        e.classList.remove('bn-chg-flash'); void e.offsetWidth; e.classList.add('bn-chg-flash');
      });
      render(); place();
    }
    function clear() {
      closePop();
      [].slice.call(main.querySelectorAll('del.bn-del')).forEach(function (d) { d.parentNode.removeChild(d); });
      [].slice.call(main.querySelectorAll('mark.bn-ins')).forEach(function (mk) {
        var p = mk.parentNode;
        while (mk.firstChild) p.insertBefore(mk.firstChild, mk);
        p.removeChild(mk);
      });
      [].slice.call(main.querySelectorAll('.bn-chg-mod, .bn-chg-new, .bn-chg-math')).forEach(function (e) { e.classList.remove('bn-chg-mod', 'bn-chg-new', 'bn-chg-math'); });
      gutter.textContent = '';
      items = []; marked = []; stops = []; cur = -1; collapse = false;
      on = pref();
      counts(); render();
    }

    function toggle() {
      setOn(!on);
      try { localStorage.setItem(OKEY, on ? '1' : '0'); } catch (e) {}
    }
    tog.addEventListener('click', toggle);
    $('bn-chg-next').addEventListener('click', function () { go(cur + 1); });
    $('bn-chg-prev').addEventListener('click', function () { go(cur < 0 ? -1 : cur - 1); });
    $('bn-chg-read').addEventListener('click', function () { api.markRead(); });
    function changed() { return stops.length > 0; }
    var stepRow = 'Next or previous change ' + SINCE;
    command({ id: 'changes.next', name: 'Next change', keys: [']'], vim: [']d'], repeat: true, when: changed, order: 90,
              row: stepRow, help: 'Next change ' + SINCE, run: function () { go(cur + 1); } });
    command({ id: 'changes.prev', name: 'Previous change', keys: ['['], vim: ['[d'], repeat: true, when: changed, order: 91,
              row: stepRow, help: 'Previous change ' + SINCE, run: function () { go(cur < 0 ? -1 : cur - 1); } });
    command({ id: 'changes.toggle', leader: 'd', name: 'Show or hide changes', keys: ['d'], when: changed, order: 100,
              help: 'Show or hide the changes ' + SINCE, run: toggle });
    /* Mark as read runs wherever its button sits (the bar or the More menu), unless a dialog or a figure covers the page;
       the compare view has nothing to mark read */
    function uncovered() { var lb = $('bn-lightbox'); return !modal && !(lb && !lb.hidden); }
    command({ id: 'changes.read', leader: hasItems() ? null : 'mr', name: readName(), when: function () { return !cmp && changed() && uncovered(); },
              help: 'Mark this version as read: the change marks go away', run: function () { api.markRead(); } });
    listen(document, 'keydown', function (e) {
      if (!stops.length || e.metaKey || e.ctrlKey || e.altKey || e.isComposing || editable(e.target)) return;
      if (e.key === 'Escape') closePop();
    });
    listen(document, 'mousedown', function (e) {
      if (pop && !pop.contains(e.target) && e.target !== pop._for) closePop();
    });
    listen(window, 'resize', schedule);
    listen(document, 'scroll', function (e) { if (e.target !== document) schedule(); }, true);
    if (window.ResizeObserver) track(new ResizeObserver(schedule)).observe(main);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(schedule);

    var now = extract();
    var nowBlocks = now.map(function (m) { return [m.tag, m.str]; });
    var api = {
      place: place,
      /* true when the baseline was a real read, the marks are on and a section without changes should open collapsed */
      collapseUnchanged: function () { return collapse && on; },
      touches: function (nodes) {
        return marked.some(function (e) { return nodes.some(function (n) { return n === e || n.contains(e); }); });
      },
      markRead: function () { if (!cmp) { saveBase({ rev: rev, at: Date.now(), src: 'read', blocks: nowBlocks }); clear(); } },
      next: function () { go(cur + 1); },
      prev: function () { go(cur < 0 ? -1 : cur - 1); },
      show: setOn,
      state: function () {
        return { stops: stops.map(function (s) { return s.kind; }), cur: cur, on: on, collapse: collapse,
                 base: cmp ? 'compare' : (readJson(BKEY) || {}).src || null };
      }
    };
    if (cmp) {
      /* the compare view is there to show the changes: its marks start on, whatever bn-chg-on says */
      on = true;
      var rd = $('bn-chg-read');
      rd.hidden = true; rd.style.display = 'none';
      tog.title = 'Show or hide the changes ' + SINCE + ' (d)';
    }
    var base = cmp ? { src: 'compare', blocks: cmp.blocks } : readJson(BKEY);
    if (!base || !(base.blocks instanceof Array)) {
      saveBase({ rev: rev, at: Date.now(), src: 'first', blocks: nowBlocks });
      render();
      return api;
    }
    if (!cmp) touch();
    if (base.rev === rev) { render(); return api; }

    var old = base.blocks, d = diffBlocks(old, now), rmAt = {};
    d.removed.forEach(function (g) { (rmAt[g.after] = rmAt[g.after] || []).push(g); });
    function pushRemoved(after) {
      (rmAt[after] || []).forEach(function (g) {
        var below = after >= 0, anchor = below ? now[after].el : (now[0] ? now[0].el : main);
        var texts = g.items.map(function (x) { return old[x][1]; });
        stops.push({ kind: 'removed', el: anchor, chip: chip(anchor, below, texts) });
      });
    }
    pushRemoved(-1);
    now.forEach(function (m, j) {
      var st = d.status[j];
      if (st === 'mod') {
        var ops = wordOps(old[d.oldOf[j]][1], m);
        if (ops.length) {
          decorate(m, ops);
          m.el.classList.add('bn-chg-mod');
          bar(m.el, 'mod');
          stops.push({ kind: 'changed', el: m.el });
        }
      } else if (st === 'new') {
        m.el.classList.add('bn-chg-new');
        bar(m.el, 'new');
        var last = stops[stops.length - 1];
        if (last && last.kind === 'new' && last.end === j - 1) { last.els.push(m.el); last.end = j; }
        else stops.push({ kind: 'new', el: m.el, els: [m.el], end: j });
      }
      pushRemoved(j);
    });
    collapse = base.src === 'read' && stops.length > 0;
    counts(); render(); place();
    return api;
  }

  /* ================= Page: theme toggle, outline, tables, code, figures, search ================= */
  function setupPage(main, rev) {
    function textOf(e) {
      var c = e.cloneNode(true);
      [].slice.call(c.querySelectorAll('.badge, [data-bn-ui]')).forEach(function (b) { b.parentNode.removeChild(b); });
      return norm(c.textContent);
    }

    /* More menu: opens under its button; arrows, Home and End move, Esc and Tab close, a click outside closes.
       Items are .bn-mi buttons or links, the app's included; the menu closes before an item's own handler runs,
       so a dialog the item opens gives the focus back to More. */
    var more = $('bn-more'), menu = $('bn-menu'), moreWrap = $('bn-more-wrap');
    function menuItems() {
      return [].slice.call(menu.querySelectorAll('.bn-mi')).filter(function (b) { return !b.hidden && !b.disabled && b.getClientRects().length; });
    }
    function menuOpen(open, focusAt) {
      if (open !== !menu.hidden) {
        menu.hidden = !open;
        more.setAttribute('aria-expanded', open ? 'true' : 'false');
        if (open) showTheme();
      }
      var its = open && focusAt != null ? menuItems() : [];
      if (its.length) its[focusAt < 0 ? its.length - 1 : 0].focus({ preventScroll: true });
    }
    more.addEventListener('click', function () { menuOpen(menu.hidden, null); });
    more.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); menuOpen(true, e.key === 'ArrowUp' ? -1 : 0); }
      else if (e.key === 'Escape' && !menu.hidden) { e.preventDefault(); e.stopPropagation(); menuOpen(false); }
    });
    menu.addEventListener('click', function (e) {
      if (barProxy || !e.target.closest('.bn-mi')) return;
      menuOpen(false);
      more.focus({ preventScroll: true });
    }, true);
    menu.addEventListener('keydown', function (e) {
      var its = menuItems(), i = its.indexOf(document.activeElement), k = e.key;
      if (k === 'Escape') { e.preventDefault(); e.stopPropagation(); menuOpen(false); more.focus({ preventScroll: true }); }
      else if (k === 'Tab') menuOpen(false);
      else if (k === 'ArrowDown' || k === 'ArrowUp' || k === 'Home' || k === 'End') {
        e.preventDefault(); e.stopPropagation();
        if (!its.length) return;
        var j = k === 'Home' ? 0 : k === 'End' ? its.length - 1 : (i + (k === 'ArrowDown' ? 1 : -1) + its.length) % its.length;
        if (i === -1 && k === 'ArrowUp') j = its.length - 1;
        its[j].focus({ preventScroll: true });
      }
    });
    listen(document, 'click', function (e) { if (!menu.hidden && !moreWrap.contains(e.target)) menuOpen(false); });

    /* Theme: the menu item names the mode it switches to */
    var themeBtn = $('bn-theme');
    function showTheme() {
      themeBtn.querySelector('.t').textContent = root.getAttribute('data-theme') === 'dark' ? 'Light mode' : 'Dark mode';
    }
    function toggleTheme() {
      var t = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
      root.setAttribute('data-theme', t);
      root.setAttribute('data-theme-src', 'stored');
      try { localStorage.setItem('bn-theme', t); } catch (e) {}
    }
    themeBtn.addEventListener('click', toggleTheme);
    if (window.matchMedia) {
      var mq = matchMedia('(prefers-color-scheme: dark)');
      var onOs = function () {
        if (root.getAttribute('data-theme-src') === 'os') root.setAttribute('data-theme', mq.matches ? 'dark' : 'light');
      };
      if (mq.addEventListener) listen(mq, 'change', onOs); else if (mq.addListener) mq.addListener(onOs);
    }

    /* Title in the bar, doubling as the back-to-top link */
    var h1 = main.querySelector('h1');
    $('bn-doc-title').textContent = norm(document.title) || (h1 ? textOf(h1) : 'Top');

    /* Heading ids */
    var used = {};
    [].slice.call(document.querySelectorAll('[id]')).forEach(function (e) { used[e.id] = true; });
    function slug(s) {
      var b = s.toLowerCase();
      if (b.normalize) b = b.normalize('NFD').replace(/[\u0300-\u036f]/g, '');
      b = b.replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60) || 'section';
      var id = b, k = 2;
      while (used[id]) id = b + '-' + (k++);
      used[id] = true;
      return id;
    }
    var heads = [].slice.call(main.querySelectorAll('h2, h3')).filter(function (h) {
      /* an item's title (data-item-id) folds with Read, not as a section, and stays out of the outline */
      return !h.closest('.callout, .kpi, figure, .card, details, .question, .bn-notoc, [data-item-id]') && !h.classList.contains('bn-notoc');
    });
    heads.forEach(function (h) { if (!h.id) h.id = slug(textOf(h)); });

    /* Outline */
    var tocList = $('bn-toc-list'), toc = $('bn-toc'), links = [], linkOf = {};
    var curLi = null, curSub = null;
    heads.forEach(function (h) {
      var li = el('li'), a = el('a');
      a.href = '#' + h.id;
      a.appendChild(el('span', 't', textOf(h)));
      a.appendChild(el('span', 'h'));
      li.appendChild(a);
      if (h.tagName === 'H2' || !curLi) { tocList.appendChild(li); curLi = li; curSub = null; }
      else {
        if (!curSub) { curSub = el('ol'); curLi.appendChild(curSub); }
        curSub.appendChild(li);
      }
      a._head = h; a._li = li; a._top = curLi;
      links.push(a); linkOf[h.id] = a;
    });
    if (!links.length) toc.hidden = true;

    /* Changes since the last read: on the clean page, before wrappers and controls go in */
    var changes = setupChanges(main, rev, links, { reveal: function (n) { return reveal(n); } });

    var tocBtn = $('bn-toc-btn');
    function tocOpen(open) {
      document.body.classList.toggle('bn-toc-open', open);
      tocBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
    }
    function tocToggle() { tocOpen(!document.body.classList.contains('bn-toc-open')); }
    tocBtn.addEventListener('click', function (e) {
      e.stopPropagation();
      tocToggle();
    });
    toc.addEventListener('click', function (e) {
      var a = e.target.closest('a');
      if (!a) return;
      if (a._head) reveal(a._head);
      tocOpen(false);
    });
    listen(document, 'click', function (e) {
      if (document.body.classList.contains('bn-toc-open') && !toc.contains(e.target)) tocOpen(false);
    });

    /* Scroll spy */
    var active = null, ticking = false;
    function barH() { var b = document.querySelector('.bn-bar'); return b ? b.offsetHeight : 56; }
    function spy() {
      ticking = false;
      if (!links.length) return;
      var y = barH() + 32, pick = null;
      for (var i = 0; i < links.length; i++) {
        if (!links[i]._head.getClientRects().length) continue; /* inside a collapsed section */
        if (links[i]._head.getBoundingClientRect().top <= y) pick = links[i]; else break;
      }
      if ((window.innerHeight + window.pageYOffset) >= document.documentElement.scrollHeight - 4) pick = links[links.length - 1];
      if (pick === active) return;
      if (active) { active.classList.remove('active'); active._top.classList.remove('in'); }
      active = pick;
      if (!active) return;
      active.classList.add('active');
      active._top.classList.add('in');
      var tr = toc.getBoundingClientRect(), ar = active.getBoundingClientRect();
      if (ar.top < tr.top + 30 || ar.bottom > tr.bottom - 30) toc.scrollTop += (ar.top - tr.top) - tr.height / 3;
    }
    listen(window, 'scroll', function () {
      if (!ticking) { ticking = true; requestAnimationFrame(spy); }
    }, { passive: true });
    listen(window, 'resize', spy);

    /* Figure numbers, in document order (report.css shows them before the caption). Set here, since CSS counters
       would restart inside the text column, which is a size container for the narrow layouts. */
    [].slice.call(main.querySelectorAll('figure.fig > figcaption')).filter(function (c) { var u = c.closest('[data-bn-ui]'); return !u || !main.contains(u); })
      .forEach(function (c, i) { c.setAttribute('data-bn-n', i + 1); });

    /* Tables: thead from a first row of th, wrapper, wide detection */
    var wraps = [];
    [].slice.call(main.querySelectorAll('table')).forEach(function (t) {
      if (!t.tHead) {
        var first = t.rows[0];
        if (first && first.cells.length && [].every.call(first.cells, function (c) { return c.tagName === 'TH'; })) {
          var th = t.createTHead();
          th.setAttribute('data-bn-thead', '');
          th.appendChild(first);
        }
      }
      var w = t.parentNode;
      if (!w.classList || !w.classList.contains('bn-table')) {
        w = el('div', 'bn-table');
        w.setAttribute('data-bn-wrap', '');
        t.parentNode.insertBefore(w, t);
        w.appendChild(t);
      }
      wraps.push(w);
      /* A table with prose in its cells turns into one card per row in a narrow column (report.css): each cell
         carries its column name, shown above it on the card. A tree table and a table of short values stay tables. */
      var hr = t.tHead && t.tHead.rows[t.tHead.rows.length - 1];
      var heads = hr ? [].map.call(hr.cells, function (c) { return norm(c.textContent); }) : [];
      if (heads.length < 2 || t.classList.contains('tree')) return;
      var prose = false;
      [].forEach.call(t.tBodies, function (b) {
        [].forEach.call(b.rows, function (r) {
          [].forEach.call(r.cells, function (c, i) {
            var n = norm(c.textContent).length;
            if (heads[i]) c.setAttribute('data-bn-label', heads[i]);
            if (i && n <= 24) c.setAttribute('data-bn-short', '');
            if (!c.classList.contains('num') && n > 60) prose = true;
          });
        });
      });
      if (prose) { w.classList.add('is-prose'); if (heads.length >= 4) w.classList.add('cols-4p'); }
    });
    function measure() {
      wraps.forEach(function (w) {
        w.classList.remove('is-wide');
        var t = w.querySelector('table');
        if (t && t.scrollWidth > w.clientWidth + 1) w.classList.add('is-wide');
      });
    }
    measure();
    listen(window, 'resize', measure);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(measure);
    /* Measured again when a table or its frame changes size without the window doing so: the app's text size
       (A+, a pinch) grows a table past its frame, which then scrolls sideways instead of clipping its last columns. */
    if (window.ResizeObserver && wraps.length) {
      var measureQueued = false, tableRo = track(new ResizeObserver(function () {
        if (measureQueued) return;
        measureQueued = true;
        requestAnimationFrame(function () { measureQueued = false; measure(); });
      }));
      wraps.forEach(function (w) { tableRo.observe(w); var t = w.querySelector('table'); if (t) tableRo.observe(t); });
    }

    /* Code blocks: copy button */
    [].slice.call(main.querySelectorAll('pre')).forEach(function (pre) {
      if (pre.parentNode.classList && pre.parentNode.classList.contains('bn-code')) return;
      var w = el('div', 'bn-code');
      w.setAttribute('data-bn-wrap', '');
      pre.parentNode.insertBefore(w, pre);
      w.appendChild(pre);
      var b = ui(el('button', 'bn-btn bn-copy', 'Copy'));
      b.type = 'button';
      b.addEventListener('click', function () {
        copyText(pre.innerText.replace(/\n$/, ''), function (ok) {
          b.textContent = ok ? 'Copied' : 'Copy failed';
          setTimeout(function () { b.textContent = 'Copy'; }, 1400);
        });
      });
      w.appendChild(b);
    });
    colourCode(main);

    /* Collapsible sections: a chevron in the gutter of each outline heading hides what follows it, up to
       the next heading of the same or a higher level. Nothing is wrapped, so comment selectors and the
       revision hash still describe the page as written. Built after the table and code wrappers, so a
       section holds the wrappers rather than the elements moved into them. The state is kept per page
       until its revision changes: a revised page opens fully expanded. */
    var FKEY = 'bn-fold:' + docIdOf(), folds = [], foldOf = {};
    function levelOf(n) { var m = /^H([1-6])$/.exec(n.tagName); return m ? +m[1] : 0; }
    heads.forEach(function (h) {
      var lv = levelOf(h), items = [], n = h.nextElementSibling, l;
      while (n) {
        l = levelOf(n);
        if (l && l <= lv) break;
        if (!n.hasAttribute('data-bn-ui')) items.push(n);
        n = n.nextElementSibling;
      }
      if (!items.length) return;
      var b = ui(el('button', 'bn-fold'));
      b.type = 'button';
      b.innerHTML = ICON.fold;
      b.title = 'Collapse or expand this section (Alt+click: every section at this level)';
      h.insertBefore(b, h.firstChild);
      var f = { h: h, b: b, items: items, lv: lv, shut: false };
      folds.push(f); foldOf[h.id] = f;
      b.addEventListener('click', function (e) {
        e.preventDefault();
        var shut = !f.shut;
        if (e.altKey) folds.forEach(function (g) { if (g.lv === lv) g.shut = shut; });
        else f.shut = shut;
        applyFolds(); saveFolds();
      });
    });
    function applyFolds() {
      [].forEach.call(main.querySelectorAll('.bn-fold-hide'), function (n) { n.classList.remove('bn-fold-hide'); });
      folds.forEach(function (f) {
        f.h.classList.toggle('bn-folded', f.shut);
        f.b.setAttribute('aria-expanded', f.shut ? 'false' : 'true');
        f.b.setAttribute('aria-label', (f.shut ? 'Expand' : 'Collapse') + ' section');
        if (linkOf[f.h.id]) linkOf[f.h.id].classList.toggle('folded', f.shut);
        if (f.shut) f.items.forEach(function (n) { n.classList.add('bn-fold-hide'); });
      });
      measure();
      spy();
      changes.place();
    }
    function saveFolds() {
      var ids = folds.filter(function (f) { return f.shut; }).map(function (f) { return f.h.id; });
      try {
        if (ids.length) localStorage.setItem(FKEY, JSON.stringify({ rev: rev, ids: ids }));
        else localStorage.removeItem(FKEY);
      } catch (e) {}
    }
    /* Opens every collapsed section that holds the node; true when something opened. */
    function reveal(n) {
      var opened = false;
      folds.forEach(function (f) {
        if (f.shut && f.items.some(function (it) { return it === n || it.contains(n); })) { f.shut = false; opened = true; }
      });
      if (opened) { applyFolds(); saveFolds(); }
      return opened;
    }
    function setAll(shut) { folds.forEach(function (f) { f.shut = shut; }); applyFolds(); saveFolds(); }
    try {
      var savedFolds = JSON.parse(localStorage.getItem(FKEY) || 'null');
      if (savedFolds && savedFolds.rev === rev) savedFolds.ids.forEach(function (id) { if (foldOf[id]) foldOf[id].shut = true; });
      else if (savedFolds) localStorage.removeItem(FKEY);
    } catch (e) {}
    /* A revised page you had read: sections without a change open collapsed (not saved, so a reload recomputes). */
    if (!(savedFolds && savedFolds.rev === rev) && changes.collapseUnchanged()) {
      folds.forEach(function (f) { f.shut = !changes.touches([f.h].concat(f.items)); });
    }
    function revealHash() {
      var id = location.hash.slice(1), t;
      try { t = id && document.getElementById(decodeURIComponent(id)); } catch (e) { t = null; }
      if (t && main.contains(t) && reveal(t)) t.scrollIntoView();
    }
    if (folds.length) {
      applyFolds();
      revealHash();
      listen(window, 'hashchange', revealHash);
    }

    /* Figures: click to enlarge. In the lightbox the figure zooms (pinch, Ctrl/Cmd + wheel, + and -, a click on it)
       and pans (drag, wheel); every gesture stays in the lightbox, so the page behind neither zooms nor scrolls.
       The figure is scaled with a CSS transform from its top left corner: z.x, z.y are the offset in px, z.s the scale. */
    var lb = $('bn-lightbox'), lbMedia = null, lbPct = null, z = { s: 1, x: 0, y: 0 }, ZMAX = 8;
    var pts = {}, drag = null, moved = false, gest = 0;
    function closeLb() { lb.hidden = true; lb.textContent = ''; lbMedia = null; pts = {}; drag = null; }
    function zoomTo(s, px, py, anim, dx, dy) {
      if (!lbMedia) return;
      var r = lbMedia.getBoundingClientRect();
      var left = r.left - z.x, top = r.top - z.y, w = r.width / z.s, h = r.height / z.s; /* the untransformed box */
      s = Math.min(ZMAX, Math.max(1, s));
      if (px == null) { px = innerWidth / 2; py = innerHeight / 2; }
      /* the point under (px, py), taken on the figure, stays there */
      px = Math.min(r.right, Math.max(r.left, px)); py = Math.min(r.bottom, Math.max(r.top, py));
      var x = px - left - (px - left - z.x) * s / z.s + (dx || 0), y = py - top - (py - top - z.y) * s / z.s + (dy || 0);
      z = s === 1 ? { s: 1, x: 0, y: 0 } : { s: s, x: keep(x, z.x, z.s, s, left, w, innerWidth), y: keep(y, z.y, z.s, s, top, h, innerHeight) };
      x = z.x; y = z.y;
      lbMedia.classList.toggle('lb-anim', !!anim);
      lbMedia.style.transform = s === 1 ? '' : 'translate(' + x + 'px, ' + y + 'px) scale(' + s + ')';
      lb.classList.toggle('is-zoomed', s > 1);
      lbPct.textContent = Math.round(s * 100) + '%';
    }
    /* One axis of the figure's offset: v is the wanted one, prev the current one at scale s0; the figure starts at
       start with length len in a window of length view. No move opens a gap at a window edge the figure covers. */
    function keep(v, prev, s0, s, start, len, view) {
      var W = len * s;
      if (W >= view) return Math.min(Math.max(-start, prev), Math.max(Math.min(view - start - W, prev + len * s0 - W), v));
      if (s > s0) return v; /* zooming in: the figure only grows around the point */
      if (s < s0) return prev * (s - 1) / (s0 - 1); /* zooming out: back towards its fitted place */
      return Math.min(Math.max(view - start - W, prev), Math.max(Math.min(-start, prev), v)); /* a pan stays in the window */
    }
    function panBy(dx, dy) { zoomTo(z.s, 0, 0, false, dx, dy); }
    main.addEventListener('click', function (e) {
      var fig = e.target.closest('figure.fig');
      if (!fig || e.target.closest('figcaption, a, mark.anno')) return;
      var sel = window.getSelection();
      if (sel && !sel.isCollapsed) return;
      var media = fig.querySelector(':scope > img, :scope > svg, :scope > .fig-body');
      if (!media) return;
      lb.textContent = '';
      var tools = el('div', 'lb-tools');
      tools.innerHTML =
        '<button class="bn-btn" type="button" data-z="out" aria-label="Zoom out" title="Zoom out (-)">\u2212</button>' +
        '<button class="bn-btn lb-pct" type="button" data-z="fit" aria-label="Fit to the window" title="Fit to the window (0)">100%</button>' +
        '<button class="bn-btn" type="button" data-z="in" aria-label="Zoom in" title="Zoom in (+)">+</button>' +
        '<button class="bn-btn" type="button" data-z="close" aria-label="Close" title="Close (Esc)">' + ICON.close + '</button>';
      lbPct = tools.querySelector('.lb-pct');
      var body = el('div', 'lb-body');
      var clone = media.cloneNode(true);
      clone.removeAttribute('width'); clone.removeAttribute('height');
      if (clone.tagName === 'IMG') clone.draggable = false;
      clone.classList.add('lb-media');
      body.appendChild(clone);
      lb.appendChild(tools); lb.appendChild(body);
      var cap = fig.querySelector('figcaption');
      if (cap) lb.appendChild(el('p', 'lb-cap', norm(cap.textContent)));
      lbMedia = clone;
      z = { s: 1, x: 0, y: 0 };
      lb.classList.remove('is-zoomed');
      lb.hidden = false;
    });
    lb.addEventListener('click', function (e) {
      var b = e.target.closest('[data-z]');
      if (b) {
        var k = b.getAttribute('data-z');
        if (k === 'close') closeLb();
        else zoomTo(k === 'fit' ? 1 : z.s * (k === 'in' ? 1.5 : 1 / 1.5), null, null, true);
        return;
      }
      if (moved) return; /* the end of a drag or a pinch */
      if (lbMedia && lbMedia.contains(e.target)) zoomTo(z.s > 1 ? 1 : 2.5, e.clientX, e.clientY, true);
      else closeLb();
    });
    lb.addEventListener('wheel', function (e) {
      e.preventDefault();
      if (!lbMedia || gest) return;
      var d = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? innerHeight : 1;
      /* a trackpad pinch arrives as a wheel with ctrlKey (Chrome, Edge, Firefox) */
      if (e.ctrlKey || e.metaKey) zoomTo(z.s * Math.exp(-Math.max(-50, Math.min(50, e.deltaY * d)) * 0.01), e.clientX, e.clientY);
      else if (z.s > 1) panBy(-e.deltaX * d, -e.deltaY * d);
    }, { passive: false });
    /* Safari's trackpad pinch (and iOS, where the touch pointers below already pinch) */
    var g0 = 1;
    lb.addEventListener('gesturestart', function (e) { e.preventDefault(); gest = 1; g0 = z.s; }, { passive: false });
    lb.addEventListener('gesturechange', function (e) {
      e.preventDefault();
      if (!Object.keys(pts).length) zoomTo(g0 * e.scale, e.clientX, e.clientY);
    }, { passive: false });
    lb.addEventListener('gestureend', function (e) { e.preventDefault(); gest = 0; }, { passive: false });
    /* Drag with one pointer pans a zoomed figure; two fingers pinch and pan together */
    function pinchState() {
      var p = Object.keys(pts).map(function (k) { return pts[k]; });
      if (p.length < 2) return null;
      return { d: Math.hypot(p[0].x - p[1].x, p[0].y - p[1].y) || 1, x: (p[0].x + p[1].x) / 2, y: (p[0].y + p[1].y) / 2, s: z.s };
    }
    lb.addEventListener('pointerdown', function (e) {
      if (!lbMedia || e.button !== 0 || e.target.closest('[data-z]')) return;
      pts[e.pointerId] = { x: e.clientX, y: e.clientY };
      if (Object.keys(pts).length === 1) moved = false;
      drag = pinchState() || { x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY };
    });
    lb.addEventListener('pointermove', function (e) {
      var p = pts[e.pointerId];
      if (!p || !drag) return;
      p.x = e.clientX; p.y = e.clientY;
      if (drag.d) {
        var now = pinchState();
        if (!now) return;
        moved = true;
        zoomTo(drag.s * now.d / drag.d, now.x, now.y, false, now.x - drag.x, now.y - drag.y);
        drag.x = now.x; drag.y = now.y;
        return;
      }
      if (!moved && Math.hypot(e.clientX - drag.x0, e.clientY - drag.y0) < 5) return;
      if (!moved) { moved = true; try { lb.setPointerCapture(e.pointerId); } catch (err) {} }
      lb.classList.add('is-dragging');
      if (z.s > 1) panBy(e.clientX - drag.x, e.clientY - drag.y);
      drag.x = e.clientX; drag.y = e.clientY;
    });
    function pointerEnd(e) {
      if (!pts[e.pointerId]) return;
      delete pts[e.pointerId];
      var left = Object.keys(pts);
      /* a pinch that loses one finger goes on as a drag of the other */
      drag = left.length ? { x: pts[left[0]].x, y: pts[left[0]].y, x0: 0, y0: 0 } : null;
      if (!drag) lb.classList.remove('is-dragging');
    }
    lb.addEventListener('pointerup', pointerEnd);
    lb.addEventListener('pointercancel', pointerEnd);
    listen(document, 'keydown', function (e) {
      if (lb.hidden || e.metaKey || e.ctrlKey || e.altKey || editable(e.target)) return;
      if (e.key === '+' || e.key === '=') zoomTo(z.s * 1.5, null, null, true);
      else if (e.key === '-') zoomTo(z.s / 1.5, null, null, true);
      else if (e.key === '0') zoomTo(1, null, null, true);
      else return;
      e.preventDefault();
    });

    /* Search */
    var box = $('bn-search'), input = $('bn-q'), countEl = $('bn-count'), filterBtn = $('bn-filter');
    var groups = [], cur = -1, timer = null, lastQ = '', filtering = false, MAXHITS = 1500;
    var SKIP = 'script, style, textarea, svg, noscript, .bn-copy, .bn-nosearch, .q-meta, .q-foot, .bn-del';
    function fold(ch) {
      var c = ch.normalize ? ch.normalize('NFD').charAt(0) : ch;
      return c.toLowerCase().charAt(0);
    }
    function clearHits() {
      var ms = main.querySelectorAll('mark.bn-hit'), i, m, p;
      for (i = ms.length - 1; i >= 0; i--) {
        m = ms[i]; p = m.parentNode;
        while (m.firstChild) p.insertBefore(m.firstChild, m);
        p.removeChild(m); p.normalize();
      }
      [].slice.call(main.querySelectorAll('.bn-out')).forEach(function (e) { e.classList.remove('bn-out'); });
      groups = []; cur = -1;
    }
    function scanText() {
      var w = document.createTreeWalker(main, NodeFilter.SHOW_TEXT, {
        acceptNode: function (n) {
          var p = n.parentNode;
          return (p && p.closest && p.closest(SKIP)) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
        }
      }, false);
      var text = '', nodes = [], offs = [], prev = true, node, s, i, ch;
      while ((node = w.nextNode())) {
        s = node.nodeValue;
        for (i = 0; i < s.length; i++) {
          ch = s.charAt(i);
          if (/\s/.test(ch)) { if (prev) continue; text += ' '; prev = true; }
          else { text += fold(ch); prev = false; }
          nodes.push(node); offs.push(i);
        }
      }
      return { text: text, nodes: nodes, offs: offs };
    }
    function wrapSeg(node, s, e, id) {
      var mid = node;
      if (s > 0) mid = node.splitText(s);
      if (mid.nodeValue.length > e - s) mid.splitText(e - s);
      var m = el('mark', 'bn-hit');
      m.setAttribute('data-hit', id);
      mid.parentNode.insertBefore(m, mid); m.appendChild(mid);
      return m;
    }
    /* stay: the page changed under an open search (an option's text edited); keep the current hit's place, no scroll */
    function run(qRaw, stay) {
      var was = cur, keep = cursor && cursor.save();
      try { markHits(qRaw, stay, was); } finally { if (cursor) cursor.restore(keep); }
    }
    /* run's work; the marks it adds and removes split and merge text nodes, so run keeps the page cursor's place by
       its character count instead of its Range */
    function markHits(qRaw, stay, was) {
      clearHits();
      var q = '', prev = true, i, ch;
      qRaw = String(qRaw).trim();
      for (i = 0; i < qRaw.length; i++) {
        ch = qRaw.charAt(i);
        if (/\s/.test(ch)) { if (!prev) { q += ' '; prev = true; } } else { q += fold(ch); prev = false; }
      }
      q = q.trim();
      lastQ = q;
      box.classList.toggle('has-q', !!q);
      if (!q) { updateToc(); render(); return; }
      var d = scanText(), starts = [], at = 0;
      while ((at = d.text.indexOf(q, at)) !== -1 && starts.length < MAXHITS) { starts.push(at); at += q.length; }
      for (var k = starts.length - 1; k >= 0; k--) {
        var a = starts[k], b = a + q.length - 1, segs = [], j = a;
        while (j <= b) {
          var n = d.nodes[j], s0 = d.offs[j], e0 = s0;
          while (j + 1 <= b && d.nodes[j + 1] === n) { j++; e0 = d.offs[j]; }
          segs.push([n, s0, e0 + 1]); j++;
        }
        var marks = [];
        for (var g = segs.length - 1; g >= 0; g--) marks.unshift(wrapSeg(segs[g][0], segs[g][1], segs[g][2], k));
        groups[k] = marks;
      }
      if (filtering) applyFilter();
      updateToc();
      if (stay) {
        cur = Math.max(0, Math.min(was, groups.length - 1));
        if (groups.length) groups[cur].forEach(function (m) { m.classList.add('current'); });
        render(); return;
      }
      var y = barH();
      cur = 0;
      for (i = 0; i < groups.length; i++) {
        if (groups[i][0].getBoundingClientRect().top >= y) { cur = i; break; }
      }
      if (groups.length) go(cur, true); else render();
    }
    function applyFilter() {
      var items = main.querySelectorAll('tbody > tr, section.entry, .question');
      [].forEach.call(items, function (it) {
        it.classList.toggle('bn-out', !!lastQ && !it.querySelector('mark.bn-hit'));
      });
    }
    function render() {
      if (!lastQ) { countEl.textContent = ''; countEl.classList.remove('none'); return; }
      countEl.textContent = groups.length ? (cur + 1) + '/' + groups.length + (groups.length >= MAXHITS ? '+' : '') : '0';
      countEl.classList.toggle('none', !groups.length);
    }
    function go(i, quiet) {
      if (!groups.length) { render(); return; }
      if (cur >= 0 && groups[cur]) groups[cur].forEach(function (m) { m.classList.remove('current'); });
      cur = (i + groups.length) % groups.length;
      groups[cur].forEach(function (m) { m.classList.add('current'); });
      var m0 = groups[cur][0];
      var det = m0.closest('details');
      while (det) { det.open = true; det = det.parentNode.closest ? det.parentNode.closest('details') : null; }
      reveal(m0);
      m0.scrollIntoView({ block: 'center', behavior: quiet ? 'auto' : 'smooth' });
      render();
    }
    function updateToc() {
      toc.classList.toggle('searching', !!lastQ);
      links.forEach(function (a) { a.classList.remove('hits', 'sub-hits'); a.lastChild.textContent = ''; a._n = 0; });
      if (!lastQ) return;
      var seq = main.querySelectorAll('h2, h3, mark.bn-hit'), curA = null, seen = {};
      [].forEach.call(seq, function (e) {
        if (e.tagName !== 'MARK') { if (linkOf[e.id] && linkOf[e.id]._head === e) curA = linkOf[e.id]; return; }
        var id = e.getAttribute('data-hit');
        if (seen[id] || !curA) return;
        seen[id] = true; curA._n++;
      });
      links.forEach(function (a) {
        if (a._n) { a.classList.add('hits'); a.lastChild.textContent = String(a._n); a._top.firstChild.classList.add('sub-hits'); }
      });
    }
    input.addEventListener('input', function () {
      clearTimeout(timer);
      timer = setTimeout(function () { timer = null; run(input.value); }, 140);
    });
    function flush() { if (timer) { clearTimeout(timer); timer = null; run(input.value); return true; } return false; }
    input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') {
        e.preventDefault();
        /* With Vim keys Enter goes back to the page, the cursor on the first match from it (Shift: the last before) */
        if (vimKeys()) { flush(); if (cursor.toMatch(e.shiftKey ? -1 : 1, true)) input.blur(); return; }
        if (flush()) return;
        go(cur + (e.shiftKey ? -1 : 1));
      } else if (e.key === 'Escape') {
        input.value = ''; flush(); run(''); input.blur();
      }
    });
    $('bn-next').addEventListener('click', function () { flush(); go(cur + 1); });
    $('bn-prev').addEventListener('click', function () { flush(); go(cur - 1); });
    function toggleFilter() {
      filtering = !filtering;
      filterBtn.setAttribute('aria-pressed', filtering ? 'true' : 'false');
      if (filtering) applyFilter();
      else [].slice.call(main.querySelectorAll('.bn-out')).forEach(function (e) { e.classList.remove('bn-out'); });
    }
    filterBtn.addEventListener('click', toggleFilter);
    command({ id: 'toc', name: 'Contents', when: function () { return links.length > 0 && shown(tocBtn); },
              help: 'Open or close the outline', run: tocToggle });
    /* Outline: focus its active entry (opening it on a narrow page); j k or the arrows move, Enter jumps, Esc leaves. */
    function tocLinks() { return links.filter(function (a) { return a.getClientRects().length > 0; }); }
    var tocNav = false; /* the keys below act only after Outline, not on a link Tab reached */
    function tocFocus() {
      if (shown(tocBtn)) tocOpen(true);
      tocNav = true;
      var vis = tocLinks();
      (active && vis.indexOf(active) !== -1 ? active : vis[0]).focus({ preventScroll: true });
    }
    command({ id: 'outline', leader: 'o', name: 'Outline', when: function () { return links.length > 0; },
              help: 'Go to the outline: <kbd>j</kbd> <kbd>k</kbd> move, <kbd>Enter</kbd> jumps, <kbd>Esc</kbd> leaves',
              run: tocFocus });
    listen(window, 'keydown', function (e) {
      var a = document.activeElement, vis = tocLinks(), i = vis.indexOf(a);
      if (!tocNav || i === -1 || e.metaKey || e.ctrlKey || e.altKey || e.isComposing) return;
      var k = e.key, to = k === 'j' || k === 'ArrowDown' ? i + 1 : k === 'k' || k === 'ArrowUp' ? i - 1 : null;
      if (to === null && k !== 'Enter' && k !== 'Escape') return;
      e.preventDefault();
      e.stopImmediatePropagation();
      if (to !== null) vis[Math.max(0, Math.min(vis.length - 1, to))].focus({ preventScroll: true });
      else {
        if (k === 'Enter') a.click();
        else tocOpen(false);
        a.blur();
      }
    }, true);
    toc.addEventListener('focusout', function (e) { if (!toc.contains(e.relatedTarget)) tocNav = false; });
    command({ id: 'top', name: 'Back to top', run: function () { $('bn-doc-title').click(); } });
    command({ id: 'search', name: 'Search the page', keys: ['/'], repeat: true, ime: true, order: 30,
              help: 'Search the page; <kbd>Enter</kbd> and <kbd>Shift</kbd> <kbd>Enter</kbd> step through the matches',
              run: function () {
                /* off the bar (bn-off), the field pops up over the bar until it loses the focus */
                if (box.classList.contains('bn-off')) box.classList.add('bn-pop');
                input.focus(); input.select();
              } });
    box.addEventListener('focusout', function (e) {
      if (!box.contains(e.relatedTarget)) box.classList.remove('bn-pop');
    });
    command({ id: 'search.next', name: 'Next match', when: function () { return shown($('bn-next')); },
              run: function () { flush(); go(cur + 1); } });
    command({ id: 'search.prev', name: 'Previous match', when: function () { return shown($('bn-prev')); },
              run: function () { flush(); go(cur - 1); } });
    command({ id: 'search.filter', leader: 'f', name: 'Filter to matches', help: 'Show only the rows and entries that match the search',
              when: function () { return shown(filterBtn); }, run: toggleFilter });
    command({ id: 'theme', leader: 't', name: 'Light or dark mode', run: toggleTheme });
    /* All pages: the app's name for its list of every page. In the app's reader the page moves the app to it (#/). */
    command({ id: 'home', leader: 'h', name: 'All pages', help: 'Go home: back to the homepage, the list of all pages',
              when: inApp, offered: inApp,
              run: function () { appWindow().location.hash = '#/'; } });
    listen(document, 'keydown', function (e) {
      if (e.key === 'Escape') {
        tocOpen(false);
        if (!lb.hidden) closeLb();
      }
    });
    var api = {
      run: run,
      refresh: function () { if (lastQ) run(input.value, true); },
      next: function () { go(cur + 1); },
      prev: function () { go(cur - 1); },
      filter: function (on) { if (!!on !== filtering) filterBtn.click(); },
      state: function () { return { q: lastQ, n: groups.length, cur: cur, filtering: filtering }; },
      /* bn.liveUpdate: the query typed before the page was rebuilt, run again in place (no scroll) */
      restore: function (q, filter, at) {
        input.value = q;
        if (!!filter !== filtering) toggleFilter();
        cur = at || 0;
        if (q.trim()) run(q, true);
      }
    };
    window.bnSearch = api;
    var foldApi = {
      collapseAll: function () { setAll(true); },
      expandAll: function () { setAll(false); },
      reveal: reveal,
      state: function () { return folds.filter(function (f) { return f.shut; }).map(function (f) { return f.h.id; }); },
      /* exactly these sections collapsed, by heading id (bn.liveUpdate keeps the reader's folds across a revision) */
      set: function (ids) { folds.forEach(function (f) { f.shut = ids.indexOf(f.h.id) !== -1; }); applyFolds(); saveFolds(); }
    };
    window.bnFold = foldApi;
    window.bnChanges = changes;
    var cursor = pageCursor = setupCursor(main, { skip: SKIP, barH: barH, go: go, hits: function () { return groups; } });
    spy();
    changes.place();
    return { barH: barH, search: api, reveal: reveal, changes: changes, cursor: cursor, heads: heads, folds: folds, fold: foldApi,
             tocOpen: tocOpen,
             outline: function () { return links.map(function (a) { return a.firstChild.textContent; }); } };
  }

  /* ================= Page cursor (Vim keys) =================
     With Vim keys on, a cursor sits on a character of main's reading text: its place is a collapsed live Range on a
     text node. h l j k w b e 0 ^ $ { } gg G (a count first repeats them; 3G goes to the third block), n N and
     Ctrl+D, U or F move it over the visible text; the page's own UI, skipped text (o.skip), folded, filtered-out,
     closed-details, invisible and editable text are not in its way. The page and any pane it sits in scroll to keep
     it in sight, a key after the reader scrolled it away starts from the screen, a click puts it where it lands, and
     it is drawn as div.bn-cursor over its character. o: { skip, barH(), go(i, quiet), hits() } from the page's search. */
  function setupCursor(main, o) {
    var rng = null, goal = null, count = '', gPend = false, list = null, frame = 0, vMode = '', vAt = null, pend = null;
    var box = ui(el('div', 'bn-cursor'));
    box.hidden = true;
    box.setAttribute('aria-hidden', 'true');
    document.body.appendChild(box);
    var BLOCK = 'p, li, h1, h2, h3, h4, h5, h6, tr, pre, summary, dt, dd, blockquote, figcaption';
    var WORD = /[\p{L}\p{N}_]/u;

    /* The text the cursor walks: main's visible text nodes in order, each with its block (the nearest box that is
       not inline), since a block's edge parts words like a space does. Made again after the page changes. */
    function shut(n) {
      for (var d = n.parentElement.closest('details:not([open])'); d; d = d.parentElement && d.parentElement.closest('details:not([open])')) {
        var s = d.querySelector(':scope > summary');
        if (!s || !s.contains(n)) return true;
      }
      return false;
    }
    function texts() {
      if (list) return list;
      var nodes = [], blks = [], disp = new Map();
      function blockOf(e) {
        for (; e && e !== main; e = e.parentElement) {
          var v = disp.get(e);
          if (v === undefined) { v = !/^inline/.test(getComputedStyle(e).display); disp.set(e, v); }
          if (v) return e;
        }
        return main;
      }
      var w = document.createTreeWalker(main, NodeFilter.SHOW_TEXT), n, p, u;
      while ((n = w.nextNode())) {
        p = n.parentElement;
        if (!n.nodeValue.length || !p || p.closest(o.skip) || ((u = p.closest('[data-bn-ui], .bn-fold-hide, .bn-out')) && main.contains(u)) ||
            !p.getClientRects().length || p.isContentEditable || getComputedStyle(p).visibility !== 'visible' || shut(n)) continue;
        nodes.push(n); blks.push(blockOf(p));
      }
      list = { nodes: nodes, blks: blks, bel: [] };
      return list;
    }
    track(new MutationObserver(function () { list = null; later(); })).observe(main, {
      childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['class', 'open', 'hidden', 'style']
    });

    /* A place is { k: index into list.nodes, i: offset of a code point's first unit }. */
    function node(p) { return list.nodes[p.k]; }
    function len(s, i) { var c = s.charCodeAt(i); return c >= 0xD800 && c < 0xDC00 && i + 1 < s.length ? 2 : 1; }
    function start(s, i) { var c = s.charCodeAt(i); return i > 0 && c >= 0xDC00 && c < 0xE000 && len(s, i - 1) === 2 ? i - 1 : i; }
    function cls(p) { var s = node(p).nodeValue, c = s.substr(p.i, len(s, p.i)); return /\s/.test(c) ? 0 : WORD.test(c) ? 2 : 1; }
    function step(p, d) {
      var k = p.k, s = list.nodes[k].nodeValue, i = d > 0 ? p.i + len(s, p.i) : p.i - 1;
      if (i < 0 || i >= s.length) {
        k += d;
        if (k < 0 || k >= list.nodes.length) return null;
        s = list.nodes[k].nodeValue;
        i = d > 0 ? 0 : s.length - 1;
      }
      return { k: k, i: start(s, i) };
    }
    function gap(a, b) { return a.k !== b.k && list.blks[a.k] !== list.blks[b.k]; }
    function same(a, b) { return a.k === b.k && a.i === b.i; }
    function before(a, b) { return a.k < b.k || (a.k === b.k && a.i < b.i); }
    /* The character's box; null for a space the layout collapsed. A rendered space is a place too; ink is a
       character that is not blank, where a block, the page or the screen starts. */
    function rect(p) {
      var r = document.createRange(), n = node(p);
      r.setStart(n, p.i); r.setEnd(n, p.i + len(n.nodeValue, p.i));
      var rs = r.getClientRects();
      for (var j = 0; j < rs.length; j++) if (rs[j].width > 0) return rs[j];
      return null;
    }
    function ink(p) { return cls(p) !== 0 && !!rect(p); }
    function mid(r) { return (r.top + r.bottom) / 2; }
    function firstSolid(k) {
      for (var p = { k: k, i: 0 }; p && p.k === k; p = step(p, 1)) if (ink(p)) return p;
      return null;
    }

    /* Where the Range points, as a place on visible text: a boundary between nodes, or in text that went out of
       sight, moves on to the next visible character (or back to the last one). */
    function cur() {
      var p = rng && placeOf(rng);
      return p ? set(p) : null;
    }
    function placeOf(r) {
      var L = texts(), n = r.startContainer, k = L.nodes.indexOf(n), p = null, q;
      if (k === -1 && n.nodeType === 3) { list = null; L = texts(); k = L.nodes.indexOf(n); } /* the list may predate it */
      if (k === -1) {
        var lo = 0, hi = L.nodes.length;
        try {
          while (lo < hi) { var m = (lo + hi) >> 1; if (r.comparePoint(L.nodes[m], 0) < 0) lo = m + 1; else hi = m; }
        } catch (e) { lo = 0; }
        if (lo < L.nodes.length) p = { k: lo, i: 0 };
        else if (L.nodes.length) p = { k: L.nodes.length - 1, i: L.nodes[L.nodes.length - 1].nodeValue.length - 1 };
      } else p = { k: k, i: start(n.nodeValue, Math.min(r.startOffset, n.nodeValue.length - 1)) };
      if (!p) return null;
      for (q = p; q; q = step(q, 1)) if (rect(q)) return q;
      for (q = p; q; q = step(q, -1)) if (rect(q)) return q;
      return null;
    }
    /* The cursor's place, or, when the reader scrolled it out of sight, the first line on screen (as Vim keeps it) */
    function here() {
      var p = cur(), r = p && rect(p), s;
      if (r && (r.bottom <= o.barH() || r.top >= window.innerHeight) && (s = onScreen(24))) { goal = null; return set(s); }
      return p;
    }
    function set(p) {
      if (!rng) rng = document.createRange();
      rng.setStart(node(p), p.i);
      rng.collapse(true);
      return p;
    }

    /* ----- Motions: each takes a place and returns the new one (the same when it cannot move) ----- */
    function lr(p, d) {
      for (var a = p, q; (q = step(a, d)); a = q) { if (gap(a, q)) break; if (rect(q)) return q; }
      return p;
    }
    /* The farthest character on p's visual line in direction d */
    function lineEdge(p, d) {
      var r0 = rect(p), best = p;
      for (var a = p, q; (q = step(a, d)); a = q) {
        if (gap(a, q)) break;
        var r = rect(q);
        if (!r) continue;
        if (Math.abs(mid(r) - mid(r0)) > r0.height / 2) break;
        best = q;
      }
      return best;
    }
    /* ^: the line's first non-blank; $: its last character, a blank only where the text keeps its spaces (code) */
    function lineStart(p) {
      var q = lineEdge(p, -1), e = lineEdge(p, 1);
      while (cls(q) === 0 && before(q, e)) q = lr(q, 1);
      return q;
    }
    function lineEnd(p) {
      var q = lineEdge(p, 1), s = lineEdge(p, -1), cs = getComputedStyle(node(q).parentElement), ws = cs.whiteSpaceCollapse;
      if (ws ? ws !== 'collapse' && ws !== 'preserve-breaks' : /^(pre|pre-wrap|break-spaces)$/.test(cs.whiteSpace)) return q;
      while (cls(q) === 0 && before(s, q)) q = lr(q, -1);
      return q;
    }
    function cx(r) { return (r.left + r.right) / 2; }
    /* The character on the next visual line in direction d whose box holds the goal column (a character's centre),
       else the nearest one */
    function vert(p, d) {
      var r0 = rect(p), x = goal === null ? cx(r0) : goal, line = null, best = p, bestDx = Infinity;
      for (var a = p, q; (q = step(a, d)); a = q) {
        var r = rect(q);
        if (!r) continue;
        var m = mid(r);
        if (!line) { if (d > 0 ? m > r0.bottom : m < r0.top) line = r; else continue; }
        else if (d > 0 ? m > line.bottom : m < line.top) break;
        var dx = x < r.left ? r.left - x : x >= r.right ? x - r.right + .5 : 0;
        if (dx < bestDx || (dx === bestDx && d < 0)) { best = q; bestDx = dx; }
      }
      return best;
    }
    /* Vim's words: a run of letters, digits and _, or a run of other non-blank characters */
    function wordFwd(p) {
      var c = cls(p), blank = c === 0, q = p;
      for (var r; (r = step(q, 1)); ) {
        if (gap(q, r)) blank = true;
        q = r;
        var k = cls(q);
        if (k === 0) { blank = true; continue; }
        if ((blank || k !== c) && rect(q)) return q;
      }
      return p;
    }
    function wordEnd(p) {
      var q = step(p, 1);
      while (q && cls(q) === 0) q = step(q, 1);
      if (!q) return p;
      for (var c = cls(q), r; (r = step(q, 1)) && !gap(q, r) && cls(r) === c; ) q = r;
      return q;
    }
    function wordBack(p) {
      var q = step(p, -1);
      while (q && cls(q) === 0) q = step(q, -1);
      if (!q) return p;
      for (var c = cls(q), r; (r = step(q, -1)) && !gap(r, q) && cls(r) === c; ) q = r;
      return q;
    }
    function blockEl(k) {
      if (!list.bel[k]) {
        var b = list.nodes[k].parentElement.closest(BLOCK);
        list.bel[k] = b && main.contains(b) ? b : list.blks[k];
      }
      return list.bel[k];
    }
    function blockStart(k) {
      var B = blockEl(k), j = k, s;
      while (j > 0 && blockEl(j - 1) === B) j--;
      for (; j < list.nodes.length && blockEl(j) === B; j++) if ((s = firstSolid(j))) return s;
      return null;
    }
    function nextBlock(p) {
      var B = blockEl(p.k), s;
      for (var k = p.k + 1; k < list.nodes.length; k++) if (blockEl(k) !== B && (s = firstSolid(k))) return s;
      return p;
    }
    function prevBlock(p) {
      var s = blockStart(p.k), B = blockEl(p.k);
      if (s && before(s, p)) return s;
      for (var k = (s ? s.k : p.k) - 1; k >= 0; k--) if (blockEl(k) !== B && firstSolid(k)) return blockStart(k);
      return p;
    }
    function first() {
      for (var k = 0, s; k < list.nodes.length; k++) if ((s = firstSolid(k))) return s;
      return null;
    }
    function last() {
      for (var k = list.nodes.length - 1; k >= 0; k--) {
        for (var i = list.nodes[k].nodeValue.length - 1; i >= 0; i--) if (ink({ k: k, i: i })) return lineStart({ k: k, i: i });
      }
      return null;
    }
    /* The first character on screen at least m px below the bar, where the cursor starts */
    function onScreen(m) {
      var y = o.barH() + (m || 0);
      texts();
      for (var k = 0, s, r; k < list.nodes.length; k++) {
        if (list.nodes[k].parentElement.getBoundingClientRect().bottom <= y) continue;
        for (s = { k: k, i: 0 }; s && s.k === k; s = step(s, 1)) if (ink(s) && (r = rect(s)).top >= y) return s;
      }
      return first();
    }

    /* ----- Drawing and keeping it in view ----- */
    /* The boxes between the cursor's text and main that clip what overflows them (a wide table's pane) */
    function panes(p) {
      var out = [];
      for (var e = node(p).parentElement; e && e !== main; e = e.parentElement) {
        var cs = getComputedStyle(e);
        if (cs.overflowX !== 'visible' || cs.overflowY !== 'visible') out.push(e);
      }
      return out;
    }
    /* The box is drawn over the part of the character its panes leave in sight, and hidden when they clip it all,
       so it never sticks out of a pane and widens the page */
    function redraw() {
      var p = vimKeys() ? cur() : null, r = p && rect(p);
      if (r) {
        var L = r.left, T = r.top, R = r.right, B = r.bottom;
        panes(p).forEach(function (e) {
          var b = e.getBoundingClientRect();
          L = Math.max(L, b.left); T = Math.max(T, b.top); R = Math.min(R, b.right); B = Math.min(B, b.bottom);
        });
        r = R > L && B > T ? { left: L, top: T, width: R - L, height: B - T } : null;
      }
      box.hidden = !r;
      if (!r) return;
      box.classList.toggle('on-hit', !!node(p).parentElement.closest('mark.bn-hit.current'));
      var s = box.style;
      s.width = Math.max(r.width, 2) + 'px'; s.height = r.height + 'px';
      s.left = (r.left + window.scrollX) + 'px'; s.top = (r.top + window.scrollY) + 'px';
      var b = box.getBoundingClientRect();
      if (Math.abs(b.left - r.left) > .5 || Math.abs(b.top - r.top) > .5) {
        s.left = (parseFloat(s.left) + r.left - b.left) + 'px'; s.top = (parseFloat(s.top) + r.top - b.top) + 'px';
      }
    }
    function later() { if (!frame) frame = requestAnimationFrame(function () { frame = 0; redraw(); }); }
    /* Scroll each pane that scrolls, innermost first, then the page, until the character is in sight */
    function show(p) {
      var r = rect(p), top = o.barH() + 24, bot = window.innerHeight - 24, h = window.innerHeight;
      if (!r) return;
      panes(p).forEach(function (e) {
        var b = e.getBoundingClientRect(), m = 24, L = b.left + e.clientLeft, T = b.top + e.clientTop;
        var R = L + e.clientWidth, B = T + e.clientHeight, th = e.querySelector('thead');
        if (th && !th.contains(node(p))) T += th.offsetHeight;
        var dx = e.scrollWidth <= e.clientWidth ? 0 : r.left < L + m ? r.left - L - m : r.right > R - m ? r.right - R + m : 0;
        var dy = e.scrollHeight <= e.clientHeight ? 0 : r.top < T + m ? r.top - T - m : r.bottom > B - m ? r.bottom - B + m : 0;
        if (dx || dy) { e.scrollLeft += dx; e.scrollTop += dy; r = rect(p); }
      });
      if (r.top >= top && r.bottom <= bot) return;
      var far = r.bottom < top - h / 2 || r.top > bot + h / 2;
      var dy = far ? r.top - (top + bot) / 2 : r.top < top ? r.top - top : r.bottom - bot;
      window.scrollBy({ top: dy, behavior: 'instant' });
    }
    function moveTo(p, keepGoal) {
      set(p);
      if (!keepGoal) goal = null;
      show(p);
      redraw();
      paint();
    }

    /* ----- Visual mode: v selects from where it started (vAt, a collapsed Range, as the page may change) to the
       cursor, both characters included; V takes their whole blocks. The selection is the page's own, so the comment
       keys read it as they read a mouse selection. ----- */
    function blockEnd(k) {
      var B = blockEl(k), j = k;
      while (j + 1 < list.nodes.length && blockEl(j + 1) === B) j++;
      var s = list.nodes[j].nodeValue;
      return { k: j, i: start(s, s.length - 1) };
    }
    function paint() {
      if (!vMode) return;
      var a = placeOf(vAt), L = list, p = cur();
      if (list !== L) a = placeOf(vAt);
      if (!a || !p) return;
      var lo = before(p, a) ? p : a, hi = lo === p ? a : p;
      if (vMode === 'V') { lo = blockStart(lo.k) || lo; hi = blockEnd(hi.k); }
      var n = node(hi);
      window.getSelection().setBaseAndExtent(node(lo), lo.i, n, hi.i + len(n.nodeValue, hi.i));
    }
    /* v or V: start that mode, switch to it, or leave it when it is the one on */
    function visual(m) {
      if (!m || m === vMode) { leave(); return; }
      var p = here();
      if (!p) return;
      if (!vMode) { vAt = document.createRange(); vAt.setStart(node(p), p.i); vAt.collapse(true); }
      vMode = m;
      redraw();
      paint();
    }
    function leave() {
      if (!vMode) return;
      vMode = ''; vAt = null;
      window.getSelection().removeAllRanges();
    }
    listen(document, 'mousedown', function () { vMode = ''; vAt = null; }, true);

    /* Two-key commands (dd, ]c, ]d): a first key of one is only a prefix, as in Vim, and waits for the second
       without a time limit. A second key that makes no command's key drops the prefix and acts on its own. */
    function seq(keys) {
      for (var i = 0; i < commands.length; i++) {
        var c = commands[i];
        if (ownKeys(c).some(function (s) { return s.length === 2 && (keys.length === 2 ? s === keys : s.charAt(0) === keys); })) return c;
      }
      return null;
    }

    /* Ctrl+D, U, F: scroll by dy and take the cursor along the lines it scrolled past, so it keeps its place on screen */
    function scroll(dy) {
      var p = vimKeys() && here(), r0 = p && rect(p);
      window.scrollBy({ top: dy, behavior: 'instant' });
      if (!r0) return;
      /* the line nearest the screen top the cursor had before the scroll */
      var d = dy > 0 ? 1 : -1, q = p, best = p, dist = Math.abs(rect(p).top - r0.top), n, t;
      if (goal === null) goal = cx(r0);
      while (!same(n = vert(q, d), q)) {
        q = n;
        t = Math.abs(rect(q).top - r0.top);
        if (t > dist && (d > 0 ? rect(q).top > r0.top : rect(q).top < r0.top)) break;
        if (t < dist) { best = q; dist = t; }
      }
      moveTo(best, true);
    }

    /* n N: the next match after the cursor, or the last before it; inclusive counts one at the cursor (the search
       box's Enter). Wraps around like Vim. */
    function toMatch(d, inclusive) {
      var gs = o.hits(), p = here(), at = -1, i;
      if (!gs.length) return false;
      var r = p && document.createRange();
      if (r) { r.setStart(node(p), p.i); r.collapse(true); }
      for (i = 0; i < gs.length && r; i++) {
        var c = r.comparePoint(gs[i][0].firstChild, 0);
        if (d > 0 && (c > 0 || (inclusive && c === 0))) { at = i; break; }
        if (d < 0 && (c < 0 || (inclusive && c === 0))) at = i;
      }
      if (at === -1) at = d > 0 ? 0 : gs.length - 1;
      o.go(at, true);
      list = null;
      if (!rng) rng = document.createRange();
      rng.setStart(gs[at][0].firstChild, 0);
      rng.collapse(true);
      goal = null;
      redraw();
      paint();
      return true;
    }

    var MOVES = {
      h: function (p) { return lr(p, -1); }, l: function (p) { return lr(p, 1); },
      j: function (p) { return vert(p, 1); }, k: function (p) { return vert(p, -1); },
      w: wordFwd, b: wordBack, e: wordEnd, 0: function (p) { return lineEdge(p, -1); }, '^': lineStart, $: lineEnd,
      '}': nextBlock, '{': prevBlock, G: function () { return last(); }, gg: function () { return first(); }
    };
    function consume(e) { e.preventDefault(); e.stopImmediatePropagation(); }
    listen(window, 'keydown', function (e) {
      var t = e.target, k = e.key;
      /* a focused control of a question card has its own keys (j k gc there move between its options) */
      if (!vimKeys() || e.ctrlKey || e.metaKey || e.altKey || e.isComposing || e.keyCode === 229 || lead || leadBlocked() ||
          editable(t) || !(t === document.body || t === document.documentElement || main.contains(t)) ||
          t.closest('.question')) return;
      if (/^(Shift|Control|Alt|Meta|CapsLock)$/.test(k)) return;
      if (pend) {
        var two = seq(pend + k);
        pend = null;
        if (two) { consume(e); count = ''; two.run(); return; }
      }
      if (k === 'Escape' && vMode) { consume(e); leave(); return; }
      if (gPend) { gPend = false; if (k === 'g') k = 'gg'; else count = ''; }
      if (/^[1-9]$/.test(k) || (k === '0' && count)) { consume(e); count += k; return; }
      if (k === 'g') { consume(e); gPend = true; return; }
      if (k.length === 1 && !e.repeat && seq(k)) { consume(e); count = ''; pend = k; return; }
      var given = +count, times = Math.min(given || 1, 999), q;
      count = '';
      if (k === 'n' || k === 'N') { consume(e); while (times--) toMatch(k === 'n' ? 1 : -1, false); return; }
      var fn = MOVES[k], p = fn && here();
      if (!p) return;
      consume(e);
      if (k === 'j' || k === 'k') { if (goal === null) goal = cx(rect(p)); }
      /* a count before G or gg picks that block; before $, the end of a line further down */
      if ((k === 'G' || k === 'gg') && given) for (p = first(); --times > 0 && !same(q = nextBlock(p), p); ) p = q;
      else if (k === 'G' || k === 'gg') p = fn(p) || p;
      else if (k === '$') { while (--times > 0) p = vert(p, 1); p = lineEnd(p); }
      else for (; times-- && !same(q = fn(p) || p, p); ) p = q;
      moveTo(p, k === 'j' || k === 'k');
    }, true);
    listen(window, 'blur', function () { count = ''; gPend = false; pend = null; });

    /* A click in the text puts the cursor on the character under the pointer */
    main.addEventListener('mouseup', function (e) {
      if (!vimKeys() || e.button !== 0) return;
      var sel = window.getSelection();
      if (sel && !sel.isCollapsed) return;
      var n, i, cp;
      if (document.caretPositionFromPoint) {
        cp = document.caretPositionFromPoint(e.clientX, e.clientY);
        if (cp) { n = cp.offsetNode; i = cp.offset; }
      } else if (document.caretRangeFromPoint) {
        cp = document.caretRangeFromPoint(e.clientX, e.clientY);
        if (cp) { n = cp.startContainer; i = cp.startOffset; }
      }
      if (!n || n.nodeType !== 3 || texts().nodes.indexOf(n) === -1) return;
      var s = n.nodeValue, p = { k: list.nodes.indexOf(n), i: start(s, Math.min(i, s.length - 1)) }, r, b;
      if (p.i > 0 && (r = rect(b = { k: p.k, i: start(s, p.i - 1) })) && e.clientX >= r.left && e.clientX < r.right) p = b;
      moveTo(p);
    });

    listen(window, 'resize', function () { list = null; later(); });
    listen(document, 'scroll', function (e) { if (e.target !== document) later(); }, true);
    if (window.ResizeObserver) track(new ResizeObserver(later)).observe(main);

    function sync() {
      if (vimKeys() && !cur()) { texts(); var p = onScreen(); if (p) set(p); }
      if (!vimKeys()) leave();
      redraw();
    }
    function save() {
      var p = cur();
      if (!p) return null;
      var r = document.createRange();
      r.selectNodeContents(main);
      r.setEnd(node(p), p.i);
      return r.toString().length;
    }
    function restore(at) {
      if (at === null || at === undefined) return;
      list = null;
      var w = document.createTreeWalker(main, NodeFilter.SHOW_TEXT), n, prev = null;
      while ((n = w.nextNode())) {
        if (at < n.nodeValue.length) { rng.setStart(n, at); rng.collapse(true); redraw(); return; }
        at -= n.nodeValue.length; prev = n;
      }
      if (prev) { rng.setStart(prev, prev.nodeValue.length); rng.collapse(true); }
      redraw();
    }
    window.bnCursor = {
      range: function () { var p = cur(); if (!p) return null; var r = document.createRange(); r.setStart(node(p), p.i); r.collapse(true); return r; },
      place: function (n, i) {
        if (!rng) rng = document.createRange();
        rng.setStart(n, i); rng.collapse(true);
        var p = cur();
        if (p) moveTo(p);
      }
    };
    return { save: save, restore: restore, toMatch: toMatch, scroll: scroll, sync: sync, range: window.bnCursor.range,
             place: window.bnCursor.place, visual: visual, leave: leave, mode: function () { return vimKeys() ? vMode : ''; } };
  }

  /* ================= Vim keys for review textareas (on by default) ================= */
  function makeVim(isOn) {
    function cls(c) { return /\s/.test(c) ? 0 : /\w/.test(c) ? 1 : 2; }
    function lineStart(v, p) { return v.lastIndexOf('\n', p - 1) + 1; }
    function lineEnd(v, p) { var i = v.indexOf('\n', p); return i === -1 ? v.length : i; }
    function firstNonBlank(v, p) {
      var s = lineStart(v, p), e = lineEnd(v, p);
      while (s < e && /[ \t]/.test(v.charAt(s))) s++;
      return s;
    }
    function wordNext(v, p) {
      var n = v.length;
      if (p >= n) return n;
      var c = cls(v.charAt(p));
      if (c) while (p < n && cls(v.charAt(p)) === c) p++;
      while (p < n && cls(v.charAt(p)) === 0) p++;
      return p;
    }
    function wordPrev(v, p) {
      if (p <= 0) return 0;
      p--;
      while (p > 0 && cls(v.charAt(p)) === 0) p--;
      var c = cls(v.charAt(p));
      while (p > 0 && cls(v.charAt(p - 1)) === c) p--;
      return p;
    }
    function wordEnd(v, p) {
      var n = v.length;
      if (p >= n - 1) return Math.max(0, n - 1);
      p++;
      while (p < n - 1 && cls(v.charAt(p)) === 0) p++;
      var c = cls(v.charAt(p));
      while (p < n - 1 && cls(v.charAt(p + 1)) === c) p++;
      return p;
    }

    function attach(ta, ind) {
      var st = { mode: 'insert', pend: '', reg: '', line: false, undo: null };
      function show() {
        var on = isOn();
        ind.hidden = !on;
        ind.textContent = st.mode === 'normal' ? 'NORMAL' + (st.pend ? ' ' + st.pend : '') : 'INSERT';
        ind.classList.toggle('normal', st.mode === 'normal');
      }
      function pos() { return ta.selectionStart; }
      function put(p) {
        var v = ta.value;
        p = Math.max(0, Math.min(p, v.length));
        ta.setSelectionRange(p, (st.mode === 'normal' && p < lineEnd(v, p)) ? p + 1 : p);
      }
      function edit(s, e, text) {
        var v = ta.value;
        ta.value = v.slice(0, s) + text + v.slice(e);
        ta.dispatchEvent(new Event('input', { bubbles: true }));
      }
      function snap() { st.undo = { v: ta.value, p: pos() }; }
      function insert(p, noSnap) {
        if (!noSnap) snap();
        st.mode = 'insert'; show();
        ta.setSelectionRange(p, p);
      }
      function normalAt(p) {
        var v = ta.value, ls = lineStart(v, p), le = lineEnd(v, p);
        st.mode = 'normal'; show();
        put(Math.max(ls, Math.min(p, le - 1)));
      }
      function cut(s, e, ins) {
        snap();
        st.reg = ta.value.slice(s, e); st.line = false;
        edit(s, e, '');
        if (ins) insert(s, true); else normalAt(s);
      }
      function cmd(k) {
        var v = ta.value, p = pos(), ls = lineStart(v, p), le = lineEnd(v, p), t;
        if (st.pend === 'g') { st.pend = ''; if (k === 'g') put(0); show(); return; }
        if (st.pend === 'd' || st.pend === 'c') {
          var op = st.pend; st.pend = '';
          if (k === 'd' && op === 'd') {
            snap();
            st.reg = v.slice(ls, le); st.line = true;
            if (le < v.length) edit(ls, le + 1, '');
            else if (ls > 0) { edit(ls - 1, le, ''); ls = lineStart(ta.value, ls - 1); }
            else edit(0, le, '');
            normalAt(firstNonBlank(ta.value, ls));
          } else if (k === 'w') {
            if (op === 'c' && cls(v.charAt(p)) !== 0) {
              t = p; while (t + 1 < v.length && cls(v.charAt(t + 1)) === cls(v.charAt(p))) t++;
              t++;
            } else {
              t = wordNext(v, p);
              if (v.slice(p, t).indexOf('\n') !== -1) t = le;
            }
            cut(p, t, op === 'c');
          } else show();
          return;
        }
        switch (k) {
          case 'h': put(Math.max(ls, p - 1)); break;
          case 'l': put(Math.min(Math.max(ls, le - 1), p + 1)); break;
          case 'j':
            if (le < v.length) { t = lineEnd(v, le + 1); put(Math.min(le + 1 + (p - ls), Math.max(le + 1, t - 1))); }
            break;
          case 'k':
            if (ls > 0) { t = lineStart(v, ls - 1); put(Math.min(t + (p - ls), Math.max(t, ls - 2))); }
            break;
          case 'w': put(Math.min(wordNext(v, p), Math.max(0, v.length - 1))); break;
          case 'b': put(wordPrev(v, p)); break;
          case 'e': put(wordEnd(v, p)); break;
          case '0': put(ls); break;
          case '^': put(firstNonBlank(v, p)); break;
          case '$': put(Math.max(ls, le - 1)); break;
          case 'G': put(lineStart(v, v.length)); break;
          case 'g': case 'd': case 'c': st.pend = k; break;
          case 'i': insert(p); break;
          case 'a': insert(Math.min(p + 1, le)); break;
          case 'I': insert(firstNonBlank(v, p)); break;
          case 'A': insert(le); break;
          case 'o': snap(); edit(le, le, '\n'); insert(le + 1, true); break;
          case 'O': snap(); edit(ls, ls, '\n'); insert(ls, true); break;
          case 'x':
            if (p < le) { snap(); st.reg = v.charAt(p); st.line = false; edit(p, p + 1, ''); normalAt(p); }
            break;
          case 'D': cut(p, le, false); break;
          case 'C': cut(p, le, true); break;
          case 'u':
            if (st.undo) { var u = st.undo; snap(); edit(0, ta.value.length, u.v); normalAt(u.p); }
            break;
          case 'p':
            if (!st.reg) break;
            snap();
            if (st.line) { edit(le, le, '\n' + st.reg); normalAt(firstNonBlank(ta.value, le + 1)); }
            else { t = p < le ? p + 1 : p; edit(t, t, st.reg); normalAt(t + st.reg.length - 1); }
            break;
        }
        show();
      }
      ta.addEventListener('keydown', function (e) {
        if (!isOn() || e.isComposing || e.metaKey || e.ctrlKey || e.altKey) return;
        var k = e.key;
        if (st.mode === 'insert') {
          if (k !== 'Escape') return;
          e.preventDefault(); e.stopImmediatePropagation();
          var p = pos(), v = ta.value;
          normalAt(p > lineStart(v, p) ? p - 1 : p);
          return;
        }
        if (k === 'Escape') {
          if (st.pend) { e.preventDefault(); e.stopImmediatePropagation(); st.pend = ''; show(); }
          return; /* a bare Esc in normal mode is left to the box that owns the textarea */
        }
        if (k.length > 1 && k !== 'Enter' && k !== 'Backspace' && k !== 'Delete') return; /* arrows, Tab, Home... */
        e.preventDefault(); e.stopImmediatePropagation();
        if (!ta.readOnly) cmd(k); // a box locked by an image upload takes no commands
      });
      ta.addEventListener('mouseup', function () {
        if (isOn() && st.mode === 'normal' && ta.selectionStart === ta.selectionEnd) put(ta.selectionStart);
      });
      /* Coming back to a box always starts in INSERT: a box left in NORMAL (Esc, Cmd+Enter) swallowed
         spaces and letters while IME input (Hangul) still went through, which looked like broken typing. */
      ta.addEventListener('focus', function () {
        if (st.mode === 'normal') { st.mode = 'insert'; st.pend = ''; show(); }
      });
      show();
      var ctl = {
        show: show,
        mode: function () { return isOn() ? st.mode : 'off'; },
        reset: function () { st.mode = 'insert'; st.pend = ''; show(); },
        normal: function () {
          if (!isOn() || st.mode === 'normal') return;
          st.pend = '';
          var p = pos(), v = ta.value;
          normalAt(p > lineStart(v, p) ? p - 1 : p);
        }
      };
      vimOf.set(ta, ctl);
      return ctl;
    }
    return { attach: attach };
  }

  /* ================= Review layer: questions, comments, picker, notes, export ================= */
  function setupReview(main, page, rev) {
    var path = location.pathname || '';
    var filePath = decodeURIComponent(path);
    var base = (decodeURIComponent(path.split('/').pop() || '') || 'document').replace(/\.x?html?$/i, '') || 'document';
    var docId = docIdOf();
    var KEY = 'anno:' + docId, AKEY = KEY + ':answers', NKEY = KEY + ':notes', VKEY = 'bn-vim';
    var FILE = base + '-comments.md', MAXQ = 400, SNIP = 120;
    var PICK = 'p, li, td, th, tr, table, h1, h2, h3, h4, h5, h6, figure, img, math, pre, blockquote, dt, dd, dl, details, .callout, .card, .kpi, .kpis, .question';

    var ls = null;
    try { ls = window.localStorage; ls.getItem(KEY); } catch (e) { ls = null; }
    function load(k, d) {
      if (!ls) return d;
      try { var v = JSON.parse(ls.getItem(k)); return v == null ? d : v; } catch (e) { return d; }
    }
    /* The keys of what the reader types (comments, answers, notes) whose last write failed, and the notice shown
       while there are any; a setting or a round that was not saved is no reason to export. */
    var unsaved = {}, unsavedBox = null;
    function put(k, v) {
      if (!ls) return;
      var ok = true;
      try { if (v == null) ls.removeItem(k); else ls.setItem(k, JSON.stringify(v)); } catch (e) { ok = false; }
      if (k !== KEY && k !== AKEY && k !== NKEY) return;
      if (ok) delete unsaved[k]; else unsaved[k] = true;
      showUnsaved();
    }
    function showUnsaved() { if (unsavedBox) unsavedBox.hidden = !reviewable() || (!!ls && !Object.keys(unsaved).length); }
    var store = load(KEY, []);
    if (!(store instanceof Array)) store = [];
    var answers = load(AKEY, {});
    if (!answers || typeof answers !== 'object' || answers instanceof Array) answers = {};
    var notes = load(NKEY, '');
    if (typeof notes !== 'string') notes = '';

    /* Review rounds: an export records what it sent; once the page content changes (the agent revised it),
       everything sent and not edited since is swept into a one-level archive that Restore brings back. */
    var RKEY = KEY + ':round', PKEY = KEY + ':prev';
    var round = load(RKEY, null), swept = null;
    if (!round || typeof round !== 'object') round = {};
    function sig(a) {
      var s = [(a && a.choice) || [], ((a && a.text) || '').trim(), ((a && a.note) || '').trim()];
      if (a && a.other && a.other.trim()) s.push(a.other.trim()); // only when set, so rounds exported before "Other" still match
      if (a && a.added && a.added.length) s.push(['added'].concat(a.added)); // the same for own options and option comments
      var on = optNoteKeys(a).sort();
      if (on.length) s.push(['optNotes'].concat(on.map(function (v) { return [v, String(a.optNotes[v]).trim()]; })));
      if (a && a.otherNote && a.otherNote.trim()) s.push(['otherNote', a.otherNote.trim()]);
      var ed = filledKeys(a && a.edits).sort(); // edited option texts, no longer made but still in older answers and rounds
      if (ed.length) s.push(['edits'].concat(ed.map(function (v) { return [v, norm(a.edits[v])]; })));
      return JSON.stringify(s);
    }
    function snapshot() {
      var s = { c: {}, a: {}, n: notes.trim() };
      store.forEach(function (c) { s.c[c.id] = c.body || ''; });
      Object.keys(answers).forEach(function (id) { s.a[id] = sig(answers[id]); });
      return s;
    }
    /* r: a round taken when an export was built (sentRound), marked once it went out; else the review as it is now. */
    function sentRound() { return { rev: rev, sent: snapshot() }; }
    function markSent(r) { round = r && r.sent ? r : sentRound(); put(RKEY, round); page.changes.markRead(); }
    function sweep(sent) {
      var gone = { at: Date.now(), comments: [], answers: {}, notes: '' }, n = 0;
      store = store.filter(function (c) {
        var hit = sent.c && Object.prototype.hasOwnProperty.call(sent.c, c.id) && sent.c[c.id] === (c.body || '');
        if (hit) gone.comments.push(c);
        return !hit;
      });
      Object.keys(answers).forEach(function (id) {
        if (sent.a && sent.a[id] === sig(answers[id])) { gone.answers[id] = answers[id]; delete answers[id]; n++; }
      });
      var s = (sent.n || '').trim(), t = notes.trim();
      if (s && t.indexOf(s) === 0) { gone.notes = s; notes = t.slice(s.length).replace(/^\s+/, ''); }
      if (!gone.comments.length && !n && !gone.notes) return null;
      put(KEY, store.length ? store : null);
      put(AKEY, Object.keys(answers).length ? answers : null);
      put(NKEY, notes.trim() ? notes : null);
      put(PKEY, gone);
      var items = [];
      if (gone.comments.length) items.push(gone.comments.length + (gone.comments.length === 1 ? ' comment' : ' comments'));
      if (n) items.push(n + (n === 1 ? ' answer' : ' answers'));
      if (gone.notes) items.push('the general notes');
      return items;
    }
    if (round.rev !== rev) {
      if (round.rev && round.sent) swept = sweep(round.sent);
      round = { rev: rev };
      put(RKEY, round);
    }
    /* Default: on with a mouse, off on touch screens (no Esc key, and a box left in NORMAL eats typing);
       <html data-vim-default="off"> (written by `tidemark new` when the config sets vim_default = false)
       turns the default off on every device. An explicit toggle, stored under VKEY, wins on any device. */
    var coarse = !!(window.matchMedia && window.matchMedia('(pointer: coarse)').matches);
    var vimDefaultOff = document.documentElement.getAttribute('data-vim-default') === 'off';
    var vimSaved = load(VKEY, null);
    var vimOn = vimSaved === null ? !coarse && !vimDefaultOff : vimSaved !== false;
    var vim = makeVim(function () { return vimOn; });

    var questions = [], qVims = [], qBoxes = [], anchors = {}, orphan = {}, pop = null, popVim = null;
    /* A press that takes focus from an answer box must land where it began: what leaving the box changes above the
       pointer (its Vim line going, Other's text moving into the list) waits until the press is over. A click outside
       the cards runs it once the click has its target and before any handler sees it (an export then has the draft in
       the list); a click on a card, or a press without a click, runs it just after, so the card's own click (a toggle,
       a Comment button) acts first and the move does not undo it. */
    var pressing = false, afterPress = [], toggled = null; // toggled: the choice the press's click changed, while its work waits
    function released() { var fs = afterPress; afterPress = []; fs.forEach(function (f) { f(); }); }
    ['pointerdown', 'mousedown'].forEach(function (t) {
      listen(document, t, function () { // the last press's work first, with its toggle; then only this press's counts
        released(); pressing = true; toggled = null;
      }, true);
    });
    ['pointerup', 'mouseup', 'pointercancel'].forEach(function (t) {
      listen(document, t, function () { pressing = false; setTimeout(released, 0); }, true);
    });
    listen(document, 'click', function (e) { if (!e.target.closest('.question')) released(); }, true);
    listen(document, 'change', function (e) {
      if (e.target.type !== 'radio' && e.target.type !== 'checkbox') return;
      toggled = e.target;
      setTimeout(function () { toggled = null; }, 0); // after the work the press's release queued
    }, true);
    function whenReleased(f) { if (pressing) afterPress.push(f); else f(); }
    var heads = [].slice.call(main.querySelectorAll('h1, h2, h3, h4, h5, h6'));

    function save() { put(KEY, store.length ? store : null); }
    function saveAnswers() { put(AKEY, Object.keys(answers).length ? answers : null); }
    function isAnswered(a) { return !!a && ((a.choice && a.choice.length) || (a.text && a.text.trim()) || (a.other && a.other.trim())); }
    function byId(id) {
      for (var i = 0; i < store.length; i++) { if (store[i].id === id) return store[i]; }
      return null;
    }

    /* Section of a node: the last heading at or before it */
    function elementOf(node) { return node.nodeType === 1 ? node : node.parentNode; }
    function headingFor(node) {
      var e = elementOf(node), best = null;
      for (var i = 0; i < heads.length; i++) {
        var pos = heads[i].compareDocumentPosition(e);
        if (heads[i] === e || (pos & 4) || (pos & 16)) best = heads[i];
        else break;
      }
      return best;
    }
    /* Section label for the panel and export: empty when it is the page title (h1) or the top of the page */
    function secLabel(t) {
      var h1 = main.querySelector('h1');
      return (!t || t === 'Document' || (h1 && t === headingTitle(h1))) ? '' : t;
    }
    function headingTitle(h) {
      if (!h) return 'Document';
      var c = h.cloneNode(true);
      [].slice.call(c.querySelectorAll('.badge, [data-bn-ui]')).forEach(function (b) { b.parentNode.removeChild(b); });
      return norm(c.textContent);
    }

    /* ---------- Text anchors: quote plus occurrence index inside an optional section.entry ---------- */
    function scan(scope) {
      var w = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT, {
        acceptNode: function (n) {
          var p = n.parentNode;
          return (p && p.closest && p.closest('.bn-copy, .bn-del, script, style')) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
        }
      }, false);
      var text = '', nodes = [], offs = [], prev = true, node, s, i, ch;
      while ((node = w.nextNode())) {
        s = node.nodeValue;
        for (i = 0; i < s.length; i++) {
          ch = s.charAt(i);
          if (/\s/.test(ch)) {
            if (prev) continue;
            text += ' '; nodes.push(node); offs.push(i); prev = true;
          } else { text += ch; nodes.push(node); offs.push(i); prev = false; }
        }
      }
      return { text: text, nodes: nodes, offs: offs };
    }
    function countBefore(hay, needle) {
      var k = 0, at = 0;
      while ((at = hay.indexOf(needle, at)) !== -1) { k++; at++; }
      return k;
    }
    function findRange(c) {
      var needle = norm(c.quote);
      if (needle.length < 2) return null;
      var data = scan((c.scopeId && document.getElementById(c.scopeId)) || main);
      var want = c.occ || 0, at = 0, k = 0, idx = -1, first = -1;
      while ((at = data.text.indexOf(needle, at)) !== -1) {
        if (first === -1) first = at;
        if (k === want) { idx = at; break; }
        k++; at++;
      }
      if (idx === -1) idx = first;
      if (idx === -1) return null;
      var end = idx + needle.length - 1;
      if (end >= data.nodes.length) return null;
      var r = document.createRange();
      try {
        r.setStart(data.nodes[idx], data.offs[idx]);
        r.setEnd(data.nodes[end], data.offs[end] + 1);
      } catch (e) { return null; }
      return r;
    }
    function wrapRange(range, id) {
      var rt = range.commonAncestorContainer, list = [], w, t;
      if (rt.nodeType === 3) list.push(rt);
      else {
        w = document.createTreeWalker(rt, NodeFilter.SHOW_TEXT, null, false);
        while ((t = w.nextNode())) { if (range.intersectsNode(t)) list.push(t); }
      }
      var sc = range.startContainer, so = range.startOffset, ec = range.endContainer, eo = range.endOffset;
      var made = [], maths = [];
      list.forEach(function (tn) {
        if (!tn.parentNode || (tn.parentNode.closest && tn.parentNode.closest('textarea, .bn-copy, .bn-del'))) return;
        /* An HTML mark inside a formula breaks its layout: the mark holds the whole <math> instead. */
        var mth = outerMath(tn);
        if (mth) {
          if (maths.indexOf(mth) !== -1) return;
          maths.push(mth);
          var mm = el('mark', 'anno anno-math' + (mth.getAttribute('display') === 'block' ? ' anno-block' : ''));
          mm.setAttribute('data-anno', id);
          mth.parentNode.insertBefore(mm, mth);
          mm.appendChild(mth);
          made.push(mm);
          return;
        }
        var s = (tn === sc) ? so : 0;
        var e = (tn === ec) ? eo : tn.nodeValue.length;
        if (e <= s || !/\S/.test(tn.nodeValue.slice(s, e))) return;
        var node = tn;
        if (s > 0) node = node.splitText(s);
        if (node.nodeValue.length > e - s) node.splitText(e - s);
        var m = el('mark', 'anno');
        m.setAttribute('data-anno', id);
        node.parentNode.insertBefore(m, node);
        m.appendChild(node);
        made.push(m);
      });
      if (made.length) made[0].setAttribute('data-first', '1');
      return made;
    }
    function contextOf(range) {
      var e = elementOf(range.startContainer);
      var sec = e && e.closest ? e.closest('section.entry') : null;
      var head = headingFor(range.startContainer);
      var quote = clip(norm(plain(range)), MAXQ);
      var pre = document.createRange();
      pre.selectNodeContents(sec || main);
      try { pre.setEnd(range.startContainer, range.startOffset); } catch (x) {}
      return {
        kind: 'text', quote: quote,
        scopeId: (sec && sec.id) ? sec.id : '',
        sectionId: (head && head.id) ? head.id : '',
        sectionTitle: headingTitle(head),
        occ: countBefore(norm(plain(pre)), quote)
      };
    }
    /* Text of a range without the struck-through words of the change view, which are not part of the page */
    function plain(range) {
      var f = range.cloneContents();
      [].slice.call(f.querySelectorAll('.bn-del')).forEach(function (d) { d.parentNode.removeChild(d); });
      return f.textContent;
    }

    /* ---------- Element anchors: selector path written against the page source, plus a text snippet ---------- */
    function isWrap(n) { return n.nodeType === 1 && n.hasAttribute('data-bn-wrap'); }
    function isUi(n) { return n.nodeType === 1 && n.hasAttribute('data-bn-ui'); }
    /* A header row that setupPage moved into a new <thead> still counts as the first row of the tbody. */
    function movedHead(t) { return t.tHead && t.tHead.hasAttribute('data-bn-thead') ? t.tHead : null; }
    function kids(p) {
      var out = [], t = p.parentNode;
      if (p.tagName === 'TBODY' && movedHead(t) && t.tBodies[0] === p) out = [].slice.call(t.tHead.rows);
      [].forEach.call(p.children, function (c) {
        if (isUi(c) || c.hasAttribute('data-bn-thead')) return;
        if (isWrap(c)) out.push.apply(out, kids(c)); else out.push(c);
      });
      return out;
    }
    function parentOf(n) {
      var p = n.parentElement;
      if (p && p.hasAttribute('data-bn-thead') && p.parentNode.tBodies[0]) return p.parentNode.tBodies[0];
      while (p && p !== main && isWrap(p)) p = p.parentElement;
      return p;
    }
    function tagOf(n) { return n.tagName.toLowerCase(); }
    function esc(id) { return window.CSS && CSS.escape ? CSS.escape(id) : id; }
    function selectorOf(t) {
      var parts = [], n = t;
      while (n && n !== main) {
        if (n.id && !/^bn-/.test(n.id)) { parts.unshift(tagOf(n) + '#' + esc(n.id)); return parts.join(' > '); }
        var p = parentOf(n);
        if (!p) return '';
        var tag = tagOf(n);
        var sib = kids(p).filter(function (c) { return tagOf(c) === tag; });
        parts.unshift(sib.length > 1 ? tag + ':nth-of-type(' + (sib.indexOf(n) + 1) + ')' : tag);
        n = p;
      }
      parts.unshift('main');
      return parts.join(' > ');
    }
    function resolve(sel) {
      if (!sel) return null;
      var parts = sel.split(' > '), n, i = 1, m;
      if (parts[0] === 'main') n = main;
      else {
        m = /^[a-z0-9]*#(.+)$/i.exec(parts[0]);
        n = m ? document.getElementById(m[1].replace(/\\(.)/g, '$1')) : null;
        if (!n || !main.contains(n)) return null;
      }
      for (; i < parts.length; i++) {
        m = /^([a-z0-9-]+)(?::nth-of-type\((\d+)\))?$/i.exec(parts[i]);
        if (!m) return null;
        var tag = m[1].toLowerCase();
        n = kids(n).filter(function (c) { return tagOf(c) === tag; })[(m[2] ? +m[2] : 1) - 1];
        if (!n) return null;
      }
      return n;
    }
    /* Visible text of an element, a space at every block boundary, without injected controls. */
    function cleanText(n) {
      var out = '', x, w = document.createTreeWalker(n, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
        acceptNode: function (k) {
          return (k.nodeType === 1 && (isUi(k) || /^(STYLE|SCRIPT|TEXTAREA)$/.test(k.tagName) || k.classList.contains('bn-copy'))) ||
            (k !== n && outerMath(k.parentNode)) /* a formula's own text comes from mathText */
            ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
        }
      }, false);
      if (isMath(n)) return mathText(n);
      while ((x = w.nextNode())) {
        if (x.nodeType === 3) out += x.nodeValue;
        else if (isMath(x)) out += x.getAttribute('display') === 'block' ? ' ' + mathText(x) + ' ' : mathText(x);
        else if (x.tagName === 'BR' || !/^inline/.test(getComputedStyle(x).display)) out += ' ';
      }
      return norm(out);
    }
    function textFor(t) {
      var tag = tagOf(t), s;
      if (tag === 'img') return 'image: ' + (t.getAttribute('alt') || (t.getAttribute('src') || '').split('/').pop().slice(0, 60));
      if (tag === 'math') return 'formula: ' + mathText(t);
      if (tag === 'tr') return norm([].map.call(t.cells, cleanText).join(' | '));
      if (tag === 'figure') {
        var cap = t.querySelector('figcaption');
        if (cap) return 'figure: ' + cleanText(cap);
      }
      s = cleanText(t);
      if (!s) {
        var im = t.querySelector('img[alt], svg[aria-label]');
        if (im) s = 'image: ' + (im.getAttribute('alt') || im.getAttribute('aria-label'));
      }
      return s;
    }
    function pickTarget(node) {
      var e = node && (node.nodeType === 1 ? node : node.parentElement);
      if (!e || !main.contains(e)) return null;
      var t = e.closest(PICK);
      return (t && t !== main && main.contains(t)) ? t : null;
    }
    function elementContext(t) {
      var h = headingFor(t);
      return {
        kind: 'el', selector: selectorOf(t), snippet: textFor(t).slice(0, SNIP), tag: tagOf(t),
        sectionId: (h && h.id) ? h.id : '', sectionTitle: headingTitle(h)
      };
    }
    function anchorEl(c) {
      var t = resolve(c.selector), probe = (c.snippet || '').slice(0, 40);
      if (t && textFor(t).slice(0, 40) === probe) return { el: t };
      if (probe) {
        var cands = main.querySelectorAll(c.tag || '*');
        for (var i = 0; i < cands.length; i++) {
          if (!cands[i].closest('[data-bn-ui]') && textFor(cands[i]).slice(0, SNIP) === c.snippet) return { el: cands[i] };
        }
      }
      return t ? { el: t, changed: true } : null;
    }

    /* ---------- Marks, pins and document order ---------- */
    var pins = ui(el('div', 'bn-pins'));
    document.body.appendChild(pins);
    function clearMarks() {
      var ms = main.querySelectorAll('mark.anno'), i, m, p;
      for (i = ms.length - 1; i >= 0; i--) {
        m = ms[i]; p = m.parentNode;
        while (m.firstChild) p.insertBefore(m.firstChild, m);
        p.removeChild(m); p.normalize();
      }
      [].forEach.call(main.querySelectorAll('.bn-pinned'), function (e) { e.classList.remove('bn-pinned', 'active'); });
      pins.textContent = '';
    }
    var ordered = [];
    function renderMarks() {
      clearMarks();
      orphan = {}; anchors = {};
      var nodes = [];
      store.forEach(function (c) {
        var node = null;
        if (c.kind === 'el') {
          var a = anchorEl(c);
          if (a) { anchors[c.id] = a; a.el.classList.add('bn-pinned'); node = a.el; }
        } else {
          var r = findRange(c), made = r ? wrapRange(r, c.id) : [];
          if (made.length) node = made[0];
        }
        if (node) nodes.push({ c: c, n: node }); else orphan[c.id] = true;
      });
      nodes.sort(function (a, b) {
        if (a.n === b.n) return 0;
        var p = a.n.compareDocumentPosition(b.n);
        return (p & 4) || (p & 16) ? -1 : 1;
      });
      ordered = nodes.map(function (x) { return x.c; });
      store.forEach(function (c) { if (orphan[c.id]) ordered.push(c); });
      ordered.forEach(function (c, i) {
        c.num = i + 1;
        if (c.kind === 'el' && anchors[c.id]) {
          var b = el('button', 'bn-pin', String(i + 1));
          b.type = 'button';
          b.title = 'Comment ' + (i + 1);
          b.setAttribute('data-anno', c.id);
          pins.appendChild(b);
          anchors[c.id].pin = b;
        } else {
          [].forEach.call(main.querySelectorAll('mark.anno[data-anno="' + c.id + '"]'), function (m) { m.setAttribute('data-n', i + 1); });
        }
      });
      placePins();
    }
    function placePins() {
      var sx = window.pageXOffset, sy = window.pageYOffset, vw = document.documentElement.clientWidth;
      Object.keys(anchors).forEach(function (id) {
        var a = anchors[id];
        if (!a.pin) return;
        var r = a.el.getBoundingClientRect();
        a.pin.hidden = !(r.width || r.height);
        a.pin.style.left = Math.max(4, Math.min(r.right + sx - 10, sx + vw - 28)) + 'px';
        a.pin.style.top = (r.top + sy - 10) + 'px';
      });
    }
    var placing = false;
    function schedulePins() {
      if (placing) return;
      placing = true;
      requestAnimationFrame(function () { placing = false; placePins(); });
    }
    listen(window, 'resize', schedulePins);
    listen(document, 'scroll', function (e) { if (e.target !== document) schedulePins(); }, true);
    if (window.ResizeObserver) track(new ResizeObserver(schedulePins)).observe(main);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(schedulePins);

    /* ---------- Panel ---------- */
    var trigger = $('bn-comments'), pickBtn = $('bn-pick');
    /* The panel holds the questions and the comments, two sections that fold. The whole aside is one scroll
       container, its title row sticky at the top. overscroll-behavior: contain keeps a scroll that reaches the end
       from chaining to the page, but a browser applies it only to a box that can scroll; with short lists the aside
       could not, and a wheel or a finger over it scrolled the page behind (iPad Safari too). .anno-scroll is
       therefore always 1px taller than the aside, so the aside always scrolls and always contains the gesture. A
       CSS rule rather than a non-passive touchmove or wheel handler: it keeps scrolling on the compositor and
       needs no per-gesture bookkeeping of which edge the list sits at. */
    var drawer = ui(el('aside', 'anno-drawer'));
    drawer.setAttribute('aria-label', 'Questions and comments');
    var panelIn = el('div', 'anno-scroll');
    var head = el('div', 'anno-head');
    var title = el('h2', 'bn-notoc', 'Comments');
    var notesBtn = el('button', 'anno-notes-btn');
    notesBtn.type = 'button';
    notesBtn.title = 'General notes (n)';
    notesBtn.innerHTML = ICON.notes + '<span class="t">General notes</span><span class="dot" aria-hidden="true"></span>';
    var btnClose = el('button', 'bn-btn x');
    btnClose.type = 'button';
    btnClose.setAttribute('aria-label', 'Close the panel');
    btnClose.title = 'Close (c or Esc)';
    btnClose.innerHTML = ICON.close;
    [title, notesBtn, btnClose].forEach(function (n) { head.appendChild(n); });
    /* Sections: Questions (on a page with question cards), then Comments. Each header folds its list; the folded
       state is one setting for every page. */
    var SKEY = 'bn-panel-sections', folded = load(SKEY, {});
    if (!folded || typeof folded !== 'object') folded = {};
    function section(key, label, ul) {
      var wrap = el('section', 'anno-section'), h = el('button', 'anno-sec anno-sec-h'), sum = el('span', 'sum');
      h.type = 'button';
      ul.id = 'bn-panel-' + key;
      h.setAttribute('aria-controls', ul.id);
      h.innerHTML = ICON.fold;
      h.appendChild(document.createTextNode(label));
      h.appendChild(sum);
      function show() {
        var open = !folded[key];
        h.setAttribute('aria-expanded', open ? 'true' : 'false');
        ul.hidden = !open;
      }
      h.addEventListener('click', function () {
        folded = load(SKEY, {}) || {}; // another page may have changed the other section meanwhile
        folded[key] = !folded[key];
        put(SKEY, folded);
        show();
      });
      show();
      wrap.appendChild(h); wrap.appendChild(ul);
      return { wrap: wrap, sum: sum };
    }
    var list = el('ul', 'anno-list');
    var ansList = el('ul', 'anno-list anno-answers');
    var ansSec = section('questions', 'Questions', ansList), comSec = section('comments', 'Comments', list);
    var ansSum = ansSec.sum, comSum = comSec.sum;
    var panelBody = el('div', 'anno-body');
    var staleLine = el('p', 'anno-stale');
    staleLine.hidden = true;
    panelBody.appendChild(ansSec.wrap); panelBody.appendChild(comSec.wrap); panelBody.appendChild(staleLine);
    panelIn.appendChild(head); panelIn.appendChild(panelBody);
    drawer.appendChild(panelIn);
    /* General notes: a textarea shown in a centred dialog (openNotes). While the dialog is closed it waits in a
       hidden holder, so an image upload that ends meanwhile still lands in it. */
    var notesWrap = el('div', 'anno-notes-wrap');
    var notesTa = el('textarea');
    notesTa.id = 'bn-notes';
    notesTa.setAttribute('aria-label', 'General notes');
    notesTa.placeholder = 'Anything not tied to one place in the page';
    notesTa.value = notes;
    var notesInd = el('span', 'vim-mode');
    var notesFoot = el('div', 'anno-foot');
    notesFoot.appendChild(notesInd);
    notesFoot.appendChild(el('span', 'hint', 'Saved as you type \u00b7 Cmd+Enter or Esc closes'));
    notesWrap.appendChild(notesTa); notesWrap.appendChild(notesFoot);
    var notesPark = ui(el('div', 'bn-notes-park'));
    notesPark.hidden = true;
    notesPark.appendChild(notesWrap);
    document.body.appendChild(notesPark);
    var addBtn = ui(el('button', 'anno-add', 'Add comment'));
    addBtn.type = 'button';
    addBtn.hidden = true;
    document.body.appendChild(drawer);
    document.body.appendChild(addBtn);
    var notesVim = vim.attach(notesTa, notesInd);

    /* Pasted images: an image pasted or dropped into a comment box (an option's too), a free-text answer or the
       general notes goes to the server (POST /api/assets), which saves it beside the page as <stem>.assets/<file>
       and answers its absolute path.
       While an image uploads the box is read-only and marked aria-busy, so nothing the reader did not type is
       saved meanwhile; the answer puts ![image](<path>) in place of the selection made at paste time (after the
       character under the cursor in Vim normal mode, which keeps it) in one execCommand edit that one Ctrl+Z
       undoes, and a strip of thumbnails shows under the box. Pastes during an upload keep their own places. A
       failed upload leaves the text as it was and says why. A paste with text stays the browser's; a page opened
       from disk has no server to keep the image, so it only says so. */
    var SHOT_RE = /!\[[^\]]*\]\((?:<([^<>]+)>|([^()\s]+))\)/g, SHOT_MAX = 10 * 1024 * 1024;
    function pasteImages(ta, vimMode) {
      var strip = el('div', 'anno-shots'), shown = null, folded = false, spots = [], waiting = [];
      function show() {
        var paths = [], m;
        SHOT_RE.lastIndex = 0;
        while ((m = SHOT_RE.exec(ta.value))) {
          var p = m[1] || m[2];
          if (/\.assets\/[^\/]+\.(png|jpe?g|gif|webp)$/i.test(p)) paths.push(p);
        }
        if (paths.join('\n') === shown) return;
        shown = paths.join('\n');
        strip.textContent = '';
        paths.forEach(function (p) {
          var img = el('img'), seg = p.split('/');
          img.alt = 'Pasted image ' + seg[seg.length - 1];
          img.title = p;
          img.onerror = function () { img.hidden = true; };
          img.src = seg.slice(-2).map(encodeURIComponent).join('/'); // <stem>.assets/<file>, beside the page
          strip.appendChild(img);
        });
        strip.hidden = folded || !paths.length;
      }
      function lock() {
        ta.readOnly = !!spots.length;
        if (spots.length) ta.setAttribute('aria-busy', 'true'); else ta.removeAttribute('aria-busy');
      }
      /* Puts the image at its spot; the reader's selection and the other uploads' spots move with the edit. */
      function land(spot, path) {
        var i = spots.indexOf(spot);
        if (i < 0) return; // set() rewrote the box meanwhile (Restore, Clear all): the image is dropped
        spots.splice(i, 1);
        if (!ta.isConnected) return; // the box closed (Cancel): the image is dropped
        if (path) {
          var v = ta.value, s = Math.min(spot.s, v.length), e = Math.min(spot.e, v.length);
          var text = (s && !/\s$/.test(v.slice(0, s)) ? '\n' : '') + '![image](' + (/[\s()<>]/.test(path) ? '<' + path + '>' : path) + ')'
            + (/^\n/.test(v.slice(e)) ? '' : '\n');
          var a = ta.selectionStart, b = ta.selectionEnd, d = text.length - (e - s), done = false;
          var moved = function (p) { return p < s ? p : p >= e ? p + d : s + text.length; };
          var was = document.activeElement;
          ta.readOnly = false; // execCommand edits only a writable, focused box
          if (was !== ta) ta.focus({ preventScroll: true }); // the reader is elsewhere: focus it for the edit only
          if (document.activeElement === ta) {
            ta.setSelectionRange(s, e);
            try { done = document.execCommand('insertText', false, text); } catch (x) { done = false; }
          }
          if (was !== ta && document.activeElement === ta) {
            if (was && was !== document.body) was.focus({ preventScroll: true }); else ta.blur();
          }
          if (!done) {
            ta.value = v.slice(0, s) + text + v.slice(e);
            ta.dispatchEvent(new Event('input'));
          }
          ta.setSelectionRange(moved(a), moved(b));
          spots.forEach(function (o) { o.s = moved(o.s); o.e = Math.max(o.s, moved(o.e)); });
          if (ta !== notesTa && ta.scrollHeight > ta.clientHeight) { // a comment box grows to show the long path, up to about twelve lines
            ta.style.height = Math.min(ta.scrollHeight + ta.offsetHeight - ta.clientHeight, 240) + 'px';
          }
        }
        lock();
      }
      function upload(f) {
        if (f.size > SHOT_MAX) { say('Images up to 10 MB.'); return; }
        var normal = vimMode && vimMode() === 'normal';
        var spot = { s: normal ? ta.selectionEnd : ta.selectionStart, e: ta.selectionEnd };
        spots.push(spot);
        lock();
        fetch('/api/assets?page=' + encodeURIComponent(location.pathname), { method: 'POST', body: f })
          .then(function (r) {
            return r.json().catch(function () { return {}; }).then(function (j) {
              if (!r.ok || !j.path) throw new Error(j.error || 'error ' + r.status);
              land(spot, j.path);
            });
          })
          .catch(function (x) {
            if (spots.indexOf(spot) !== -1) land(spot, null);
            say('The image did not upload: ' + x.message + '.');
          })
          .then(function () {
            if (spots.length) return;
            var w = waiting; waiting = [];
            w.forEach(function (cb) { cb(); });
          });
      }
      function take(e, dt) {
        var files = [].filter.call((dt && dt.files) || [], function (f) { return /^image\/(png|jpeg|gif|webp)$/.test(f.type); });
        if (!files.length || (e.type === 'paste' && dt.getData('text/plain'))) return;
        if (e.type === 'drop') e.preventDefault(); // else the browser leaves the page to show the file
        if (!/^https?:$/.test(location.protocol) || !window.TutorSync) { say('Images paste into the server copy of this page only.'); return; }
        e.preventDefault();
        files.forEach(upload);
      }
      ta.addEventListener('paste', function (e) { take(e, e.clipboardData); });
      ta.addEventListener('drop', function (e) { take(e, e.dataTransfer); });
      ta.addEventListener('dragover', function (e) { // a locked box takes a dropped file only when told so
        if (ta.readOnly && e.dataTransfer && [].indexOf.call(e.dataTransfer.types, 'Files') !== -1) e.preventDefault();
      });
      ta.addEventListener('input', show);
      show();
      return {
        strip: strip, show: show,
        fold: function (off) { folded = off; strip.hidden = folded || !strip.firstChild; }, // with a box that folds
        /* Code that rewrites the box (Restore, Clear all, setNotes) goes through here: pending uploads keep their
           stored image but no longer touch the box, which unlocks, and what waited for them is off. */
        set: function (v) { spots = []; waiting = []; lock(); ta.value = v; },
        pending: function () { return spots.length; },
        whenDone: function (cb) { if (spots.length) waiting.push(cb); else cb(); }
      };
    }
    var notesShots = pasteImages(notesTa, notesVim.mode);
    notesWrap.insertBefore(notesShots.strip, notesFoot);

    /* Notes grow with their content up to half the visible height, and never past the room the dialog leaves in
       the visible part of the page (above an on-screen keyboard, where the browser tells it); a height dragged by
       hand becomes the floor. The closed dialog's textarea is left alone. */
    var notesFloor = 0, notesSet = 0, notesDlg = null;
    function markNotes() { notesBtn.classList.toggle('has-notes', !!notes.trim()); }
    markNotes();
    function fitNotes() {
      notesShots.show(); // the notes changed: Clear all, Restore, typing
      markNotes();
      if (!notesDlg) return;
      placeNotes();
      if (notesSet && Math.abs(notesTa.offsetHeight - notesSet) > 1) notesFloor = notesTa.offsetHeight;
      var vv = window.visualViewport, vh = vv ? vv.height : window.innerHeight;
      var wcs = getComputedStyle(notesDlg.wrap), bcs = getComputedStyle(notesDlg.box);
      // the room in the visible part once the dialog's padding, title, foot and Done row have theirs
      var room = notesDlg.wrap.clientHeight - parseFloat(wcs.paddingTop) - parseFloat(wcs.paddingBottom) -
        (notesDlg.box.scrollHeight - notesTa.offsetHeight) - parseFloat(bcs.borderTopWidth) - parseFloat(bcs.borderBottomWidth);
      room = Math.max(48, Math.floor(room));
      notesTa.style.minHeight = '';
      if (parseFloat(getComputedStyle(notesTa).minHeight) > room) notesTa.style.minHeight = room + 'px';
      var max = Math.min(Math.max(notesFloor, Math.round(vh * 0.5)), room);
      notesTa.style.height = 'auto';
      var h = notesTa.scrollHeight + (notesTa.offsetHeight - notesTa.clientHeight);
      notesTa.style.height = Math.min(Math.max(h, notesFloor), max) + 'px';
      notesSet = notesTa.offsetHeight;
    }
    /* The dialog covers the visual viewport, not the layout one: on iOS an on-screen keyboard shrinks only the
       visual viewport and may scroll it down the layout one, so a dialog sized to the layout viewport would put
       Done under the keyboard. Elsewhere both are the same. */
    function placeNotes() {
      var vv = window.visualViewport, s = notesDlg && notesDlg.wrap.style;
      if (!s || !vv) return;
      s.top = vv.offsetTop + 'px'; s.left = vv.offsetLeft + 'px';
      s.width = vv.width + 'px'; s.height = vv.height + 'px';
      s.right = 'auto'; s.bottom = 'auto';
    }
    notesTa.addEventListener('input', function () {
      notes = notesTa.value;
      put(NKEY, notes.trim() ? notes : null);
      fitNotes();
    });
    /* Cmd+Enter saves and closes, from the textarea or Done; Vim's keys on the textarea run first. */
    function notesDone(e) {
      if (!((e.metaKey || e.ctrlKey) && e.key === 'Enter') || e.defaultPrevented) return;
      e.preventDefault();
      notes = notesTa.value;
      put(NKEY, notes.trim() ? notes : null);
      notesVim.normal();
      closeNotes();
      say(notes.trim() && ls && !unsaved[NKEY] ? 'Notes saved.' : '');
    }
    notesTa.addEventListener('keydown', notesDone);
    listen(window, 'resize', fitNotes);

    /* The general notes dialog: centred like the Clear all confirmation (.bn-modal), but with its own keys, since
       dialog() takes every key in the capture phase and the textarea needs its Vim keys. Esc (a bare one, after Vim
       leaves insert mode), Cmd+Enter, Done and a click on the backdrop close it; the focus goes back where it was. */
    function openNotes() {
      if (notesDlg) { modal = notesDlg; return notesCursor(); }
      if (modal) modal.close();
      var prev = document.activeElement;
      var wrap = ui(el('div', 'bn-modal bn-notes-modal'));
      var box = el('div', 'bn-dialog bn-dialog-notes');
      box.setAttribute('role', 'dialog');
      box.setAttribute('aria-modal', 'true');
      box.setAttribute('aria-labelledby', 'bn-notes-t');
      var h = el('h2', 'bn-notoc bn-dialog-t', 'General notes');
      h.id = 'bn-notes-t';
      var row = el('div', 'bn-dialog-row'), done = el('button', 'anno-btn primary', 'Done');
      done.type = 'button';
      done.addEventListener('click', closeNotes);
      row.appendChild(done);
      box.appendChild(h); box.appendChild(notesWrap); box.appendChild(row);
      wrap.appendChild(box);
      box.addEventListener('keydown', function (e) {
        // No bare page key runs while the dialog is open; Cmd+K (the palette opens over it) and the Mod chord of a
        // command that can run (Cmd+Shift+X) go through. Vim's own keys ran on the textarea first.
        if (!palKey(e) && !modCommand(e)) e.stopPropagation();
        if (e.key === 'Escape' && !e.isComposing) { e.preventDefault(); closeNotes(); }
        else if (e.key === 'Tab' && (e.target === done) !== e.shiftKey) { e.preventDefault(); (e.shiftKey ? done : notesTa).focus(); }
        else if (e.target !== notesTa) notesDone(e);
      });
      function onFocus(e) { if (!pal && !box.contains(e.target)) notesTa.focus({ preventScroll: true }); }
      wrap.addEventListener('mousedown', function (e) { if (e.target === wrap) e.preventDefault(); });
      wrap.addEventListener('click', function (e) { if (e.target === wrap) closeNotes(); });
      document.addEventListener('focusin', onFocus, true);
      var vv = window.visualViewport;
      if (vv) { vv.addEventListener('resize', fitNotes); vv.addEventListener('scroll', fitNotes); }
      document.body.appendChild(wrap);
      notesDlg = modal = {
        box: box, wrap: wrap, buttons: [done], under: true,
        close: function () {
          document.removeEventListener('focusin', onFocus, true);
          if (vv) { vv.removeEventListener('resize', fitNotes); vv.removeEventListener('scroll', fitNotes); }
          notesPark.appendChild(notesWrap);
          if (wrap.parentNode) wrap.parentNode.removeChild(wrap);
          notesDlg = null;
          if (modal && modal.wrap === wrap) modal = null;
          if (prev && prev !== document.body && prev.focus && document.contains(prev)) prev.focus({ preventScroll: true });
          else if (document.activeElement === notesTa) notesTa.blur();
        }
      };
      notesCursor();
    }
    function notesCursor() {
      notesVim.reset();
      fitNotes();
      notesTa.focus({ preventScroll: true });
      var n = notesTa.value.length;
      notesTa.setSelectionRange(n, n);
      notesTa.scrollTop = notesTa.scrollHeight;
    }
    function closeNotes() { if (notesDlg) notesDlg.close(); }
    notesBtn.addEventListener('click', function () { openNotes(); });
    $('bn-open-notes').addEventListener('click', function () { openNotes(); });

    /* Vim keys: one setting in localStorage, shown by the More menu item. */
    var vimTop = $('bn-vim');
    function showVim() {
      vimTop.setAttribute('aria-checked', vimOn ? 'true' : 'false');
      vimTop.title = 'Vim keys in comment boxes, answers and general notes: ' + (vimOn ? 'on' : 'off');
    }
    function setVim(on) {
      vimOn = !!on;
      put(VKEY, vimOn);
      showVim();
      notesVim.reset();
      if (popVim) popVim.reset();
      qVims.forEach(function (v) { v.reset(); });
      page.cursor.sync();
      publish();
    }
    vimTop.addEventListener('click', function () { setVim(!vimOn); });
    showVim();

    /* Messages show as a toast under the bar (and under the send line), left of the open panel where there is room. */
    var toast = ui(el('div', 'bn-toast'));
    toast.setAttribute('role', 'status');
    toast.hidden = true;
    /* The notices stack in one column under the bar, so none covers another. */
    var notices = ui(el('div', 'bn-notices'));
    unsavedBox = el('div', 'bn-unsaved', 'This browser cannot save what you type: its storage is full or blocked. Export before you leave the page.');
    unsavedBox.setAttribute('role', 'alert');
    notices.appendChild(unsavedBox);
    notices.appendChild(toast);
    document.body.appendChild(notices);
    showUnsaved();
    function say(msg, ms) {
      if (!msg) { toast.hidden = true; return; }
      toast.textContent = msg;
      toast.hidden = false;
      setTimeout(function () { if (toast.textContent === msg) toast.hidden = true; }, ms || 3000);
    }
    setupProgress(main, say);
    function answeredCount() {
      return questions.filter(function (q) { return isAnswered(answers[q.id]); }).length;
    }
    /* A saved answer is anything Clear all would delete: a choice, a text, a note, an own option or a comment on an
       option. */
    function hasContent(a) {
      return !!(isAnswered(a) || (a && ((a.note && a.note.trim()) || (a.otherNote && a.otherNote.trim()) || (a.added && a.added.length) || optNoteKeys(a).length)));
    }
    function filledKeys(o) {
      return o && typeof o === 'object' ? Object.keys(o).filter(function (v) { return String(o[v] || '').trim(); }) : [];
    }
    function optNoteKeys(a) { return filledKeys(a && a.optNotes); }
    function onPage(id) { return questions.some(function (q) { return q.id === id; }); }
    function savedAnswers() { return Object.keys(answers).filter(function (id) { return hasContent(answers[id]); }); }
    function renderAnswers() {
      ansList.textContent = '';
      var stale = savedAnswers().filter(function (id) { return !onPage(id); }).length;
      ansSec.wrap.hidden = !questions.length;
      // Saved answers to questions no longer on the page: a line in the Questions list, or under the Comments
      // on a page without question cards, so Clear all's count of answers never comes as a surprise.
      staleLine.hidden = !!questions.length || !stale;
      staleLine.textContent = stale ? staleText(stale) : '';
      ansSum.textContent = questions.length ? answeredCount() + '/' + questions.length : '';
      questions.forEach(function (q) {
        var a = answers[q.id], li;
        if (!hasContent(a)) {
          li = el('li', 'anno-open');
          li.appendChild(el('span', 'meta', 'Question ' + q.num + ', open'));
          li.appendChild(el('span', 'q', clip(q.text, 80)));
        } else {
          var full = isAnswered(a);
          li = el('li', 'anno-ans' + (full ? '' : ' partial'));
          li.appendChild(el('span', 'meta', 'Question ' + q.num + (secLabel(q.section) ? ' \u00b7 ' + clip(q.section, 44) : '') + (full ? '' : ' \u00b7 no choice yet')));
          li.appendChild(el('p', 'quote', clip(q.text, 140)));
          if (q.type === 'text') { if (a.text && a.text.trim()) li.appendChild(el('p', 'body', a.text.trim())); }
          else (a.choice || []).forEach(function (v) { li.appendChild(el('p', 'choice', q.plain(v))); });
          if (q.type !== 'text' && a.other && a.other.trim()) li.appendChild(el('p', 'choice', 'Other: ' + norm(a.other)));
          if (q.type !== 'text' && a.note && a.note.trim()) li.appendChild(el('p', 'body note', a.note.trim()));
          if (q.type !== 'text') q.inOrder(optNoteKeys(a)).forEach(function (v) {
            li.appendChild(el('p', 'body note', 'On ' + q.plain(v) + ': ' + norm(a.optNotes[v])));
          });
          if (a.otherNote && a.otherNote.trim()) li.appendChild(el('p', 'body note', 'On Other: ' + norm(a.otherNote)));
        }
        li.setAttribute('data-q', q.id);
        li.title = 'Show question ' + q.num + ' in the page';
        ansList.appendChild(li);
      });
      if (stale && questions.length) ansList.appendChild(el('li', 'anno-empty', staleText(stale)));
    }
    function staleText(n) {
      return n + (n === 1 ? ' saved answer belongs to a question' : ' saved answers belong to questions') + ' no longer on the page.';
    }
    function renderPanel() {
      var qWrap = $('bn-q-wrap');
      if (qWrap) { qWrap.hidden = !questions.length; $('bn-q-n').textContent = answeredCount() + '/' + questions.length; }
      trigger.classList.toggle('has-q', !!questions.length);
      trigger.setAttribute('aria-label', store.length + ' comments' + (questions.length ? ', ' + answeredCount() + ' of ' + questions.length + ' questions answered' : ''));
      comSum.textContent = String(store.length);
      renderAnswers();
      list.textContent = '';
      if (!ordered.length) {
        list.appendChild(el('li', 'anno-empty', 'Select text and choose Add comment (Cmd+Shift+M), press Highlight and drag over text, or press Pick (Cmd+Shift+E) and click an element.'));
        return;
      }
      ordered.forEach(function (c) {
        var bad = orphan[c.id] ? ' \u00b7 not found' : (anchors[c.id] && anchors[c.id].changed ? ' \u00b7 text changed' : '');
        var li = el('li', orphan[c.id] ? 'orphan' : null);
        li.setAttribute('data-anno', c.id);
        li.appendChild(el('span', 'meta', c.num + (secLabel(c.sectionTitle) ? ' \u00b7 ' + clip(c.sectionTitle, 60) : '') + (c.kind === 'el' ? ' \u00b7 ' + (c.tag || 'element') : '') + bad));
        li.appendChild(el('p', 'quote', clip(norm(c.kind === 'el' ? c.snippet : c.quote), 140)));
        li.appendChild(el('p', 'body', c.body || ''));
        list.appendChild(li);
      });
    }
    function refresh() { renderMarks(); renderPanel(); }
    function openDrawer(open) {
      if (open === undefined) open = !drawer.classList.contains('open');
      drawer.classList.toggle('open', open);
      trigger.setAttribute('aria-pressed', open ? 'true' : 'false');
    }
    trigger.addEventListener('click', function () { openDrawer(); });
    btnClose.addEventListener('click', function () { openDrawer(false); });
    function togglePanel() {
      var open = !drawer.classList.contains('open');
      if (!open && drawer.contains(document.activeElement)) document.activeElement.blur();
      openDrawer(open);
    }
    function unpick(fn) { return function () { if (picking) setPick(false); fn(); }; }
    command({ id: 'notes', leader: 'n', name: 'General notes', keys: ['n'], order: 10, help: 'Open the general notes in a dialog, with the cursor at the end',
              when: reviewable, run: unpick(openNotes) });
    command({ id: 'panel', leader: 'c', name: 'Comments panel', keys: ['c'], order: 20, help: 'Open or close the panel',
              when: reviewable, run: unpick(togglePanel) });
    command({ id: 'keys', leader: '?', name: 'Keyboard shortcuts', keys: ['?'], order: 40, help: 'This list', run: unpick(showKeys) });
    command({ id: 'comment.selection', name: 'Comment on the selection', keys: ['Mod+Shift+M'], repeat: true, order: 50,
              when: function () { return reviewable() && !notesDlg && !!liveRange(); }, help: 'Comment on the selected text',
              run: function () { startText(liveRange()); } });
    command({ id: 'pick', leader: 'p', name: 'Pick an element', keys: ['Mod+Shift+E'], repeat: true, order: 60,
              help: 'Pick an element; <kbd>\u2191</kbd> <kbd>\u2193</kbd> widen or narrow, <kbd>Enter</kbd> comments',
              when: function () { return reviewable() && !notesDlg; }, run: function () { setPick(!picking); } });
    command({ id: 'highlight', leader: 'i', name: 'Highlight mode', repeat: true, order: 65,
              help: 'Drag over text with the pen or the mouse to comment on it; the mode ends with that highlight, or with Esc',
              when: reviewable, run: function () { setHighlight(!highlighting); } });
    command({ id: 'export', leader: 'e', name: 'Export Markdown', keys: ['Mod+Shift+X'], order: 70, when: reviewable,
              help: 'Export comments, answers and notes as Markdown to the clipboard', run: function () { exportMd(); } });
    /* Cmd+Enter acts in the comment box, the general notes and an answer box; Esc everywhere, as its handlers decide. */
    function doneBox() {
      var a = document.activeElement;
      return !!a && ((pop && pop.contains(a) && a.tagName === 'TEXTAREA') || a === notesTa || qBoxes.indexOf(a) !== -1);
    }
    command({ id: 'comment.save', name: 'Save the comment', keys: ['Mod+Enter', 'Ctrl+S'], local: true, order: 80,
              when: doneBox, help: 'Save a comment, or leave the general notes or an answer box',
              keyHelp: { 'Ctrl+S': 'Save a comment' }, run: function () { press('Enter', true); } });
    /* Esc has something to close: a dialog, pick mode, the focused search, a comment box, the panel, the outline,
       the figure viewer, a change note or the More menu. */
    function escapable() { return picking || highlighting || escOther(); }
    /* Something besides the modes that Esc closes first. */
    function escOther() {
      var lb = $('bn-lightbox');
      return !!modal || document.activeElement === $('bn-q') || !!pop || !addBtn.hidden || doneBox() ||
        drawer.classList.contains('open') || document.body.classList.contains('bn-toc-open') || !!page.cursor.mode() ||
        (!!lb && !lb.hidden) || !!document.querySelector('.bn-chg-pop') || !$('bn-menu').hidden;
    }
    command({ id: 'close', name: 'Close', keys: ['Esc'], local: true, order: 110, when: escapable,
              help: 'Leave pick or highlight mode, the search, a comment box or the panel; close the outline, a figure, a change note or the More menu',
              run: function () { press('Escape'); } });
    /* Send sits in the More menu, offered while not busy; Start a new agent only while the status line under the bar
       shows its button. */
    function sendState() { return sender ? sender.state() : null; }
    function canSend() { var s = sendState(); return !!s && !s.busy; }
    function canAgain() { var s = sendState(); return !!s && !s.busy && !!s.offer && shown(sendBoxNew); }
    command({ id: 'send', leader: 's', name: 'Send to agent', when: canSend,
              help: 'Send comments, answers and notes to the agent session that wrote this page',
              run: function () { sendGone = null; sender.send(); } });
    command({ id: 'send.again', leader: 'a', name: 'Start a new agent', when: canAgain,
              help: 'Start a new agent for this page when no live session holds it',
              run: function () { sendGone = null; sender.again(); } });
    command({ id: 'download', leader: 'w', name: 'Download Markdown', help: 'Download comments, answers and notes as a Markdown file',
              when: reviewable, run: function () { downloadMd(); } });
    command({ id: 'clear', leader: 'x', name: 'Clear all', help: 'Delete all comments, answers and notes on this page',
              when: reviewable, run: askClear });
    command({ id: 'restore', leader: 'u', name: 'Restore cleared round', when: function () { return !!prevArchive(); }, run: restorePrev });
    command({ id: 'vim', leader: 'v', name: 'Vim keys', help: 'Turn Vim keys in the text boxes on or off', run: function () { setVim(!vimOn); } });

    /* The page cursor's keys on comments, with Vim keys while nothing else has the keyboard: v and V select from
       the cursor (setupCursor), c comments on that selection as on a mouse selection, Enter acts on what the
       cursor is on, and the cursor reads the two-key ones (]c, dd). */
    function free() {
      var a = document.activeElement, lb = $('bn-lightbox');
      return vimKeys() && !modal && !picking && !pop && (!lb || lb.hidden) &&
        (!a || a === document.body || a === document.documentElement || (main.contains(a) && !editable(a)));
    }
    function under(sel) {
      var r = page.cursor.range(), t = r && r.startContainer.parentElement.closest(sel);
      return t && main.contains(t) ? t : null;
    }
    function onComment() { var m = under('mark.anno'); return m && byId(m.getAttribute('data-anno')); }
    function firstText(n) { return document.createTreeWalker(n, NodeFilter.SHOW_TEXT).nextNode(); }
    /* The commented passage whose start is the nearest after the cursor (d 1) or before it (d -1) */
    function passage(d) {
      var r = page.cursor.range(), seen = {}, hit = null;
      if (!r) return null;
      [].some.call(main.querySelectorAll('mark.anno'), function (m) {
        var id = m.getAttribute('data-anno'), t = firstText(m);
        if (seen[id] || !t || !byId(id)) return false;
        seen[id] = true;
        var at = r.comparePoint(t, 0);
        if (at < 0 && d < 0) hit = m;
        if (at > 0 && d > 0) { hit = m; return true; }
        return at > 0;
      });
      return hit;
    }
    function toPassage(d) {
      var m = passage(d);
      if (m) bring(m, firstText(m));
    }
    /* Opens the details and folded sections that hide m and puts the cursor at the start of n */
    function bring(m, n) {
      var det = m.closest('details');
      while (det) { det.open = true; det = det.parentNode.closest ? det.parentNode.closest('details') : null; }
      page.reveal(m);
      page.cursor.place(n, 0);
    }
    function openUnder() {
      var t = under('mark.anno, a[href], figure.fig');
      if (!t) return null;
      if (t.matches('mark.anno')) return byId(t.getAttribute('data-anno')) ? t : null;
      if (t.matches('a')) return t;
      return t.querySelector(':scope > img, :scope > svg, :scope > .fig-body');
    }
    function visual() { return free() && !!page.cursor.mode(); }
    function normal() { return free() && !page.cursor.mode(); }
    command({ id: 'visual', vim: true, name: 'Select by character', keys: ['v'], order: 120,
              help: 'Select from the cursor; the cursor keys extend it, <kbd>Esc</kbd> or <kbd>v</kbd> leaves',
              when: function () { return free() && !!page.cursor.range(); }, run: function () { page.cursor.visual('v'); } });
    command({ id: 'visual.block', vim: true, name: 'Select by block', keys: ['V'], order: 121,
              help: 'Select whole paragraphs, list items or rows from the cursor',
              when: function () { return free() && !!page.cursor.range(); }, run: function () { page.cursor.visual('V'); } });
    /* palette: false, as the palette lists Comment on the selection (comment.selection) for any selection */
    command({ id: 'visual.comment', vim: true, palette: false, name: 'Comment on the selection', keys: ['c', 'Enter'],
              order: 122,
              help: 'In a selection made with <kbd>v</kbd> or <kbd>V</kbd>: comment on it',
              when: function () { return reviewable() && visual() && !!liveRange(); },
              run: function () { startText(liveRange()); } });
    command({ id: 'visual.copy', vim: true, name: 'Copy the selection', keys: ['y'], order: 123,
              help: 'In a selection made with <kbd>v</kbd> or <kbd>V</kbd>: copy it', when: visual,
              run: function () {
                var sel = window.getSelection(), s = sel.toString(), r = sel.getRangeAt(0);
                page.cursor.leave();
                page.cursor.place(r.startContainer, r.startOffset); /* as in Vim, the cursor goes to the start */
                copyText(s, function (ok) { say(ok ? 'Copied the selection' : 'Could not copy the selection'); });
              } });
    command({ id: 'comment.next', vim: true, name: 'Next comment', keys: [']c'], order: 124, row: 'Next or previous comment',
              when: function () { return free() && !!passage(1); }, run: function () { toPassage(1); } });
    command({ id: 'comment.prev', vim: true, name: 'Previous comment', keys: ['[c'], order: 125, row: 'Next or previous comment',
              when: function () { return free() && !!passage(-1); }, run: function () { toPassage(-1); } });
    command({ id: 'cursor.open', vim: true, name: 'Open what the cursor is on', keys: ['Enter'], order: 126,
              help: 'On a comment: edit it; on a link: follow it; on a figure: enlarge it',
              when: function () { return normal() && !!openUnder(); },
              run: function () {
                var t = openUnder();
                if (t.matches('mark.anno')) openEditor(byId(t.getAttribute('data-anno')), null, t.getBoundingClientRect());
                else t.click();
              } });
    command({ id: 'comment.delete', vim: true, name: 'Delete the comment', keys: ['dd'], order: 127,
              help: 'Delete the comment the cursor is on', when: function () { return normal() && !!onComment(); },
              run: function () { deleteComment(onComment()); } });
    command({ id: 'comment.undo', vim: true, name: 'Undo the delete', keys: ['u'], order: 128,
              help: 'Bring back the last deleted comment', when: function () { return normal() && !!undone; }, run: undoDelete });
    /* Sections: [[ ]] go to the outline heading before or after the cursor, a folded one too but none its fold hides;
       za folds the cursor's innermost section as its chevron does, zM and zR fold or open them all. A fold that hides
       the cursor takes it to the heading of the outermost folded section that holds it. */
    /* Of the elements els, in page order, the first that starts after the cursor (d 1) or the last before it that
       does not hold it (d -1) */
    function nearest(els, d) {
      var r = page.cursor.range(), hit = null;
      if (!r) return null;
      els.some(function (h) {
        if (h.contains(r.startContainer)) return false;
        var after = r.comparePoint(h, 0) > 0;
        if (!after && d < 0) hit = h;
        if (after && d > 0) { hit = h; return true; }
        return after;
      });
      return hit;
    }
    function heading(d) { return nearest(page.heads.filter(function (h) { return h.getClientRects().length > 0; }), d); }
    function holds(f, n) { return f.items.some(function (it) { return it.contains(n); }); }
    function foldHere() {
      var r = page.cursor.range(), hit = null;
      if (r) page.folds.forEach(function (f) { if (f.h.contains(r.startContainer) || holds(f, r.startContainer)) hit = f; });
      return hit;
    }
    function folding(act) {
      return function () {
        var r = page.cursor.range(), n = r && r.startContainer;
        act();
        var f = n && page.folds.filter(function (g) { return g.shut && holds(g, n); })[0];
        if (f) page.cursor.place(f.h, 0);
      };
    }
    command({ id: 'section.next', vim: true, name: 'Next section', keys: [']]'], order: 129, row: 'Next or previous section',
              when: function () { return normal() && !!heading(1); }, run: function () { page.cursor.place(heading(1), 0); } });
    command({ id: 'section.prev', vim: true, name: 'Previous section', keys: ['[['], order: 130, row: 'Next or previous section',
              when: function () { return normal() && !!heading(-1); }, run: function () { page.cursor.place(heading(-1), 0); } });
    command({ id: 'fold.toggle', vim: true, name: 'Fold or open the section', keys: ['za'], order: 131,
              help: 'Collapse or expand the section the cursor is in, as its chevron does',
              when: function () { return normal() && !!foldHere(); }, run: folding(function () { foldHere().b.click(); }) });
    command({ id: 'fold.all', vim: true, name: 'Fold every section', keys: ['zM'], order: 132, row: 'Collapse or expand every section',
              when: function () { return normal() && page.folds.length > 0; }, run: folding(page.fold.collapseAll) });
    command({ id: 'unfold.all', vim: true, name: 'Open every section', keys: ['zR'], order: 133, row: 'Collapse or expand every section',
              when: function () { return normal() && page.folds.length > 0; }, run: page.fold.expandAll });
    /* Question cards: [q ]q go to the card before or after the cursor, i or Enter on one focuses its first option
       or its answer box. A focused option (its radio or checkbox, its Comment or Remove button) then has the keys
       below, read by the card's keydown (Questions); Esc gives the keys back to the page cursor, on the card. */
    function card(d) { return nearest(questions.map(function (q) { return q.box; }), d); }
    function toCard(d) { var b = card(d); if (b) bring(b, firstText(b.querySelector('.q-text') || b)); }
    function cardUnder() { var b = under('.question'); return questions.filter(function (q) { return q.box === b; })[0]; }
    function onCard() {
      var lb = $('bn-lightbox');
      return vimKeys() && !modal && !picking && !pop && (!lb || lb.hidden) && !!cardOf(document.activeElement);
    }
    function cardRun(k) { return function () { var a = document.activeElement; cardOf(a).key(a, k); }; }
    command({ id: 'question.next', vim: true, name: 'Next question', keys: [']q'], order: 134, row: 'Next or previous question card',
              when: function () { return normal() && !!card(1); }, run: function () { toCard(1); } });
    command({ id: 'question.prev', vim: true, name: 'Previous question', keys: ['[q'], order: 135, row: 'Next or previous question card',
              when: function () { return normal() && !!card(-1); }, run: function () { toCard(-1); } });
    command({ id: 'question.enter', vim: true, name: 'Answer the question', keys: ['i', 'Enter'], order: 136,
              help: 'On a question card: focus its first option or its answer box',
              when: function () { return normal() && !!cardUnder(); }, run: function () { cardUnder().enter(); } });
    command({ id: 'question.down', vim: true, local: true, name: 'Next option', keys: ['j'], order: 137,
              row: 'In a card: next or previous option', when: onCard, run: cardRun('j') });
    command({ id: 'question.up', vim: true, local: true, name: 'Previous option', keys: ['k'], order: 138,
              row: 'In a card: next or previous option', when: onCard, run: cardRun('k') });
    command({ id: 'question.choose', vim: true, local: true, name: 'Choose the option', keys: ['Space'], order: 139,
              help: 'In a card: choose the option (a checkbox toggles)', when: onCard, run: cardRun('Space') });
    command({ id: 'question.other', vim: true, local: true, name: 'Type your own option', keys: ['i'], order: 140,
              help: 'In a card: type your own option in Other', when: onCard, run: cardRun('i') });
    command({ id: 'question.comment', vim: true, local: true, name: 'Comment on the option', keys: ['gc'], order: 141,
              help: 'In a card: open the comment on the option', when: onCard, run: cardRun('gc') });
    command({ id: 'question.leave', vim: true, local: true, name: 'Leave the card', keys: ['Esc'], order: 142,
              help: 'In a card: give the keys back to the page cursor', when: onCard, run: cardRun('Escape') });
    /* Items (data-item-id): the Read button of the item the cursor is in, or without Vim keys the focus. The cursor
       goes to the title line, since the text it was in may fold away. */
    function itemUnder(read) {
      var a = document.activeElement, n = !hasItems() ? null : vimKeys() ? normal() && under('[data-item-id]') : a && a.closest('main [data-item-id]');
      return n && itemList.filter(function (it) {
        var s = itemState[it.id] && itemState[it.id].s;
        return it.el.contains(n) && s !== 'archived' && (s === 'read') === read;
      })[0];
    }
    function toggleRead(read) {
      return function () {
        var it = itemUnder(read);
        it.read.click();
        if (vimKeys()) page.cursor.place(firstText(it.title), 0);
      };
    }
    command({ id: 'item.read', leader: 'mr', name: 'Mark as read', offered: hasItems,
              help: 'Mark the item the cursor is in as read, which folds it to its title, or as unread',
              when: function () { return !!itemUnder(false); }, run: toggleRead(false) });
    command({ id: 'item.unread', leader: 'mr', name: 'Mark as unread', offered: function () { return false; },
              help: 'Mark the item the cursor is in as unread, which opens it again',
              when: function () { return !!itemUnder(true); }, run: toggleRead(true) });
    vimKeys = function () { return vimOn; };
    page.cursor.sync();
    function showKeys() {
      if (modal) return null;
      var dl = el('dl', 'bn-keys');
      var rowDt = {};
      /* Alt+click on a section chevron is a gesture on the page, not a command: its row sits among the commands'. */
      var alt = { order: 85, keys: '<kbd>Alt</kbd> click', help: 'On a section chevron: collapse or expand every section at that level' };
      function row(keys, help, into) {
        var dt = el('dt'), dd = el('dd');
        dt.innerHTML = keys; dd.innerHTML = help;
        (into || dl).appendChild(dt); (into || dl).appendChild(dd);
        return dt;
      }
      commands.forEach(function (c) {
        if (!c.keys.length) return;
        if (alt && c.order > alt.order) { row(alt.keys, alt.help); alt = null; }
        var own = c.keyHelp || {}, bare = bareKeys(c), keys = bare.filter(function (k) { return !own[k]; });
        if (c.row && rowDt[c.row]) rowDt[c.row].innerHTML += ' ' + keysHtml(keys);
        else if (keys.length) {
          var dt = row(keysHtml(keys), c.row || c.help || c.name);
          if (c.row) rowDt[c.row] = dt;
        }
        bare.forEach(function (k) { if (own[k]) row(keysHtml([k]), own[k]); });
      });
      var body = [dl, 'The single keys work while no text box has focus; Ctrl stands in for Cmd outside macOS. ' +
                      'Cmd K (or : with Vim keys) opens the command palette.'];
      if (vimKeys()) {
        /* Leader keys, in their own list so the rows above stay the commands' keys; a hint shows them after Space. */
        var ld = el('dl', 'bn-keys-lead');
        /* every leader, also one the page's state disables now, but not one the page never offers (offered(), as home from disk) */
        commands.forEach(function (c) { if (c.leader && (!c.offered || c.offered())) row(leaderHtml(c.leader), c.help || c.name, ld); });
        body.push('With Vim keys, Space and a key run a command while no text box has focus:', ld);
        /* The page cursor's motions (setupCursor) */
        var mv = el('dl', 'bn-keys-lead');
        [['h l', 'Left or right a character'], ['j k', 'Down or up a line'],
         ['w b e', 'Next word, back a word, end of the word'], ['0 ^ $', 'Start or end of the line'],
         ['{ }', 'Previous or next paragraph, list item, heading or table row'], ['gg G', 'Top or bottom of the page'],
         ['n N', 'Next or previous search match from the cursor']].forEach(function (m) {
          row(m[0].split(' ').map(function (k) { return '<kbd>' + k + '</kbd>'; }).join(' '), m[1], mv);
        });
        row(keysHtml(['Ctrl+d']), 'Down half a page', mv);
        row(keysHtml(['Ctrl+u']), 'Up half a page', mv);
        row(keysHtml(['Ctrl+f']), 'Down a page', mv);
        body.push('A cursor sits in the text; a click puts it there, a number first repeats a key (3 j), and these keys move it:', mv);
      }
      return dialog({
        title: 'Keyboard shortcuts', cls: 'bn-dialog-keys', toggleKey: '?',
        body: body,
        buttons: [{ label: 'Close', cls: 'primary' }]
      });
    }

    function anchorNode(c) {
      if (c.kind === 'el') return anchors[c.id] ? anchors[c.id].el : null;
      return main.querySelector('mark.anno[data-anno="' + c.id + '"]');
    }
    function openFor(c) {
      var n = anchorNode(c);
      if (n) {
        page.reveal(n);
        var r = n.getBoundingClientRect();
        if (r.top < page.barH() || r.top > window.innerHeight - 120) n.scrollIntoView({ block: 'center' });
        openEditor(c, null, n.getBoundingClientRect());
      }
      else openEditor(c, null, null);
    }
    list.addEventListener('click', function (e) {
      var li = e.target.closest('li[data-anno]');
      var c = li && byId(li.getAttribute('data-anno'));
      if (c) openFor(c);
    });
    /* An answer card scrolls to its question and flashes it. */
    function showQuestion(q) {
      page.reveal(q.box);
      q.box.scrollIntoView({ block: 'center' });
      q.box.classList.remove('bn-flash');
      void q.box.offsetWidth; /* restart the animation */
      q.box.classList.add('bn-flash');
      clearTimeout(q.flashT);
      q.flashT = setTimeout(function () { q.box.classList.remove('bn-flash'); }, 1800);
    }
    ansList.addEventListener('click', function (e) {
      var li = e.target.closest('li[data-q]'), id = li && li.getAttribute('data-q');
      var q = id && questions.filter(function (x) { return x.id === id; })[0];
      if (q) showQuestion(q);
    });
    pins.addEventListener('click', function (e) {
      var b = e.target.closest('.bn-pin');
      var c = b && byId(b.getAttribute('data-anno'));
      if (c) openFor(c);
    });

    /* ---------- Export ---------- */
    function lines(s) {
      return String(s || '').split('\n').map(function (l) { return l.replace(/\s+$/, ''); })
        .join('\n').replace(/\n{3,}/g, '\n\n').trim();
    }
    function markdown() {
      var out = [];
      var n = store.length, nq = questions.length;
      out.push('# Comments on ' + (norm(document.title) || base));
      out.push('');
      out.push('File: `' + filePath + '`');
      var sessions = document.querySelector('meta[name="tidemark-session"], meta[name="agent-pages-session"]');
      sessions = sessions ? (sessions.getAttribute('content') || '').trim().split(/\s+/).filter(Boolean) : [];
      if (sessions.length) out.push('Written in agent session' + (sessions.length > 1 ? 's' : '') + ': ' +
        sessions.map(function (s) { return '`' + s + '`'; }).join(', ') + '.');
      out.push(n + (n === 1 ? ' comment' : ' comments') + (nq ? ', ' + answeredCount() + ' of ' + nq + ' questions answered' : '') + '.');
      var open = questions.filter(function (q) { return !isAnswered(answers[q.id]); });
      if (open.length) out.push('Not answered: ' + open.map(function (q) { return '`' + q.id + '`'; }).join(', ') + '.');
      out.push('');
      if (notes.trim()) {
        out.push('## General notes', '', lines(notes), '');
      }
      ordered.forEach(function (c) {
        out.push('## Comment ' + c.num + (secLabel(c.sectionTitle) ? ', ' + c.sectionTitle : ''), '');
        out.push('> ' + clip(norm(c.kind === 'el' ? c.snippet : c.quote), 300));
        if (c.kind === 'el') out.push('', 'Element: `' + c.selector + '`');
        else {
          /* the quote of a formula runs its tokens together: the formula follows as linear text */
          [].forEach.call(main.querySelectorAll('mark.anno[data-anno="' + c.id + '"] > math'), function (m) {
            out.push('', 'Formula: `' + mathText(m) + '`');
          });
        }
        if (orphan[c.id]) out.push('', '(Anchor not found on the current page.)');
        else if (anchors[c.id] && anchors[c.id].changed) out.push('', '(Element text changed since the comment.)');
        out.push('', lines(c.body), '');
      });
      /* A card with nothing saved takes no section: the header's Not answered line names it. */
      questions.filter(function (q) { return hasContent(answers[q.id]); }).forEach(function (q) {
        var a = answers[q.id];
        out.push('## Answer ' + q.id + (secLabel(q.section) ? ', ' + q.section : ''), '', '> ' + q.text, '');
        if (q.type === 'text') { if (a.text && a.text.trim()) out.push(lines(a.text), ''); }
        else if (!isAnswered(a)) { /* comments or own options alone: the lines below say it all */ }
        else if (q.type === 'multi') {
          out.push('Selected:');
          (a.choice || []).forEach(function (v) { out.push('- ' + q.label(v)); });
          if (a.other && a.other.trim()) out.push('- Other: ' + norm(a.other));
        } else out.push('Selected: ' + (a.choice && a.choice.length ? q.label(a.choice[0]) : 'Other: ' + norm(a.other)));
        if (isAnswered(a) && q.type !== 'text') out.push('');
        if (q.type !== 'text') {
          var unchosen = (a.added || []).filter(function (v) { return !a.choice || a.choice.indexOf(v) === -1; });
          if (unchosen.length) out.push('Own options not chosen: ' + unchosen.join(', '), '');
        }
        if (q.type !== 'text' && a.note && a.note.trim()) out.push('Note: ' + lines(a.note), '');
        var noted = q.type !== 'text' ? q.inOrder(optNoteKeys(a)) : [];
        var otherNote = a.otherNote ? norm(a.otherNote) : '';
        if (noted.length || otherNote) {
          out.push('Comments on options:');
          noted.forEach(function (v) { out.push('- ' + q.label(v) + ': ' + norm(a.optNotes[v])); });
          if (otherNote) out.push('- Other: ' + otherNote);
          out.push('');
        }
      });
      return out.join('\n').replace(/\n+$/, '\n');
    }
    function exportable() { return store.length || savedAnswers().length || notes.trim(); }
    /* The export went out by Export or Download: the review round is sent, and on a page tidemark serves the list
       shows the page as sent until its file changes (agent-send.js). */
    function exported() {
      markSent();
      if (window.AgentSend && window.AgentSend.exported) window.AgentSend.exported();
    }
    /* The More menu item and Cmd+Shift+X fall back to a download when the clipboard is blocked. */
    function exportMd() {
      if (!exportable()) { say('Nothing to export yet.'); return; }
      copyText(markdown(), function (ok) {
        if (ok) { exported(); say('Copied to clipboard as Markdown.'); }
        else { download(); exported(); say('Copy blocked, downloaded ' + FILE + ' instead.'); }
      });
    }
    $('bn-export').addEventListener('click', function () { exportMd(); });

    /* ---------- Send to agent (agent-send.js, only on a page tidemark serves) ---------- */
    /* The More menu item's line sits under the bar like the toast, with a close button. A Sent line goes away
       after a while. */
    var sender = liveSender({
      markdown: markdown,
      exportable: function () { return !!exportable(); },
      copy: copyText,
      snapshot: sentRound,
      sent: markSent,
      change: sendChanged,
      confirm: sendConfirm
    });
    /* No live session holds the page and the server started nothing: start a new agent, or copy the export to paste
       into the session the reader works in. No is the default button, and Esc or a backdrop click answer no too. */
    function sendConfirm(done) {
      dialog({
        title: 'No live session holds this page', role: 'alertdialog', cancel: false,
        body: ['Start a new one? No copies the export, to paste into the session you work in.'],
        buttons: [{ label: 'No, copy the export', value: false, focus: true }, { label: 'Start a new one', value: true, cls: 'solid' }],
        onClose: function (yes) { sendGone = null; done(!!yes); }
      });
    }
    var sendBox = null, sendBoxText = null, sendBoxNew = null, sendBoxCopy = null, sendGone = null, sendHide = 0;
    function sendChanged(s) {
      if (!sendBox) return;
      if (s.text !== sendGone) sendGone = null;
      sendBox.hidden = !s.text || sendGone === s.text;
      clearTimeout(sendHide);
      if (s.final && !s.offerNew && /^(Sent|Replaced|Export copied)/.test(s.text)) {
        var t = s.text;
        sendHide = setTimeout(function () { if (sendBoxText.textContent === t) { sendGone = t; sendBox.hidden = true; } }, 8000);
      }
    }
    if (sender) {
      sendBox = ui(el('div', 'bn-send-st'));
      sendBox.setAttribute('role', 'status');
      sendBox.hidden = true;
      sendBoxText = el('span', 'txt');
      sendBoxNew = el('button', 'anno-btn', 'Start a new agent');
      sendBoxNew.type = 'button';
      // after a copy that failed: a click here is user activation, which the Esc that chose No is not everywhere
      sendBoxCopy = el('button', 'anno-btn', 'Copy');
      sendBoxCopy.type = 'button';
      sendBoxCopy.hidden = true;
      var sendX = el('button', 'bn-btn x');
      sendX.type = 'button';
      sendX.setAttribute('aria-label', 'Hide this line');
      sendX.title = 'Hide this line';
      sendX.innerHTML = ICON.close;
      sendX.addEventListener('click', function () { sendGone = sendBoxText.textContent; sendBox.hidden = true; });
      sendBox.appendChild(sendBoxText); sendBox.appendChild(sendBoxCopy); sendBox.appendChild(sendBoxNew); sendBox.appendChild(sendX);
      notices.insertBefore(sendBox, toast);
      // the controller outlives a live update; this view goes with this build
      var dropView = sender.view({ btn: $('bn-send'), line: sendBoxText, again: sendBoxNew, copy: sendBoxCopy });
      if (scope && typeof dropView === 'function') scope.off.push(dropView);
      $('bn-send').addEventListener('click', function () { sendGone = null; sender.send(); });
      sendBoxNew.addEventListener('click', function () { sendGone = null; sender.again(); });
      sendBoxCopy.addEventListener('click', function () { sendGone = null; sender.copyAgain(); });
    }
    function download() {
      var url = URL.createObjectURL(new Blob([markdown()], { type: 'text/markdown;charset=utf-8' }));
      var a = el('a');
      a.href = url; a.download = FILE;
      document.body.appendChild(a); a.click();
      setTimeout(function () { document.body.removeChild(a); URL.revokeObjectURL(url); }, 300);
    }
    function downloadMd() {
      if (!exportable()) { say('Nothing to export yet.'); return; }
      download();
      exported();
      say('Downloaded ' + FILE + '.');
    }
    $('bn-download').addEventListener('click', downloadMd);
    /* What Clear all deletes: every comment, every saved answer (a choice, a text or a note), the general notes. */
    function clearItems() {
      var n = store.length, na = savedAnswers().length, items = [];
      if (n) items.push(n + (n === 1 ? ' comment' : ' comments'));
      if (na) items.push(na + (na === 1 ? ' answer' : ' answers'));
      if (notes.trim()) items.push('the general notes');
      return items;
    }
    function clearAll(items) {
      store = []; answers = {}; notes = '';
      notesShots.set('');
      fitNotes();
      put(KEY, null); put(AKEY, null); put(NKEY, null); put(PKEY, null);
      round = { rev: rev }; put(RKEY, round);
      questions.forEach(function (q) { q.load(); });
      if (window.bnSearch) bnSearch.refresh(); // own options come and go with an open search's hits
      closePop();
      refresh(); showRestore();
      say('Cleared ' + items.join(', ') + '.');
    }
    /* Restore: merge the archive of the last sweep back; current items win on a clash. */
    function prevArchive() {
      var p = load(PKEY, null);
      return p && typeof p === 'object' && ((p.comments && p.comments.length) || Object.keys(p.answers || {}).length || p.notes) ? p : null;
    }
    function showRestore() {
      $('bn-restore').hidden = !prevArchive();
    }
    function restorePrev() {
      var p = prevArchive();
      if (!p) { say('Nothing to restore.'); return; }
      (p.comments || []).forEach(function (c) { if (!byId(c.id)) store.push(c); });
      Object.keys(p.answers || {}).forEach(function (id) { if (!hasContent(answers[id])) answers[id] = p.answers[id]; });
      if (p.notes) notes = p.notes + (notes.trim() ? '\n\n' + notes : '');
      notesShots.set(notes);
      fitNotes();
      save(); saveAnswers(); put(NKEY, notes.trim() ? notes : null); put(PKEY, null);
      questions.forEach(function (q) { q.load(); });
      if (window.bnSearch) bnSearch.refresh();
      refresh(); showRestore();
      say('Restored the cleared round.');
    }
    $('bn-restore').addEventListener('click', restorePrev);
    $('bn-clear').addEventListener('click', askClear);
    function askClear() {
      var items = clearItems();
      if (!items.length) { say('Nothing to clear.'); return; }
      var ul = el('ul', 'bn-dialog-list');
      items.forEach(function (t) { ul.appendChild(el('li', null, t.charAt(0).toUpperCase() + t.slice(1))); });
      dialog({
        title: 'Clear all comments?', role: 'alertdialog', cancel: false,
        body: ['This deletes, on this page:', ul, 'It cannot be undone.'],
        buttons: [{ label: 'Cancel', value: false, focus: true }, { label: 'Clear all', value: true, cls: 'danger solid' }],
        onClose: function (yes) { if (yes) clearAll(items); }
      });
    }

    /* ---------- Editor popover ---------- */
    function setActive(c) {
      [].forEach.call(main.querySelectorAll('mark.anno.active, .bn-pinned.active'), function (m) { m.classList.remove('active'); });
      [].forEach.call(pins.querySelectorAll('.active'), function (m) { m.classList.remove('active'); });
      if (!c) return;
      if (c.kind === 'el') {
        var a = anchors[c.id];
        if (a) { a.el.classList.add('active'); if (a.pin) a.pin.classList.add('active'); }
      } else {
        [].forEach.call(main.querySelectorAll('mark.anno[data-anno="' + c.id + '"]'), function (m) { m.classList.add('active'); });
      }
    }
    var picked = null, popFor = null; /* popFor: what the open box comments on, for bn.liveUpdate */
    function closePop() {
      if (pop && pop.parentNode) pop.parentNode.removeChild(pop);
      pop = null; popVim = null; popFor = null;
      if (picked) { picked.classList.remove('bn-picked'); picked = null; }
      setActive(null);
    }
    function addComment(data, body) {
      var c = { id: 'a' + Date.now().toString(36) + Math.floor(Math.random() * 1296).toString(36), body: body, created: Date.now() };
      Object.keys(data).forEach(function (k) { c[k] = data[k]; });
      store.push(c);
      save(); refresh();
      return c;
    }
    /* The popover's Delete and dd; u puts the last deleted comment back where it was in the list. */
    var undone = null;
    function deleteComment(c) {
      for (var i = 0; i < store.length; i++) {
        if (store[i].id === c.id) { undone = { c: store.splice(i, 1)[0], i: i }; break; }
      }
      save(); closePop(); refresh();
    }
    function undoDelete() {
      if (!undone) return;
      store.splice(Math.min(undone.i, store.length), 0, undone.c);
      undone = null;
      save(); refresh();
    }
    function openEditor(existing, ctx, rect) {
      closePop();
      var data = existing || ctx;
      if (!data) return null;
      if (existing) setActive(existing);
      popFor = { id: existing ? existing.id : null, ctx: existing ? null : ctx };
      pop = ui(el('div', 'anno-pop'));
      pop.appendChild(el('p', 'quote', clip(norm(data.kind === 'el' ? data.snippet : data.quote), 180) || '(no text)'));
      if (data.kind === 'el') pop.appendChild(el('p', 'sel', data.selector));
      var ta = el('textarea');
      var initial = existing ? (existing.body || '') : '';
      ta.value = initial;
      ta.setAttribute('aria-label', 'Comment');
      ta.placeholder = data.kind === 'el' ? 'Comment on this element' : 'Comment on the selected text';
      pop.appendChild(ta);
      var shots = pasteImages(ta, function () { return popVim ? popVim.mode() : 'off'; });
      pop.appendChild(shots.strip);
      var row = el('div', 'row');
      var ok = el('button', 'anno-btn primary', 'Save');
      var cancel = el('button', 'anno-btn', 'Cancel');
      ok.type = 'button'; cancel.type = 'button';
      row.appendChild(ok); row.appendChild(cancel);
      if (existing) {
        var del = el('button', 'anno-btn danger', 'Delete');
        del.type = 'button';
        row.appendChild(del);
        del.addEventListener('click', function () { deleteComment(existing); });
      }
      var foot = el('div', 'anno-foot');
      var ind = el('span', 'vim-mode');
      var hintEl = el('span', 'hint', 'Cmd+Enter or Ctrl+S saves');
      foot.appendChild(ind); foot.appendChild(hintEl);
      pop.appendChild(foot);
      pop.appendChild(row);
      document.body.appendChild(pop);
      popVim = vim.attach(ta, ind);

      /* Below the anchor if it fits, else above it, else below and let the page scroll. */
      var sx = window.pageXOffset, sy = window.pageYOffset, vh = window.innerHeight;
      var w = pop.offsetWidth || 340, h = pop.offsetHeight || 220;
      var top = page.barH() + 8, x = sx + window.innerWidth / 2 - w / 2, y;
      if (rect) {
        x = rect.left + sx;
        if (rect.bottom + 8 + h <= vh || rect.top - 8 - h < top) y = rect.bottom + 8;
        else y = rect.top - 8 - h;
      } else y = top + 60;
      pop.style.left = Math.max(sx + 8, Math.min(x, sx + document.documentElement.clientWidth - w - 16)) + 'px';
      pop.style.top = (Math.max(top, y) + sy) + 'px';
      ta.focus({ preventScroll: true });

      function commit() {
        /* An image still uploading: Save waits for its path, Cancel stays and drops it. */
        if (shots.pending()) {
          if (ok.disabled) return;
          ok.disabled = true; ok.textContent = 'Uploading…';
          hintEl.textContent = 'Saves once the image is uploaded'; hintEl.classList.remove('warn');
          shots.whenDone(function () { if (ta.isConnected) { ok.disabled = false; commit(); } });
          return;
        }
        var body = ta.value.trim();
        if (!body) { closePop(); return; }
        if (existing) { existing.body = body; save(); closePop(); refresh(); }
        else { closePop(); addComment(data, body); }
      }
      ok.addEventListener('click', commit);
      cancel.addEventListener('click', closePop);
      ta.addEventListener('keydown', function (e) {
        if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') { e.preventDefault(); commit(); return; }
        /* Ctrl+S as in the nvim annotate plugin; the code check keeps it working on other keyboard layouts. */
        if (e.ctrlKey && !e.metaKey && !e.altKey && (e.key === 's' || e.key === 'S' || e.code === 'KeyS')) { e.preventDefault(); commit(); return; }
        if (e.key === 'Escape') {
          e.stopPropagation();
          /* With Vim keys on, a bare Esc in normal mode closes only an unchanged box. */
          if (vimOn && ta.value !== initial) {
            hintEl.textContent = 'Changed: Cmd+Enter or Ctrl+S saves, Cancel discards';
            hintEl.classList.add('warn');
            return;
          }
          closePop();
        }
      });
      return { pop: pop, textarea: ta, commit: commit };
    }

    /* ---------- Text selection ---------- */
    function liveRange() {
      var sel = window.getSelection();
      if (!sel || sel.isCollapsed || !sel.rangeCount) return null;
      var r = sel.getRangeAt(0);
      if (!main.contains(r.commonAncestorContainer)) return null;
      if (norm(r.toString()).length < 2) return null;
      return r;
    }
    var lastRange = null, selT = 0;
    function showAdd() {
      var r = picking || page.cursor.mode() ? null : liveRange();
      if (!r) { addBtn.hidden = true; return; }
      lastRange = r.cloneRange();
      var rect = r.getBoundingClientRect();
      if (!rect || (!rect.width && !rect.height)) { addBtn.hidden = true; return; }
      addBtn.hidden = false;
      addBtn.style.top = (rect.bottom + window.pageYOffset + 6) + 'px';
      addBtn.style.left = Math.max(8, rect.left + window.pageXOffset) + 'px';
    }
    function startText(range) {
      var ctx = contextOf(range), rect = range.getBoundingClientRect();
      addBtn.hidden = true;
      page.cursor.leave(); /* a selection made with v or V is done with */
      /* Clear the page selection before the editor takes focus: clearing it afterwards drops the textarea caret. */
      var sel = window.getSelection();
      if (sel) sel.removeAllRanges();
      return openEditor(null, ctx, rect);
    }
    addBtn.addEventListener('click', function () { var r = liveRange() || lastRange; if (r) startText(r); });
    // Touch screens select by long press, with no mouseup: follow the selection instead.
    if (coarse) {
      listen(document, 'selectionchange', function () {
        clearTimeout(selT);
        selT = setTimeout(function () {
          var a = document.activeElement;
          if (a && /^(TEXTAREA|INPUT)$/.test(a.tagName)) return;
          if (liveRange()) showAdd();
        }, 300);
      });
    }
    listen(document, 'mousedown', function (e) {
      if (e.target === addBtn) return;
      addBtn.hidden = true;
      if (pop && !pop.contains(e.target) && !e.target.closest('mark.anno, .bn-pin') && !picking) closePop();
    });
    listen(document, 'mouseup', function (e) {
      if (drawer.contains(e.target) || (pop && pop.contains(e.target)) || e.target === addBtn) return;
      setTimeout(showAdd, 10);
    });
    listen(document, 'keyup', function (e) {
      if (e.shiftKey || e.key === 'Shift') setTimeout(showAdd, 10);
    });
    main.addEventListener('click', function (e) {
      var m = e.target.closest('mark.anno');
      if (!m || !window.getSelection().isCollapsed) return;
      var c = byId(m.getAttribute('data-anno'));
      if (c) openEditor(c, null, m.getBoundingClientRect());
    });

    /* ---------- Element picker ---------- */
    var picking = false, pickCur = null, pickBase = null;
    var hl = ui(el('div', 'bn-pick-hl')), hlLabel = el('span');
    hl.appendChild(hlLabel); hl.hidden = true;
    var hint = ui(el('div', 'bn-pick-hint', 'Click an element to comment on it \u00b7 \u2191 \u2193 widen or narrow \u00b7 Esc exits'));
    hint.hidden = true;
    document.body.appendChild(hl); document.body.appendChild(hint);
    function describe(t) {
      var c = t.classList;
      var kind = ['callout', 'card', 'kpi', 'kpis', 'question'].filter(function (k) { return c.contains(k); })[0];
      return tagOf(t) + (kind ? '.' + kind : '') + ' \u00b7 ' + clip(textFor(t), 48);
    }
    function showHl(t) {
      pickCur = t;
      if (!t) { hl.hidden = true; return; }
      var r = t.getBoundingClientRect();
      hl.style.left = (r.left - 3) + 'px'; hl.style.top = (r.top - 3) + 'px';
      hl.style.width = (r.width + 6) + 'px'; hl.style.height = (r.height + 6) + 'px';
      hlLabel.textContent = describe(t);
      hl.hidden = false;
    }
    function setPick(on) {
      picking = !!on;
      if (picking && highlighting) setHighlight(false);
      document.body.classList.toggle('bn-picking', picking);
      pickBtn.setAttribute('aria-pressed', picking ? 'true' : 'false');
      hint.hidden = !picking;
      pickCur = pickBase = null;
      hl.hidden = true;
      if (picking) { closePop(); addBtn.hidden = true; var s = window.getSelection(); if (s) s.removeAllRanges(); }
    }
    function startElement(t) {
      var ed = openEditor(null, elementContext(t), t.getBoundingClientRect());
      picked = t;
      t.classList.add('bn-picked');
      return ed;
    }
    pickBtn.addEventListener('click', function () { setPick(!picking); });
    listen(document, 'mousemove', function (e) {
      if (!picking) return;
      var t = pickTarget(e.target);
      if (t !== pickBase) { pickBase = t; showHl(t); }
    }, true);
    listen(document, 'mousedown', function (e) {
      if (picking && main.contains(e.target)) e.preventDefault();
    }, true);
    listen(document, 'click', function (e) {
      if (!picking || !main.contains(e.target)) return;
      e.preventDefault(); e.stopPropagation();
      var t = (pickCur && pickCur.contains(e.target)) ? pickCur : pickTarget(e.target);
      if (!t) return;
      setPick(false);
      startElement(t);
    }, true);
    listen(window, 'scroll', function () { if (picking && pickCur) showHl(pickCur); }, { passive: true });

    listen(document, 'keydown', function (e) {
      /* The page's keys go through the command list; this handler keeps pick mode's keys and Esc. */
      var k = e.key;
      if (picking) {
        if (k === 'Escape') { e.preventDefault(); setPick(false); return; }
        if (k === 'ArrowUp' && pickCur) {
          e.preventDefault();
          var up = pickCur.parentElement && pickTarget(pickCur.parentElement);
          if (up) { up._bnDown = pickCur; showHl(up); }
          return;
        }
        if (k === 'ArrowDown' && pickCur && pickCur._bnDown) {
          e.preventDefault(); showHl(pickCur._bnDown); return;
        }
        if (k === 'Enter' && pickCur) { e.preventDefault(); var t = pickCur; setPick(false); startElement(t); return; }
      }
      if (k === 'Escape' && !editable(e.target)) {
        closePop(); addBtn.hidden = true;
        if (drawer.classList.contains('open')) openDrawer(false);
      }
    });

    /* ---------- Highlight mode ---------- */
    /* Highlight in the bar works as a PDF reader's highlighter: while it is on, a drag with a pen or a mouse over the
       page selects whole words, drawn in the comment colour as it goes, and the release opens the comment box on them
       through the same path as a text selection. A finger still scrolls, and its long press still selects; a pen's
       touch has its default prevented, so iOS neither scrolls nor starts its own selection or callout. A pen's tap
       opens the highlight or follows the link under it, as a click does. Controls (question cards, buttons, boxes)
       keep their own behaviour. The mode ends as the comment box opens, as pick mode does, so the pen scrolls again
       whether the comment is saved or cancelled; a tap or a drag that selects nothing leaves it on, and the button,
       the command and Esc turn it off. */
    var highlighting = false, hlDrag = null, hlBtn = $('bn-hl');
    var hlLive = ui(el('div', 'bn-hl-live'));
    hlLive.hidden = true; /* hidden between drags, or a triple click's selection runs on into it */
    document.body.appendChild(hlLive);
    var HL_SKIP = 'input, textarea, select, button, label, summary, [contenteditable], [data-bn-ui]';
    var HL_WORD = /[\p{L}\p{N}_'\u2019]/u;
    function setHighlight(on) {
      highlighting = !!on;
      if (highlighting && picking) setPick(false);
      document.body.classList.toggle('bn-highlighting', highlighting);
      hlBtn.setAttribute('aria-pressed', highlighting ? 'true' : 'false');
      hlEnd();
      if (highlighting) addBtn.hidden = true;
    }
    function hlEnd() {
      hlDrag = null; hlLive.textContent = ''; hlLive.hidden = true;
      document.body.classList.remove('bn-hl-drag');
    }
    /* Esc leaves highlight mode once nothing else is open: a dialog, a comment box, the panel, the outline, a figure or
       a change note close first. In the capture phase, before their own handlers have closed them. */
    listen(document, 'keydown', function (e) {
      if (e.key !== 'Escape' || !highlighting || e.metaKey || e.ctrlKey || e.altKey || editable(e.target) || escOther()) return;
      e.preventDefault(); setHighlight(false);
    }, true);
    /* A mouse drag still ends in the click of the element holding both ends: it would follow a link, open the highlight
       or the figure under the new comment box. The next click within a moment is swallowed. */
    var hlNoClick = 0;
    listen(document, 'click', function (e) {
      if (!hlNoClick) return;
      var fresh = Date.now() - hlNoClick < 400;
      hlNoClick = 0;
      if (fresh) { e.preventDefault(); e.stopPropagation(); }
    }, true);
    /* The text position under a point, or null off the page's own text. */
    function caretAt(x, y) {
      var n = null, o = 0;
      if (document.caretPositionFromPoint) {
        var p = document.caretPositionFromPoint(x, y);
        if (p) { n = p.offsetNode; o = p.offset; }
      } else if (document.caretRangeFromPoint) {
        var r = document.caretRangeFromPoint(x, y);
        if (r) { n = r.startContainer; o = r.startOffset; }
      }
      if (!n || n.nodeType !== 3 || !main.contains(n)) return null;
      var u = n.parentElement.closest('[data-bn-ui]'); /* struck-through deleted words, badges */
      return (u && main.contains(u)) ? null : { node: n, offset: o };
    }
    function inOrder(a, b) {
      var r = document.createRange();
      r.setStart(a.node, a.offset);
      return r.comparePoint(b.node, b.offset) >= 0;
    }
    /* Both ends widen to the whole word they fall in, and leave the spaces at the edges out. */
    function hlRange(a, b) {
      if (!a || !b) return null;
      if (!inOrder(a, b)) { var t = a; a = b; b = t; }
      var s = a.node.nodeValue, i = a.offset, f = b.node.nodeValue, j = b.offset;
      if (i < s.length && HL_WORD.test(s[i])) while (i > 0 && HL_WORD.test(s[i - 1])) i--;
      if (j > 0 && HL_WORD.test(f[j - 1])) while (j < f.length && HL_WORD.test(f[j])) j++;
      if (a.node === b.node) { while (i < j && /\s/.test(s[i])) i++; while (j > i && /\s/.test(f[j - 1])) j--; }
      var r = document.createRange();
      try { r.setStart(a.node, i); r.setEnd(b.node, j); } catch (x) { return null; }
      return r.collapsed ? null : r;
    }
    function drawLive(r) {
      hlLive.textContent = '';
      hlLive.hidden = !r;
      if (!r) return;
      [].forEach.call(r.getClientRects(), function (b) {
        if (!b.width || !b.height) return;
        var d = el('div');
        d.style.left = b.left + 'px'; d.style.top = b.top + 'px';
        d.style.width = b.width + 'px'; d.style.height = b.height + 'px';
        hlLive.appendChild(d);
      });
    }
    function hlStarts(t) {
      if (!highlighting || !t || t.nodeType !== 1 || !main.contains(t)) return false;
      var s = t.closest(HL_SKIP); /* the layout around main is chrome too: only a control inside main counts */
      return !s || !main.contains(s);
    }
    hlBtn.addEventListener('click', function () { setHighlight(!highlighting); });
    listen(document, 'pointerdown', function (e) {
      if (!e.isPrimary || (e.pointerType !== 'pen' && e.pointerType !== 'mouse') || e.button !== 0 || !hlStarts(e.target)) return;
      e.preventDefault(); /* a mouse makes no selection of its own; the comment box keeps the focus until replaced */
      var a = caretAt(e.clientX, e.clientY);
      hlDrag = { id: e.pointerId, kind: e.pointerType, a: a, b: a, x: e.clientX, y: e.clientY, moved: false, target: e.target };
      hlNoClick = 0;
      document.body.classList.add('bn-hl-drag');
    }, true);
    listen(document, 'pointermove', function (e) {
      var d = hlDrag;
      if (!d || e.pointerId !== d.id) return;
      e.preventDefault();
      if (!d.moved && Math.abs(e.clientX - d.x) + Math.abs(e.clientY - d.y) < 4) return;
      d.moved = true;
      var b = caretAt(e.clientX, e.clientY);
      if (b) { d.b = b; if (!d.a) d.a = b; }
      drawLive(hlRange(d.a, d.b));
    }, true);
    listen(document, 'pointerup', function (e) {
      var d = hlDrag;
      if (!d || e.pointerId !== d.id) return;
      hlEnd();
      if (!d.moved) {
        /* a mouse's click goes on as usual; a pen's touch was held back, so its tap clicks here */
        if (d.kind === 'pen') d.target.click();
        return;
      }
      if (d.kind === 'mouse') hlNoClick = Date.now();
      var r = hlRange(d.a, d.b);
      if (r && norm(plain(r)).length >= 2) { setHighlight(false); startText(r); }
    }, true);
    listen(document, 'pointercancel', function (e) { if (hlDrag && e.pointerId === hlDrag.id) hlEnd(); }, true);
    /* A pen: the drag its pointerdown just started (browsers send it before touchstart), or Safari's stylus touch. */
    listen(document, 'touchstart', function (e) {
      var t = e.changedTouches[0];
      if (!highlighting || e.touches.length !== 1 || !t) return;
      if ((hlDrag && hlDrag.kind === 'pen') || (t.touchType === 'stylus' && hlStarts(e.target))) e.preventDefault();
    }, { capture: true, passive: false });
    listen(document, 'touchmove', function (e) { if (hlDrag && hlDrag.kind === 'pen') e.preventDefault(); },
                              { capture: true, passive: false });

    /* The recommended option: its first "(recommended)", the change view's deleted words aside, goes into a marker in
       the accent colour (the text stays as written, so the revision hash does not change). */
    function markRecommended(li) {
      var walk = document.createTreeWalker(li, NodeFilter.SHOW_TEXT), t, m;
      while ((t = walk.nextNode()) && (t.parentNode.closest('.bn-del') || !(m = /\(recommended\)/i.exec(t.nodeValue)))) {}
      if (!t) return;
      var tag = el('span', 'q-rec-tag'), rest = t.splitText(m.index);
      rest.splitText(m[0].length);
      rest.parentNode.insertBefore(tag, rest);
      tag.appendChild(rest);
    }

    /* ---------- Items: an element with data-item-id gets Read, which folds it to its title line, and Archive, which
       hides it (Undo in a toast, and a Show archived button after the last item). The state lives under the item id in
       anno:<key>:items = {id: {s: 'read' | 'archived', at}}; review-sync.js syncs it like the comments, and a revision
       of the page never resets it, so a page an agent rewrites every day keeps what the reader did with each item.
       The title line is the item's .item-title, else its first heading, else its first element. ---------- */
    var IKEY = KEY + ':items';
    var itemState = load(IKEY, {});
    if (!itemState || typeof itemState !== 'object' || itemState instanceof Array) itemState = {};
    var itemList = [], itemToast = null, itemToastT = 0, archBtn = null, showArch = false;
    function saveItems() { put(IKEY, Object.keys(itemState).length ? itemState : null); }
    function setItem(it, s) {
      if (s) itemState[it.id] = { s: s, at: Date.now() };
      else delete itemState[it.id];
      saveItems(); paintItems();
    }
    function paintItems() {
      var nArch = 0;
      itemList.forEach(function (it) {
        var s = itemState[it.id] && itemState[it.id].s;
        if (s === 'archived') nArch++;
        it.el.classList.toggle('bn-item-read', s === 'read');
        it.el.classList.toggle('bn-item-archived', s === 'archived');
        it.el.classList.toggle('bn-item-shown', s === 'archived' && showArch);
        it.read.textContent = s === 'read' ? 'Unread' : 'Read';
        it.read.setAttribute('aria-label', s === 'read' ? 'Mark as unread' : 'Mark as read');
        it.read.hidden = s === 'archived';
        it.arch.textContent = s === 'archived' ? 'Unarchive' : 'Archive';
        it.arch.setAttribute('aria-label', s === 'archived' ? 'Unarchive' : 'Archive');
      });
      if (archBtn) {
        if (!nArch) showArch = false;
        archBtn.hidden = !nArch;
        archBtn.textContent = showArch ? 'Hide archived items' : 'Show ' + nArch + ' archived item' + (nArch === 1 ? '' : 's');
      }
    }
    function itemSay(msg, undo) {
      if (!itemToast) {
        itemToast = ui(el('div', 'bn-toast bn-item-toast'));
        itemToast.setAttribute('role', 'status');
        notices.appendChild(itemToast);
      }
      clearTimeout(itemToastT);
      itemToast.textContent = '';
      itemToast.appendChild(el('span', null, msg));
      var b = el('button', 'anno-btn', 'Undo');
      b.type = 'button';
      b.addEventListener('click', function () { undo(); itemToast.hidden = true; });
      itemToast.appendChild(b);
      itemToast.hidden = false;
      itemToastT = setTimeout(function () { itemToast.hidden = true; }, 6000);
    }
    [].slice.call(main.querySelectorAll('[data-item-id]')).forEach(function (n) {
      var iid = n.getAttribute('data-item-id');
      if (!iid || n.parentNode.closest('[data-item-id]')) return;
      var title = n.querySelector(':scope > .item-title') || n.querySelector(':scope > h2, :scope > h3, :scope > h4, :scope > h5, :scope > h6') || n.firstElementChild;
      if (!title) return;
      title.classList.add('bn-item-title');
      var name = clip(norm(title.textContent), 60);
      var bar = ui(el('span', 'bn-item-bar'));
      var read = el('button', 'bn-btn bn-item-btn'), arch = el('button', 'bn-btn bn-item-btn');
      read.type = arch.type = 'button';
      bar.appendChild(read); bar.appendChild(arch);
      title.appendChild(bar);
      var it = { id: iid, el: n, title: title, read: read, arch: arch };
      read.addEventListener('click', function () {
        setItem(it, itemState[iid] && itemState[iid].s === 'read' ? null : 'read');
      });
      arch.addEventListener('click', function () {
        var before = itemState[iid] ? itemState[iid].s : null;
        if (before === 'archived') { setItem(it, null); return; }
        setItem(it, 'archived');
        itemSay('Archived ' + name + '.', function () { setItem(it, before); });
      });
      itemList.push(it);
    });
    if (itemList.length) {
      var lastItem = itemList[itemList.length - 1].el;
      archBtn = ui(el('button', 'bn-btn bn-item-shown-btn'));
      archBtn.type = 'button';
      archBtn.addEventListener('click', function () { showArch = !showArch; paintItems(); });
      lastItem.parentNode.insertBefore(archBtn, lastItem.nextSibling);
      paintItems();
    }

    /* ---------- Questions: div.question[data-id][data-type=single|multi|text] with .q-text and a <ul> of options ---------- */
    var OTHER = '\u0000other'; // Other's key among the option rows; its comment is saved as the answer's otherNote
    /* The card whose option has the focus t, with Vim keys; its keys (question.down and the rest) act there, g then c
       being one key. */
    function cardOf(t) {
      var b = t && t.closest && t.closest('.question'), q = b && questions.filter(function (x) { return x.box === b; })[0];
      return vimKeys() && q && q.rowOf(t) ? q : null;
    }
    var cardG = false;
    main.addEventListener('keydown', function (e) {
      var t = e.target, g = cardG, q = !e.ctrlKey && !e.metaKey && !e.altKey && !e.isComposing && cardOf(t);
      cardG = false;
      if (!q) return;
      var k = e.key === ' ' ? 'Space' : g && e.key === 'c' ? 'gc' : e.key;
      if (k === 'g') cardG = true;
      else if ((k === 'Space' && t === q.rowOf(t).rm) || !q.key(t, k)) return; // Space presses Remove, as on any button
      e.preventDefault(); e.stopPropagation();
    });
    [].slice.call(main.querySelectorAll('.question')).forEach(function (box, qi) {
      var type = box.getAttribute('data-type') || 'single';
      if (type !== 'multi' && type !== 'text') type = 'single';
      var id = box.getAttribute('data-id') || ('q' + (qi + 1));
      var textEl = box.querySelector('.q-text') || box.querySelector('p');
      if (textEl) textEl.classList.add('q-text');
      var q = { id: id, num: qi + 1, type: type, box: box, text: textEl ? norm(cleanText(textEl)) : id, section: headingTitle(headingFor(box)) };
      var meta = ui(el('div', 'q-meta'));
      meta.setAttribute('data-n', qi + 1);
      var opts = box.querySelector(':scope > ul, :scope > ol');
      if (type !== 'text' && !opts) type = q.type = 'text';
      meta.appendChild(el('span', 'q-kind', type === 'multi' ? 'select all that apply' : type === 'single' ? 'select one' : 'free text'));
      var chip = el('span', 'badge');
      meta.appendChild(chip);
      box.insertBefore(meta, box.firstChild);
      var inputs = [], ta = null, other = null, otherBox = null, oli = null, labels = {};
      var rows = {}, added = [];
      /* A one-line box (Other, a comment on an option) grows with its text, also when its row narrows: a resized
         window, a phone turned upright. */
      function fitBox(t) {
        if (t.hidden) return;
        t.style.height = '';
        t.style.height = t.scrollHeight + t.offsetHeight - t.clientHeight + 'px';
        t._fitW = t.clientWidth;
      }
      var fitObs = window.ResizeObserver && track(new ResizeObserver(function (es) {
        es.forEach(function (e) {
          var t = e.target;
          if (t.clientWidth !== t._fitW) requestAnimationFrame(function () { fitBox(t); }); // after the observer, not inside it
        });
      }));
      function fitting(t) {
        t.addEventListener('input', function () { fitBox(t); });
        if (fitObs) fitObs.observe(t);
      }
      /* An option as the export names it, and as the answers panel does. */
      q.label = function (v) {
        var l = labels[v];
        return (l || v) + (l && l !== v ? ' [' + v + ']' : '') + (added.indexOf(v) !== -1 ? ' (own option)' : '');
      };
      q.plain = function (v) { return (labels[v] || v) + (added.indexOf(v) !== -1 ? ' (own option)' : ''); };
      q.values = function () { return inputs.map(function (i) { return i.value; }); };
      /* Option keys in list order; a key no longer on the card (a revision removed its option) comes last. */
      q.inOrder = function (keys) {
        var vals = q.values();
        return vals.filter(function (v) { return keys.indexOf(v) !== -1; })
          .concat(keys.filter(function (v) { return vals.indexOf(v) === -1; }));
      };
      function makeInput(value) {
        var inp = el('input');
        inp.type = type === 'multi' ? 'checkbox' : 'radio';
        inp.name = 'bnq-' + id;
        inp.value = value;
        inp.addEventListener('change', function () { showOther(); storeOne(); });
        return inp;
      }
      /* Each option row, preset or own, gets a Comment button; its box is made on first use, so a card without
         comments carries no extra fields. title, not aria-label, names the buttons and boxes: a label lookup for the
         option must find the option alone. */
      function optRow(li, value, inp) {
        li.classList.add('q-opt');
        var r = rows[value] = { li: li, inp: inp, btn: rowBtn(li, ICON.comment, 'Comment on ' + labels[value]), box: null, value: value };
        r.btn.setAttribute('aria-expanded', 'false');
        r.btn.addEventListener('click', function () {
          if (r.box && !r.box.hidden) {
            if (document.activeElement === r.box) r.btn.focus(); // focus stays in the row: folding Other's comment keeps its draft
            showOptNote(value, false); return;
          }
          showOptNote(value, true);
          r.box.focus();
        });
      }
      function rowBtn(li, icon, title) {
        var b = ui(el('button', 'q-opt-btn'));
        b.type = 'button';
        b.innerHTML = icon;
        b.title = title;
        li.insertBefore(b, li.querySelector(':scope > label').nextSibling);
        return b;
      }
      /* An option's text as its key and label: without the change view's deleted words, a line break as a space. */
      function optText(li) {
        var c = li.cloneNode(true);
        [].forEach.call(c.querySelectorAll('.bn-del, [data-bn-ui]'), function (n) { n.remove(); });
        [].forEach.call(c.querySelectorAll('br'), function (n) { n.replaceWith(' '); });
        return norm(c.textContent);
      }
      function showOptNote(value, on) {
        var r = rows[value];
        if (!r.box) {
          if (!on) return;
          r.box = ui(el('textarea', 'q-opt-note'));
          r.box.rows = 1;
          r.box.placeholder = 'Comment on this option';
          r.box.title = r.btn.title;
          r.li.appendChild(r.box);
          r.shots = pasteImages(r.box, attachBox(r.box).mode);
          r.li.appendChild(ui(r.shots.strip)); // after the box's Vim line, which its CSS wants right under the box
          fitting(r.box);
          r.box.addEventListener('input', function () { r.btn.classList.toggle('has-note', !!r.box.value.trim()); storeOne(); });
        }
        r.box.hidden = !on;
        r.shots.fold(!on);
        fitBox(r.box);
        r.btn.setAttribute('aria-expanded', on ? 'true' : 'false');
        r.btn.classList.toggle('has-note', !!r.box.value.trim());
      }
      /* A comment moves with its option's text, into the target's box, open or folded as that box is (a click may
         just have folded it); one with an image still uploading moves once the image is in, or goes if the option
         was removed meanwhile. */
      function moveNote(from, to) {
        var ob = rows[from].box, target = rows[to];
        if (ob && rows[from].shots.pending()) {
          rows[from].shots.whenDone(function () {
            if (rows[to] === target) moveNote(from, to);
            else { rows[from].shots.set(''); rows[from].shots.show(); showOptNote(from, false); }
            storeOne();
          });
          return;
        }
        if (!ob || !ob.value.trim()) return;
        var open = !rows[to].box || !rows[to].box.hidden;
        showOptNote(to, true);
        var nb = rows[to].box;
        nb.value = nb.value.trim() ? nb.value + '\n' + ob.value : ob.value;
        ob.value = '';
        rows[from].shots.show(); rows[to].shots.show();
        showOptNote(from, false); showOptNote(to, open);
      }
      /* An own option: Other's text moved into the list, with its own row, choice and comment.
         Text matching an option already there (value or label, any case) chooses that one instead. */
      function findOption(text) {
        var t = norm(text).toLowerCase();
        return q.values().filter(function (v) {
          var l = (labels[v] || '').toLowerCase();
          return v.toLowerCase() === t || l === t || l.replace(/\s*\(recommended\)\s*/, ' ').trim() === t;
        })[0] || null;
      }
      function addOwn(text) {
        var value = norm(text);
        if (!value) return null;
        var hit = findOption(value);
        if (hit) return hit;
        labels[value] = value;
        added.push(value);
        var li = ui(el('li', 'q-added')), label = el('label'), inp = makeInput(value), span = el('span', '', value);
        label.appendChild(inp); label.appendChild(span);
        li.appendChild(label);
        if (oli) opts.insertBefore(li, oli); else opts.appendChild(li);
        inputs.push(inp);
        optRow(li, value, inp);
        var rm = rows[value].rm = rowBtn(li, ICON.close, 'Remove ' + value);
        rm.addEventListener('click', function () {
          var near = li.nextElementSibling || li.previousElementSibling;
          removeOwn(value);
          near.querySelector('input').focus();
          storeOne();
        });
        return value;
      }
      function removeOwn(value) {
        var r = rows[value];
        if (!r) return;
        r.li.parentNode.removeChild(r.li);
        inputs.splice(inputs.indexOf(r.inp), 1);
        added.splice(added.indexOf(value), 1);
        delete rows[value]; delete labels[value];
      }
      /* Other's text becomes an own option, chosen on a multi card, and on a single card if Other still is (a click on
         another option has unchosen it), since a click on Other's ticked box meant to tick it; a comment on Other goes with it. Text naming an option already there chooses it, unless the
         click that left the row ticked or unticked that option: its own toggle wins. */
      function commitOther(focus, pressToggled) {
        var chosen = other.checked || type === 'multi', v = addOwn(otherBox.value);
        if (!v) return;
        if (chosen && pressToggled !== rows[v].inp) rows[v].inp.checked = true;
        other.checked = false;
        otherBox.value = '';
        moveNote(OTHER, v);
        showOther(); storeOne();
        if (focus) rows[v].inp.focus();
      }
      if (type !== 'text') {
        [].slice.call(opts.children).forEach(function (li) {
          var text = optText(li), value = li.getAttribute('data-value') || text;
          markRecommended(li);
          labels[value] = text;
          var inp = makeInput(value);
          var label = el('label'), span = el('span');
          while (li.firstChild) span.appendChild(li.firstChild);
          label.appendChild(inp); label.appendChild(span);
          li.appendChild(label);
          inputs.push(inp);
          optRow(li, value, inp);
        });
        /* "Other": the reader's own option, typed into its own row (typing chooses it); leaving the row (or Enter)
           moves the text into the list as an own option and frees Other for the next one. data-other="false" leaves it out. */
        if (box.getAttribute('data-other') !== 'false') {
          oli = ui(el('li', 'q-other'));
          var olabel = el('label');
          other = el('input');
          other.type = type === 'multi' ? 'checkbox' : 'radio';
          other.name = 'bnq-' + id;
          other.setAttribute('aria-label', 'Other');
          otherBox = el('textarea', 'q-other-text');
          otherBox.rows = 1;
          otherBox.placeholder = 'Other: type your own option';
          otherBox.setAttribute('aria-label', 'Your own option');
          olabel.appendChild(other); olabel.appendChild(otherBox);
          otherBox.addEventListener('keydown', function (e) {
            if (e.key === 'Enter' && !e.shiftKey && !e.metaKey && !e.ctrlKey && !e.altKey && !e.isComposing) {
              e.preventDefault(); e.stopImmediatePropagation();
              commitOther(true);
            }
          });
          oli.appendChild(olabel);
          opts.appendChild(oli);
          labels[OTHER] = 'Other';
          optRow(oli, OTHER, other);
          /* Other's text and its comment are one draft: the Comment button keeps focus in the row, and only leaving
             the row (not to another window) adds the text to the list. */
          rows[OTHER].btn.addEventListener('mousedown', function (e) { e.preventDefault(); });
          oli.addEventListener('focusout', function (e) {
            if (e.relatedTarget && oli.contains(e.relatedTarget)) return;
            var press = pressing, go = function () {
              if (document.hasFocus() && !oli.contains(document.activeElement)) commitOther(false, press ? toggled : null);
            };
            if (press || e.relatedTarget) whenReleased(go);
            else setTimeout(go, 0); // a blur with no press may be the frame or window losing focus, known only once it has
          });
        }
      } else {
        ta = ui(el('textarea', 'q-input'));
        ta.placeholder = 'Your answer';
        ta.setAttribute('aria-label', 'Answer to question ' + id);
        box.appendChild(ta);
      }
      /* Vim keys as in the comment box; the mode line shows only while its box has focus.
         Cmd+Enter, or Esc in normal mode (or with Vim keys off), leaves the box so the single keys work again.
         A free-text answer takes pasted and dropped images as a comment box does, their thumbnails under its
         mode line (which must stay right after the box for its CSS). */
      var shots = null;
      if (ta) {
        var taVim = attachBox(ta);
        shots = pasteImages(ta, taVim.mode);
        box.insertBefore(ui(shots.strip), ta.nextSibling.nextSibling);
      }
      if (otherBox) attachBox(otherBox);
      if (otherBox) { // Other's Vim line under its row
        otherBox.nextSibling.classList.add('q-row-foot');
        oli.insertBefore(otherBox.nextSibling, rows[OTHER].btn.nextSibling);
      }
      function attachBox(t) {
        var foot = ui(el('div', 'anno-foot q-foot')), ind = el('span', 'vim-mode');
        foot.appendChild(ind); foot.appendChild(el('span', 'hint', 'Cmd+Enter done'));
        t.parentNode.insertBefore(foot, t.nextSibling);
        var v = vim.attach(t, ind);
        t.addEventListener('blur', function () { // the line stays until the press that took focus is over
          foot.classList.add('hold');
          whenReleased(function () { foot.classList.remove('hold'); });
        });
        qVims.push(v); qBoxes.push(t);
        t.addEventListener('keydown', function (e) {
          if (((e.metaKey || e.ctrlKey) && e.key === 'Enter') || (e.key === 'Escape' && !e.isComposing)) {
            e.preventDefault(); e.stopPropagation();
            v.normal(); t.blur();
          }
        });
        return v;
      }
      function state() {
        var done = isAnswered(answers[id]);
        box.classList.toggle('answered', !!done);
        chip.className = 'badge ' + (done ? 'ok' : 'accent');
        chip.textContent = done ? 'answered' : 'open';
      }
      var oldEdits = null; // an old answer's edited option texts: kept for sig() alone, also while the card is empty
      function storeOne() {
        var a = { at: Date.now() };
        if (ta) a.text = ta.value;
        else {
          a.choice = inputs.filter(function (i) { return i.checked; }).map(function (i) { return i.value; });
          if (other && other.checked) a.other = otherBox.value;
          if (added.length) a.added = added.slice();
          var on = {};
          Object.keys(rows).forEach(function (v) {
            var b = rows[v].box;
            if (b && b.value.trim()) { if (v === OTHER) a.otherNote = b.value; else on[v] = b.value; }
          });
          /* a comment on an option a revision took away stays; one on an own option the reader removed goes */
          var was = answers[id] || {}, held = q.values().concat(was.added || []);
          optNoteKeys(was).forEach(function (v) { if (held.indexOf(v) === -1) on[v] = was.optNotes[v]; });
          if (Object.keys(on).length) a.optNotes = on;
          if (answers[id] && answers[id].note) a.note = answers[id].note; // a card note saved before the note field went
          if (oldEdits) a.edits = oldEdits;
        }
        if (!other && answers[id] && answers[id].otherNote) a.otherNote = answers[id].otherNote; // a revision took Other away
        if (!hasContent(a)) delete answers[id]; else answers[id] = a;
        saveAnswers(); state(); renderPanel();
      }
      function showOther() {
        if (!other) return;
        fitBox(otherBox);
      }
      q.load = function () {
        var a = answers[id] || {};
        oldEdits = filledKeys(a.edits).length ? a.edits : null;
        if (ta) { shots.set(a.text || ''); shots.show(); } // Clear all and Restore drop an image still uploading
        added.slice().forEach(removeOwn);
        if (type !== 'text') (a.added || []).forEach(addOwn);
        inputs.forEach(function (i) { i.checked = !!(a.choice && a.choice.indexOf(i.value) !== -1); });
        if (other) { other.checked = typeof a.other === 'string'; otherBox.value = a.other || ''; }
        Object.keys(rows).forEach(function (v) {
          var r = rows[v], t = (v === OTHER ? a.otherNote : a.optNotes && a.optNotes[v]) || '';
          if (!t && !r.box) return;
          if (t) showOptNote(v, true);
          r.shots.set(t); r.shots.show();
          showOptNote(v, !!t || document.activeElement === r.box); // an emptied box in use stays open
        });
        showOther();
        state();
      };
      if (other) other.addEventListener('change', function () {
        showOther();
        if (other.checked) otherBox.focus();
        storeOne();
      });
      if (otherBox && fitObs) fitObs.observe(otherBox);
      if (otherBox) otherBox.addEventListener('input', function () {
        if (otherBox.value.trim()) other.checked = true;
        showOther();
      });
      [ta, otherBox].forEach(function (t) { if (t) t.addEventListener('input', storeOne); });
      /* Vim keys on the card (question.enter and the in-card commands): the row of a focused radio, checkbox,
         Comment or Remove button; enter focuses the first option or the answer box; key acts on the row of t and
         says whether it did. */
      q.rowOf = function (t) {
        for (var v in rows) if (t === rows[v].inp || t === rows[v].btn || t === rows[v].rm) return rows[v];
        return null;
      };
      q.enter = function () { (ta || box.querySelector('input[name="bnq-' + CSS.escape(id) + '"]')).focus(); };
      q.key = function (t, k) {
        var r = q.rowOf(t), all = [].filter.call(box.querySelectorAll('input'), function (i) { return i.name === 'bnq-' + id; });
        var to = all[all.indexOf(r.inp) + (k === 'j' ? 1 : -1)];
        if (k === 'j' || k === 'k') { if (to) to.focus(); }
        else if (k === 'Space') r.inp.click();
        else if (k === 'i') { if (otherBox) otherBox.focus(); }
        else if (k === 'gc') { showOptNote(r.value, true); r.box.focus(); }
        else if (k === 'Escape') { t.blur(); page.cursor.place(textEl || box, 0); }
        else return false;
        return true;
      };
      q.load();
      questions.push(q);
    });

    refresh();
    showRestore();
    if (swept) say('Page revised: cleared ' + swept.slice(0, -1).join(', ') + (swept.length > 1 ? ' and ' : '') + swept[swept.length - 1] + ' from your last export.', 8000);

    /* In a library reader (an iframe): an old "#/l/<slug>" link between lessons is a route of the app around the page,
       and a link to another site opens in a new tab instead of replacing the page. Any other link, "../<slug>/"
       between lessons too, is the browser's: the app follows its frame. */
    if (window.parent !== window) listen(document, 'click', function (e) {
      if (e.defaultPrevented || e.button > 0 || e.metaKey || e.ctrlKey || e.shiftKey) return;
      var a = e.target.closest && e.target.closest('a[href]');
      if (!a) return;
      var raw = a.getAttribute('href');
      if (/^#\/l\/./.test(raw)) {
        e.preventDefault();
        try { window.parent.location.hash = raw; } catch (err) { /* another origin */ }
        return;
      }
      var u; try { u = new URL(a.href, location.href); } catch (err) { return; }
      if (u.origin !== location.origin && /^https?:$/.test(u.protocol)) { a.target = '_blank'; a.rel = 'noopener'; }
    }, true);

    var barApi = setupBar();

    /* Hooks for tests and for agents driving the page headlessly */
    window.bn = window.bn || {};
    window.bn.bar = barApi;
    window.bn.search = page.search;
    window.bn.outline = page.outline;
    /* Every page command, read-only: run() and when() work; bn.addCommand adds one and makes the list again. */
    publish();
    window.bn.addCommand = addCommand;
    window.bn.palette = {
      open: function (o) { return !!openPalette(o); },
      close: function () { if (pal) pal.close(false); },
      isOpen: function () { return !!pal; }
    };
    /* A Space the host page took (the app, before the page has the focus): start a sequence if Space would here. */
    window.bn.leader = function () {
      if (lead || leadBlocked()) return false;
      leadStart();
      return true;
    };
    window.bn.items = {
      state: function () { var o = {}; Object.keys(itemState).forEach(function (k) { o[k] = itemState[k].s; }); return o; }
    };
    window.bn.review = {
      markdown: markdown,
      sent: markSent,
      exportable: function () { return !!exportable(); },
      counts: function () { return { answers: savedAnswers().length, comments: store.length, notes: notes.trim() ? 1 : 0 }; },
      comments: function () { return JSON.parse(JSON.stringify(store)); },
      answers: function () { return JSON.parse(JSON.stringify(answers)); },
      notes: function () { return notes; },
      rev: function () { return rev; },
      round: function () { return JSON.parse(JSON.stringify(round)); },
      restore: restorePrev,
      setNotes: function (s) { notesShots.set(s); notesTa.dispatchEvent(new Event('input')); },
      notesBox: function () { return notesTa; },
      openNotes: openNotes,
      closeNotes: closeNotes,
      addForRange: function (range, body) { return addComment(contextOf(range), body); },
      addForElement: function (t, body) { return addComment(elementContext(t), body); },
      selectorOf: selectorOf,
      resolve: resolve,
      pick: setPick,
      picking: function () { return picking; },
      highlight: setHighlight,
      highlighting: function () { return highlighting; },
      editor: function () { return pop; },
      vim: function (on) { if (on !== undefined) setVim(on); return vimOn; },
      open: openDrawer,
      isOpen: function () { return drawer.classList.contains('open'); },
      dialog: function () { return modal; },
      keys: showKeys
    };

    /* bn.liveUpdate: what the next build of the page takes over from this one (the panel, a comment box being typed) */
    return {
      capture: function () {
        var ta = pop && popFor && pop.querySelector('textarea');
        return { drawer: drawer.classList.contains('open'), hl: highlighting,
                 pop: ta ? { id: popFor.id, ctx: popFor.ctx, value: ta.value } : null };
      },
      /* The box opens again on the same text or element; when that is gone from the page the draft stays in a box
         under the bar, saved as a comment whose anchor is not found, and the reader is told. */
      restore: function (s) {
        if (s.drawer) openDrawer(true);
        if (s.hl) setHighlight(true);
        var d = s.pop, c = d && d.id ? byId(d.id) : null, data = c || (d && d.ctx), ctx = d && d.ctx, rect = null;
        if (!data) return;
        if (data.kind === 'el') {
          var a = c ? anchors[c.id] : anchorEl(data);
          if (a && a.el) { rect = a.el.getBoundingClientRect(); if (!c) ctx = elementContext(a.el); }
        } else if (c) {
          var m = main.querySelector('mark.anno[data-anno="' + c.id + '"]');
          if (m) rect = m.getBoundingClientRect();
        } else {
          var r = findRange(data);
          if (r) { rect = r.getBoundingClientRect(); ctx = contextOf(r); }
        }
        var ed = openEditor(c, c ? null : ctx, rect);
        if (!ed) return;
        ed.textarea.value = d.value;
        ed.textarea.dispatchEvent(new Event('input'));
        if (!rect) {
          ed.pop.insertBefore(el('p', 'anno-gone', 'The ' + (data.kind === 'el' ? 'element' : 'text') +
            ' this comment is on is no longer on the page. Your words are kept here.'), ed.textarea);
          say('The page changed and the commented ' + (data.kind === 'el' ? 'element' : 'text') +
            ' is gone: your draft stays in the comment box.', 6000);
        }
      }
    };
  }
})();
