/* #/r/<url>: every page inside the app, a lesson (a page with the lesson tag) included.
   The app puts Back and the page's status into the page's own top bar (same origin), and its own items into that
   bar's More menu (Add to or Remove from the reading list and the task list, text size, Hide the bar, Earlier and Later lesson
   on a lesson, Copy link, Download for offline, Print), so one bar carries the title; a page without that bar (no report.js, or the server's or the
   offline worker's error page) gets the app's bar, whose menu also has Reload the page.
   Print, there and on Cmd+P (Ctrl+P), prints the frame: the page in full with its print styles. The browser's own print
   would give the app's window, with the page cut to it.
   The url may carry the page's query and section, as the address a browser tab opened had them (app.py INTO_APP).
   The status button opens a menu of the other statuses (PATCH api/items/<id>) and Tags and projects…, which opens
   the details dialog (status, tags, projects), as does the same item in the More menu.
   The same actions, and one per status to set, join the page's command list (bn.addCommand in report.js), so the
   page's palette offers them; Cmd+K (Ctrl+K) while focus is in the app opens that palette too.
   The page syncs its own comments between devices (review-sync.js, which the server puts into its head).
   The page fires tidemark:item when its entry in the list may have changed (an export or a delivery marked it sent,
   a live update showed the agent's revision, which makes a Sent page Open again); the app reloads the list on it.
   What the app adds inside the page (reader.css, text size, pinch, tap to hide the bar) is src/lib/reader-page.ts.
   Hide the bar (the menu item, Esc, a tap on the text with a touch screen) slides the page's bar away.
   An ordinary link in the page that takes the frame to another page of the library (a relative link) moves the route
   to that page in place (history.replaceState: the frame's navigation has made the history entry), so the title, the
   bar and Copy link follow it; the frame is made again only for a route it does not show already (a link of the app,
   Back over a route the app set), so following, Back and Forward load each page once.
   An earlier round and a compare view (?round=, ?compare=) have a route of their own: the app takes the click on a link
   to one, or from one back to the page, and sets the route (viewLink in router.ts).
   #/l/<slug>, the old lesson reader's route, is read as #/r/lessons/<slug>/ (router.ts): the server redirects the frame.
   "Download for offline" saves the page with its template files and images in the service worker's cache. */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { BookmarkMinusIcon, BookmarkPlusIcon, CloudDownloadIcon, HouseIcon, LinkIcon, ListMinusIcon, ListPlusIcon, MoreHorizontalIcon, PrinterIcon, RotateCwIcon } from 'lucide-react'
import { toast } from 'sonner'
import { rootUrl, SETTABLE, STATUSES, type Item, type Status } from '@/lib/api'
import { onMac } from '@/lib/device'
import { copyText, useIsDesktop } from '@/lib/hooks'
import { prefetchPages } from '@/lib/offline'
import { barCommands } from '@/lib/page-commands'
import { applyScale, dressPage, SCALE_MAX, SCALE_MIN, SCALE_STEP, printKey, setPageFocus, topAnchor, useTextScale, type PageHooks } from '@/lib/reader-page'
import { bindPageTheme, borrowPageTokens } from '@/lib/theme'
import { appHash, framePage, hereUrl, navigate, pageHash, samePage, showsPage, viewLink } from '@/lib/router'
import { useStore } from '@/lib/store'
import { onList, type TagList } from '@/lib/tags'
import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { IconTip, STATUS_LABEL } from '@/components/bits'
import { DetailsDialog, StatusMenu, TagsButton } from '@/components/lesson-meta'
import { ThemeMenuItem } from '@/components/theme-toggle'

const ICON = {
  back: '<path d="M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8"/><path d="M3 10a2 2 0 0 1 .709-1.528l7-6a2 2 0 0 1 2.582 0l7 6A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>', // lucide house
  print: '<path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><path d="M6 9V3a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v6"/><rect x="6" y="14" width="12" height="8" rx="1"/>',
  download: '<path d="M12 13v8l-4-4"/><path d="m12 21 4-4"/><path d="M4.393 15.269A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.436 8.284"/>',
  hide: '<path d="M15 3h6v6"/><path d="m21 3-7 7"/><path d="m3 21 7-7"/><path d="M9 21H3v-6"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
  earlier: '<path d="m15 18-6-6 6-6"/>',
  later: '<path d="m9 18 6-6-6-6"/>',
  readOn: '<path d="M12 7v6"/><path d="M15 10H9"/><path d="M17 3a2 2 0 0 1 2 2v15a1 1 0 0 1-1.496.868l-4.512-2.578a2 2 0 0 0-1.984 0l-4.512 2.578A1 1 0 0 1 5 20V5a2 2 0 0 1 2-2z"/>', // lucide bookmark-plus
  readOff: '<path d="M15 10H9"/><path d="M17 3a2 2 0 0 1 2 2v15a1 1 0 0 1-1.496.868l-4.512-2.578a2 2 0 0 0-1.984 0l-4.512 2.578A1 1 0 0 1 5 20V5a2 2 0 0 1 2-2z"/>', // lucide bookmark-minus
  taskOn: '<path d="M16 5H3"/><path d="M11 12H3"/><path d="M16 19H3"/><path d="M18 9v6"/><path d="M21 12h-6"/>', // lucide list-plus
  taskOff: '<path d="M16 5H3"/><path d="M11 12H3"/><path d="M16 19H3"/><path d="M21 12h-6"/>', // lucide list-minus
  tag: '<path d="M12.586 2.586A2 2 0 0 0 11.172 2H4a2 2 0 0 0-2 2v7.172a2 2 0 0 0 .586 1.414l8.704 8.704a2.426 2.426 0 0 0 3.42 0l6.58-6.58a2.426 2.426 0 0 0 0-3.42z"/><circle cx="7.5" cy="7.5" r=".5" fill="currentColor"/>',
}

/** Save one page for offline reading, with a toast saying what it cost. */
async function downloadForOffline(url: string) {
  const id = toast.loading('Saving the page for offline reading…')
  try {
    const r = await prefetchPages([url])
    const kb = Math.round(r.bytes / 1024)
    if (r.skipped.length || r.failed.length) toast.warning('Saved in part', { id, description: `${r.skipped.length + r.failed.length} files missing, ${kb} kB saved` })
    else toast.success('Saved for offline reading', { id, description: `${r.pages + r.files} new files, ${kb} kB` })
  } catch (e) {
    toast.error((e as Error).message, { id })
  }
}

/* the status dot of the page bar, drawn with the page's own tokens */
const DOT: Record<Status, string> = {
  open: 'border:1.5px solid var(--accent, currentColor)',
  sent: 'border:1.5px solid var(--primary, currentColor);background:radial-gradient(var(--primary, currentColor) 0 1px,transparent 1.5px)',
  done: 'background:var(--primary, currentColor)',
  archived: 'background:var(--muted, #999);opacity:.6',
}

const BAR_CSS = `
.bn-app-back { margin-left: -.55rem; color: var(--muted); text-decoration: none; }
.bn-app-back:hover { color: var(--ink); }
.bn-app-sep { flex: none; width: 1px; height: 1.25rem; margin: 0 .15rem; background: var(--line); }
a.bn-btn { text-decoration: none; }
.bn-app-status { gap: .4rem; font-size: .8rem; }
.bn-app-status[aria-expanded="true"] { background: var(--surface-2); border-color: var(--line); }
.bn-app-dot { display: inline-block; width: 7px; height: 7px; border-radius: 50%; flex: none; box-sizing: border-box; }
.bn-app-st-wrap { position: relative; flex: none; display: inline-flex; }
.bn-menu.bn-app-st-menu { min-width: 12.5rem; }
.bn-app-st-menu .bn-app-dot { margin: 0 4.5px; } /* as wide as an item's 16px icon */
@media (max-width: 720px) { .bn-app-back { margin-left: -.35rem; } .bn-app-sep { display: none; } }
@media (max-width: 720px) { .bn-bar-in > .bn-app-print, .bn-bar-in > .bn-app-download { display: none; } }
.bn-app-ts { display: flex; align-items: center; gap: .15rem; padding: .2rem .35rem .2rem .7rem; font-size: .84rem; }
.bn-app-ts .t { flex: 1; }
.bn-app-ts button { font: inherit; font-size: .8rem; font-weight: 500; color: var(--ink); background: none; border: 0;
  border-radius: 6px; min-width: 2rem; height: 1.75rem; cursor: pointer; font-variant-numeric: tabular-nums; }
.bn-app-ts button:hover:not(:disabled), .bn-app-ts button:focus-visible { background: var(--surface-2); outline: none; }
.bn-app-ts button:disabled { opacity: .4; cursor: default; }
.bn-app-ts .bn-app-ts-val { min-width: 2.75rem; color: var(--muted); font-weight: 400; }
`

interface BarActions {
  back: string
  status?: Status
  setStatus?: (s: Status) => void
  details?: () => void
  reading?: { on: boolean; toggle: () => void }
  tasks?: { on: boolean; toggle: () => void }
  download?: () => void
  copy?: () => void
  print: () => void
  hide?: () => void
  scale?: (f: number) => void
  earlier?: Item
  later?: Item
}

/** The text size row of the page's More menu: A−, the size (a click resets it), A+; it keeps the menu open. */
function showScale(d: Document, s: number) {
  const val = d.getElementById('bn-app-ts-val')
  if (val) val.textContent = `${Math.round(s * 100)}%`
  const less = d.getElementById('bn-app-ts-less') as HTMLButtonElement | null
  const more = d.getElementById('bn-app-ts-more') as HTMLButtonElement | null
  if (less) less.disabled = s <= SCALE_MIN + 0.001
  if (more) more.disabled = s >= SCALE_MAX - 0.001
}

/** The status button and its menu, drawn as the page's More menu (.bn-menu, .bn-mi): the settable statuses other than
    the current one, each with its dot, then Tags and projects…, which opens the details dialog. Arrows, Home and End
    move, Esc gives the focus back to the button, Tab and a click outside close; choosing closes the menu first and
    leaves the focus on the button, which the bar mounted for the new status takes over. Esc closes it wherever the
    focus is (a clicked button keeps none on a Mac or iPad), as does the focus moving out; it and the More menu close
    each other, so one is open at a time. */
function mountStatus(d: Document, cur: Status, set: (s: Status) => void, details: () => void, put: (n: Element) => void, focused: boolean) {
  const wrap = d.createElement('span')
  wrap.className = 'bn-app-st-wrap'
  wrap.setAttribute('data-app-ui', '')
  const st = d.createElement('button')
  st.type = 'button'
  st.className = 'bn-btn bn-app-status'
  st.setAttribute('aria-label', `Status: ${STATUS_LABEL[cur]}`)
  st.setAttribute('aria-haspopup', 'menu')
  st.setAttribute('aria-expanded', 'false')
  st.setAttribute('aria-controls', 'bn-app-st-menu')
  st.title = 'Status, tags and projects'
  st.innerHTML = `<span class="bn-app-dot" style="${DOT[cur]}"></span><span class="lbl">${STATUS_LABEL[cur]}</span>`
  const menu = d.createElement('div')
  menu.className = 'bn-menu bn-app-st-menu'
  menu.id = 'bn-app-st-menu'
  menu.setAttribute('role', 'menu')
  menu.setAttribute('aria-label', 'Status')
  menu.hidden = true
  const mi = (html: string, run: () => void) => {
    const b = d.createElement('button')
    b.type = 'button'
    b.className = 'bn-mi'
    b.setAttribute('role', 'menuitem')
    b.innerHTML = html
    b.addEventListener('click', () => {
      open(false)
      st.focus({ preventScroll: true })
      run()
    })
    menu.appendChild(b)
  }
  for (const s of SETTABLE.filter((s) => s !== cur)) mi(`<span class="bn-app-dot" style="${DOT[s]}"></span><span class="t">${STATUS_LABEL[s]}</span>`, () => set(s))
  menu.insertAdjacentHTML('beforeend', '<div class="bn-menu-sep" role="separator"></div>')
  mi(`<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${ICON.tag}</svg><span class="t">Tags and projects…</span>`, details)
  const items = () => [...menu.querySelectorAll<HTMLElement>('.bn-mi')]
  const moreMenu = d.getElementById('bn-menu')
  function open(on: boolean, focusAt?: number) {
    menu.hidden = !on
    st.setAttribute('aria-expanded', String(on))
    if (on && moreMenu && !moreMenu.hidden) {
      moreMenu.hidden = true
      d.getElementById('bn-more')?.setAttribute('aria-expanded', 'false')
    }
    const its = items()
    if (on && focusAt != null) its[focusAt < 0 ? its.length - 1 : 0].focus({ preventScroll: true })
  }
  st.addEventListener('click', () => open(!!menu.hidden))
  st.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      open(true, e.key === 'ArrowUp' ? -1 : 0)
    } else if (e.key === 'Escape' && !menu.hidden) {
      e.preventDefault()
      e.stopPropagation()
      open(false)
    }
  })
  menu.addEventListener('keydown', (e) => {
    const its = items()
    const i = its.indexOf(d.activeElement as HTMLElement)
    const k = e.key
    if (k === 'Escape') {
      e.preventDefault()
      e.stopPropagation()
      open(false)
      st.focus({ preventScroll: true })
    } else if (k === 'Tab') open(false)
    else if (k === 'ArrowDown' || k === 'ArrowUp' || k === 'Home' || k === 'End') {
      e.preventDefault()
      e.stopPropagation()
      const j = k === 'Home' ? 0 : k === 'End' || (i === -1 && k === 'ArrowUp') ? its.length - 1 : (i + (k === 'ArrowDown' ? 1 : -1) + its.length) % its.length
      its[j].focus({ preventScroll: true })
    }
  })
  const outside = (e: MouseEvent) => {
    if (!wrap.isConnected) return d.removeEventListener('click', outside)
    if (!menu.hidden && !wrap.contains(e.target as Node)) open(false)
  }
  d.addEventListener('click', outside)
  const esc = (e: KeyboardEvent) => {
    if (!wrap.isConnected) return d.removeEventListener('keydown', esc)
    if (e.key === 'Escape' && !menu.hidden) {
      e.preventDefault()
      open(false)
    }
  }
  d.addEventListener('keydown', esc)
  wrap.addEventListener('focusout', (e) => {
    const to = e.relatedTarget as Node | null
    if (to && !wrap.contains(to)) open(false)
  })
  if (moreMenu)
    new MutationObserver((_, ob) => {
      if (!wrap.isConnected) return ob.disconnect()
      if (!moreMenu.hidden && !menu.hidden) open(false)
    }).observe(moreMenu, { attributes: true, attributeFilter: ['hidden'] })
  wrap.append(st, menu)
  put(wrap)
  if (focused) st.focus({ preventScroll: true })
}

interface PageBn {
  addCommand?: (c: ReturnType<typeof barCommands>[number]) => () => void
  palette?: { open: (o?: { onCancel?: () => void }) => boolean }
  leader?: () => boolean
}
const pageBn = (w: Window | null | undefined) => (w as (Window & { bn?: PageBn }) | null | undefined)?.bn

/* the commands each page document got from the app, removed before mountBar adds them again */
const added = new WeakMap<Document, (() => void)[]>()

/** The bar's actions in the page's command list, for its palette (a page whose report.js has no bn.addCommand gets none). */
function addCommands(d: Document, a: BarActions) {
  added.get(d)?.forEach((remove) => remove())
  const bn = pageBn(d.defaultView)
  if (!bn?.addCommand) return
  const go = (hash: string) => () => navigate(hash)
  const step = (x?: Item) => (x ? { title: x.title, go: go(pageHash(x.url)) } : undefined)
  const status = a.status
  const list = barCommands({
    back: go(a.back),
    copy: a.copy,
    scale: a.scale && { now: () => useTextScale.getState().scale, step: SCALE_STEP, min: SCALE_MIN, max: SCALE_MAX, set: a.scale },
    earlier: step(a.earlier),
    later: step(a.later),
    download: a.download,
    print: a.print,
    status: status && a.setStatus ? { now: status, settable: SETTABLE, label: STATUS_LABEL, set: a.setStatus as (s: string) => void } : undefined,
    reading: a.reading,
    tasks: a.tasks,
  })
  added.set(d, list.map((c) => bn.addCommand!(c)))
}

/** Back and the status button in the page's own top bar, the app's items in its More menu (Download for offline and
    Print in the bar on a page whose report.js has no menu); false when the page has no such bar. */
function mountBar(d: Document, a: BarActions): boolean {
  const bar = d.querySelector('.bn-bar-in')
  if (!bar) return false
  const stFocused = !!d.activeElement?.closest('.bn-app-st-wrap') // the remounted status button keeps the focus
  bar.querySelectorAll('[data-app-ui]').forEach((n) => n.remove())
  if (!d.getElementById('bn-app-css')) {
    const s = d.createElement('style')
    s.id = 'bn-app-css'
    s.textContent = BAR_CSS
    d.head.appendChild(s)
  }
  const svg = (p: string) => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${p}</svg>`
  const btn = (tag: 'a' | 'button', cls: string, label: string, icon: string, title = label) => {
    const b = d.createElement(tag)
    b.className = `bn-btn ${cls}`
    b.setAttribute('data-app-ui', '')
    b.setAttribute('aria-label', label)
    b.title = title
    b.innerHTML = svg(icon)
    if (tag === 'button') (b as HTMLButtonElement).type = 'button'
    return b
  }
  const back = btn('a', 'bn-app-back', 'Back to the list', ICON.back) as HTMLAnchorElement
  back.href = new URL(a.back, location.href).href
  back.target = '_top'
  back.addEventListener('click', (e) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button) return
    e.preventDefault()
    navigate(a.back)
  })
  bar.insertBefore(back, bar.firstChild)
  /* the status goes before the page's More menu; an older report.js without one gets everything at the end */
  const moreWrap = d.getElementById('bn-more-wrap')
  const put = (n: Element) => (moreWrap && moreWrap.parentNode === bar ? bar.insertBefore(n, moreWrap) : bar.appendChild(n))
  const sep = d.createElement('span')
  sep.className = 'bn-app-sep'
  sep.setAttribute('data-app-ui', '')
  put(sep)
  if (a.details && a.setStatus && a.status && STATUSES.includes(a.status)) mountStatus(d, a.status, a.setStatus, a.details, put, stFocused)
  const menu = d.getElementById('bn-menu-app')
  const item = (tag: 'a' | 'button', cls: string, label: string, icon: string, title?: string) => {
    if (!menu) return btn(tag, cls, label, icon, title)
    const b = d.createElement(tag)
    b.className = `bn-mi ${cls}`
    b.setAttribute('data-app-ui', '')
    b.setAttribute('role', 'menuitem')
    if (title) b.title = title
    b.innerHTML = `${svg(icon)}<span class="t">${label}</span>`
    if (tag === 'button') (b as HTMLButtonElement).type = 'button'
    return b
  }
  const add = (n: Element) => (menu ? menu.appendChild(n) : bar.appendChild(n))
  if (menu && a.details) {
    const tp = item('button', 'bn-app-tags', 'Tags and projects…', ICON.tag)
    tp.addEventListener('click', a.details)
    add(tp)
  }
  if (menu && a.reading) {
    const r = a.reading
    const rl = item('button', 'bn-app-reading', r.on ? 'Remove from reading list' : 'Add to reading list', r.on ? ICON.readOff : ICON.readOn)
    rl.addEventListener('click', r.toggle)
    add(rl)
  }
  if (menu && a.tasks) {
    const t = a.tasks
    const tl = item('button', 'bn-app-tasks', t.on ? 'Remove from task list' : 'Add to task list', t.on ? ICON.taskOff : ICON.taskOn)
    tl.addEventListener('click', t.toggle)
    add(tl)
  }
  if (menu && a.scale) {
    const set = a.scale
    const row = d.createElement('div')
    row.className = 'bn-app-ts'
    row.setAttribute('data-app-ui', '')
    row.setAttribute('role', 'group')
    row.setAttribute('aria-label', 'Text size')
    row.innerHTML =
      '<span class="t">Text size</span>' +
      '<button type="button" id="bn-app-ts-less" aria-label="Smaller text">A−</button>' +
      '<button type="button" id="bn-app-ts-val" class="bn-app-ts-val" aria-label="Reset text size" title="Reset"></button>' +
      '<button type="button" id="bn-app-ts-more" aria-label="Larger text">A+</button>'
    const now = () => useTextScale.getState().scale
    row.querySelector('#bn-app-ts-less')!.addEventListener('click', () => set(now() - SCALE_STEP))
    row.querySelector('#bn-app-ts-val')!.addEventListener('click', () => set(1))
    row.querySelector('#bn-app-ts-more')!.addEventListener('click', () => set(now() + SCALE_STEP))
    menu.appendChild(row)
    showScale(d, now())
  }
  if (menu && a.hide) {
    const hide = item('button', 'bn-app-hide', 'Hide the bar', ICON.hide, 'Hide the bar while reading; Esc or a tap on the text brings it back')
    hide.insertAdjacentHTML('beforeend', '<kbd>Esc</kbd>')
    hide.addEventListener('click', a.hide)
    add(hide)
  }
  for (const [x, label, icon] of [
    [a.earlier, 'Earlier lesson', ICON.earlier],
    [a.later, 'Later lesson', ICON.later],
  ] as const) {
    if (!menu || !x) continue
    const to = item('a', 'bn-app-step', label, icon, x.title) as HTMLAnchorElement
    const hash = pageHash(x.url)
    to.href = new URL(hash, location.href).href
    to.target = '_top'
    to.addEventListener('click', (e) => {
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.button) return
      e.preventDefault()
      navigate(hash)
    })
    add(to)
  }
  if (menu && a.copy) {
    const cp = item('button', 'bn-app-copy', 'Copy link', ICON.link, 'Copy the link to this page in the app')
    cp.addEventListener('click', a.copy)
    add(cp)
  }
  if (a.download) {
    const dl = item('button', 'bn-app-download', 'Download for offline', ICON.download)
    dl.addEventListener('click', a.download)
    add(dl)
  }
  const pr = item('button', 'bn-app-print', 'Print', ICON.print, 'Print the whole page')
  pr.addEventListener('click', a.print)
  add(pr)
  addCommands(d, a)
  return true
}

/** On a phone the app itself must not zoom (a pinch changes the text size instead). */
function useNoPageZoom(on: boolean) {
  useEffect(() => {
    if (!on) return
    const meta = document.querySelector<HTMLMetaElement>('meta[name=viewport]')
    const was = meta?.content
    if (meta) meta.content = 'width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover'
    const stop = (e: Event) => e.preventDefault()
    document.addEventListener('gesturestart', stop, { passive: false } as AddEventListenerOptions)
    return () => {
      if (meta && was) meta.content = was
      document.removeEventListener('gesturestart', stop)
    }
  }, [on])
}

const LS_HINT = 'tl-focus-hint'

const typingIn = (t: EventTarget | null) => {
  const el = t as HTMLElement | null
  return !!el && (/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable)
}

/* The keys that scroll a page with the focus in it: arrows, Page Up and Down, Home, End, Space and Shift+Space. */
const scrollKey = (e: KeyboardEvent) =>
  !e.metaKey && !e.ctrlKey && !e.altKey && (e.key === ' ' || (!e.shiftKey && /^(Arrow(Up|Down|Left|Right)|Page(Up|Down)|Home|End)$/.test(e.key)))

/* Safari, and every browser on an iPhone or iPad */
const inWebKit = navigator.vendor.startsWith('Apple')

/** WebKit glides to the section a page is opened at (the page's smooth scrolling), and what the app adds to the page
    meanwhile can stop it on the way: once loaded, the page jumps there. Not on Back or a reload, which restore the
    place the reader was at. */
function toSection(w: Window) {
  if (!inWebKit || (w.performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming | undefined)?.type !== 'navigate') return
  let id = w.location.hash.slice(1)
  try {
    id = decodeURIComponent(id)
  } catch {
    /* an id with a % of its own */
  }
  if (id) w.document.getElementById(id)?.scrollIntoView({ behavior: 'instant' })
}

/** The scroll such a key does in the page's window, which a key event made by script does not: what the browser itself
    scrolls. A page is in Chrome seven eighths of the window less its scroll-padding (the page's sticky bar), in WebKit
    four fifths of the whole window (it drops the scroll-padding for a page with a box placed on the window, such as the
    skip link report.js adds), and on macOS, in both, all of that height but 40 px where that is more. A line is 40 px,
    in WebKit on Linux the window's size less its scroll-padding to the power of two thirds. The page's scroll-behavior
    decides whether it glides. An iPad scrolls by the fraction only. */
function scrollAsKey(w: Window, e: KeyboardEvent) {
  const s = w.document.scrollingElement || w.document.documentElement
  const cs = w.getComputedStyle(s)
  const clear = s.clientHeight - (parseFloat(cs.scrollPaddingTop) || 0) - (parseFloat(cs.scrollPaddingBottom) || 0)
  const height = inWebKit ? s.clientHeight : clear
  const page = Math.max(height * (inWebKit ? 0.8 : 0.875), onMac ? height - 40 : 0, 1)
  const line = (size: number) => (inWebKit && navigator.platform.startsWith('Linux') ? Math.floor(Math.max(size, 1) ** (2 / 3)) : 40)
  const k = e.key
  if (k === 'Home' || k === 'End') return w.scrollTo({ top: k === 'Home' ? 0 : s.scrollHeight, behavior: 'auto' })
  const down = line(clear)
  const across = line(s.clientWidth)
  const top = k === 'ArrowDown' ? down : k === 'ArrowUp' ? -down : k === 'PageDown' ? page : k === 'PageUp' ? -page : k === ' ' ? (e.shiftKey ? -page : page) : 0
  const left = k === 'ArrowRight' ? across : k === 'ArrowLeft' ? -across : 0
  w.scrollBy({ top, left, behavior: 'auto' })
}

/* A menu, dialog or figure open in the page, which a scroll key from outside leaves alone. */
const pageCovered = (d: Document) =>
  [].some.call(d.querySelectorAll('[role="menu"],[role="dialog"],[role="alertdialog"],dialog[open],#bn-lightbox'),
    (m: Element) => m.getClientRects().length > 0)

export function PageView({ url, backHash }: { url: string; backHash: string }) {
  const desk = useIsDesktop()
  const pages = useStore((s) => s.pages)
  const page = pages.find((p) => samePage(p.url, url))
  const patchItem = useStore((s) => s.patchItem)
  const src = rootUrl(url.replace(/^\//, ''))
  const frameRef = useRef<HTMLIFrameElement>(null)
  /* The frame's own page and generation: a route the frame does not show already (a link of the app, a lesson link,
     Back over a route the app set) makes a new frame on it; a route that followed the frame keeps it. Before paint,
     so the old frame is never drawn under the new route. */
  const [frame, setFrame] = useState({ src, n: 0 })
  const routeWas = useRef(url)
  useLayoutEffect(() => {
    if (routeWas.current === url) return
    routeWas.current = url
    const w = frameRef.current?.contentWindow
    if (!showsPage(w, url)) setFrame((f) => ({ src, n: f.n + 1 }))
    else if (url.includes('#')) w!.location.replace(w!.location.href.split('#')[0] + url.slice(url.indexOf('#'))) // another section of it
  }, [url, src])
  /* where the frame's page was when it went away, and the length of the history then */
  const left = useRef({ href: '', entries: 0 })
  const [ready, setReady] = useState(false)
  const [title, setTitle] = useState('')
  const [details, setDetails] = useState(false)
  /* null while loading, true once the page's own bar carries the app's buttons, false for a page without one */
  const [merged, setMerged] = useState<boolean | null>(null)
  const shown = page?.title || title || decodeURIComponent(url.split(/[?#]/)[0].split('/').pop() || '')

  /* a lesson steps to the lesson written before or after it */
  const lessons = useMemo(() => pages.filter((p) => p.slug).sort((a, b) => (b.created || '').localeCompare(a.created || '') || (b.slug || '').localeCompare(a.slug || '')), [pages])
  const li = page?.slug ? lessons.findIndex((p) => p.url === page.url) : -1
  const earlier = li >= 0 ? lessons[li + 1] : undefined
  const later = li > 0 ? lessons[li - 1] : undefined

  const coarse = typeof matchMedia === 'function' && matchMedia('(pointer: coarse)').matches
  useNoPageZoom(!desk || coarse)

  const doc = useCallback(() => {
    try {
      const d = frameRef.current?.contentDocument
      return d && d.URL !== 'about:blank' ? d : null
    } catch {
      return null
    }
  }, [])

  /* Hide the bar: the page's own bar slides away (reader.css, html.tl-focus); a hint says how to get it back, once */
  const focusRef = useRef(false)
  const [hint, setHint] = useState(false)
  const setFocus = useCallback(
    (on: boolean) => {
      if (focusRef.current === on) return
      focusRef.current = on
      setPageFocus(doc(), on)
      if (!on) return setHint(false)
      let seen = false
      try {
        seen = !!localStorage.getItem(LS_HINT)
        localStorage.setItem(LS_HINT, '1')
      } catch {
        seen = true
      }
      if (!seen) setHint(true)
    },
    [doc],
  )
  useEffect(() => {
    if (!hint) return
    const t = setTimeout(() => setHint(false), 2800)
    return () => clearTimeout(t)
  }, [hint])
  // what the page calls back: a tap on the text, Esc
  const setFocusRef = useRef(setFocus)
  setFocusRef.current = setFocus
  const pageHooks = useRef<PageHooks>({
    focus: () => focusRef.current,
    tap: () => setFocusRef.current(!focusRef.current),
    esc: () => setFocusRef.current(!focusRef.current),
    print: () => {
      try {
        frameRef.current!.contentWindow!.print()
      } catch {
        window.print() /* an earlier round or a compare view: sandboxed, its window is closed to the app */
      }
    },
    open: (href, from) => {
      const to = viewLink(href, from)
      if (to) navigate(pageHash(to))
      return !!to
    },
  }).current

  // A compare view, whose window is closed to the app, sends the address of such a link instead (report.js)
  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      if (e.source && e.source === frameRef.current?.contentWindow && typeof e.data?.tidemarkOpen === 'string') pageHooks.open(e.data.tidemarkOpen, src)
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [src, pageHooks])

  // Cmd+P (Ctrl+P) in the app: the page's own print, as the page asks for with the focus in it
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!printKey(e)) return
      e.preventDefault()
      pageHooks.print()
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [pageHooks])

  // Esc in the app (the page sends its own): hide or show the bar, unless a menu or dialog takes it
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.metaKey || e.ctrlKey || e.altKey || typingIn(e.target)) return
      if (document.querySelector('[role="dialog"],[role="alertdialog"],[role="menu"],[data-slot="popover-content"]')) return
      setFocus(!focusRef.current)
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [setFocus])

  // Cmd+K (Ctrl+K) in the app, outside the page: the page's command palette, which gives focus back on Esc
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.isComposing || !(e.metaKey || e.ctrlKey) || e.altKey || e.shiftKey) return
      if (e.key.toLowerCase() !== 'k' && e.code !== 'KeyK') return
      if (document.querySelector('[role="dialog"],[role="alertdialog"],[role="menu"],[data-slot="popover-content"]')) return
      let w: Window | null | undefined
      try {
        w = frameRef.current?.contentWindow
        if (!pageBn(w)?.palette) return
      } catch {
        return /* another origin */
      }
      e.preventDefault()
      const prev = document.activeElement as HTMLElement | null
      const frame = frameRef.current
      w!.focus()
      /* The page gives focus back only inside its own document; out here the iframe would keep it, so the element
         that had it takes it again, or (the body had it) the iframe lets go and the app's window takes it. */
      const back = () => {
        if (prev && prev !== document.body && document.contains(prev)) prev.focus()
        if (document.activeElement === frame) {
          frame?.blur()
          window.focus()
        }
      }
      pageBn(w)!.palette!.open({ onCancel: back })
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [])

  // Space in the app with nothing focused or open (as when a page has just opened): the page's leader keys, which
  // start only with its Vim keys on; the page takes the focus, so the next keys go to it
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== ' ' || e.isComposing || e.metaKey || e.ctrlKey || e.altKey || e.shiftKey) return
      if (e.target !== document.body) return
      if (document.querySelector('[role="dialog"],[role="alertdialog"],[role="menu"],[data-slot="popover-content"]')) return
      let w: Window | null | undefined
      try {
        w = frameRef.current?.contentWindow
        if (!pageBn(w)?.leader?.()) return
      } catch {
        return /* another origin */
      }
      e.preventDefault()
      w!.focus()
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [])

  // Any other key (a character or Enter, bare or with Shift, or a chord with Cmd, Ctrl or Alt) in the app with nothing
  // focused or open, as when a page has just opened and the app's window still has the focus: the page gets the key (j
  // and k move its cursor, / searches, Mod+Shift+E picks) and, when it used it, takes the focus, so the next keys go to
  // it; a key the page does not use leaves the focus in the app and, a chord, its default to the browser (Cmd+L).
  // A key that scrolls the page when it has the focus (an arrow, Page Down, Space with no leader sequence) and that
  // the page did not use scrolls it as the key would have, and the page takes the focus; not while a menu, dialog or
  // figure is open in the page.
  // The app keeps its own keys: Esc, Space with Vim keys (above), Cmd+K (Ctrl+K), and Tab, which moves the focus.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.isComposing || e.defaultPrevented || e.target !== document.body) return
      const scroll = scrollKey(e)
      if (e.metaKey || e.ctrlKey || e.altKey) {
        if (/^(Shift|Control|Alt|AltGraph|Meta|CapsLock|Escape|Tab|Dead|Process|Unidentified)$/.test(e.key)) return
        if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && (e.key.toLowerCase() === 'k' || e.code === 'KeyK')) return
      } else if (!scroll && (e.key === ' ' || (e.key.length !== 1 && e.key !== 'Enter'))) return
      if (document.querySelector('[role="dialog"],[role="alertdialog"],[role="menu"],[data-slot="popover-content"]')) return
      let w: (Window & { KeyboardEvent: typeof KeyboardEvent }) | null | undefined
      try {
        w = frameRef.current?.contentWindow as typeof w
        if (!pageBn(w)) return
      } catch {
        return /* another origin */
      }
      const d = w!.document
      const k = new w!.KeyboardEvent('keydown', {
        key: e.key, code: e.code, shiftKey: e.shiftKey, metaKey: e.metaKey, ctrlKey: e.ctrlKey, altKey: e.altKey,
        repeat: e.repeat, location: e.location, bubbles: true, cancelable: true,
      })
      ;(d.activeElement || d.body).dispatchEvent(k)
      if (!k.defaultPrevented && (!scroll || typingIn(d.activeElement) || pageCovered(d))) return
      e.preventDefault()
      w!.focus()
      if (!k.defaultPrevented) scrollAsKey(w!, e)
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [])

  const onScale = useCallback(
    (f: number) => {
      const d = doc()
      const v = Math.min(SCALE_MAX, Math.max(SCALE_MIN, Math.round(f * 20) / 20))
      if (d) applyScale(d, v, topAnchor(d))
      useTextScale.getState().set(v)
    },
    [doc],
  )
  const scale = useTextScale((s) => s.scale)
  useEffect(() => {
    const d = doc()
    if (d) showScale(d, scale)
  }, [scale, doc])

  // dress the page as soon as it exists (not only at load, which waits for every image)
  useEffect(() => {
    if (ready) return
    let raf = 0
    const until = Date.now() + 20000
    const tick = () => {
      const d = doc()
      if (d && d.documentElement) dressPage(d, pageHooks)
      if (Date.now() < until) raf = requestAnimationFrame(tick)
    }
    tick()
    return () => cancelAnimationFrame(raf)
  }, [ready, doc, pageHooks])

  useEffect(() => {
    document.title = `${shown} · Tidemark`
  }, [shown])
  useEffect(() => {
    setFocus(false)
  }, [url, setFocus])
  useEffect(() => {
    setReady(false)
    setMerged(null)
  }, [frame.n])
  useEffect(() => () => borrowPageTokens(null), [])

  /* the page's bar learns the path, the status and the tags once the list has loaded, and follows their changes */
  const reading = !!page && onList('reading', page)
  const tasks = !!page && onList('tasks', page)
  const toggle = (l: TagList) => () => {
    if (page) void useStore.getState().setOnList(l, page.id, !onList(l, page)).catch(() => {})
  }
  const toggleReading = toggle('reading')
  const toggleTasks = toggle('tasks')
  const copy = async () => ((await copyText(hereUrl(pageHash(url)))) ? toast.success('Link copied') : toast.error('Could not copy'))
  const download = () => void downloadForOffline(page?.url ?? url.split('#')[0])
  const actions: BarActions = {
    back: backHash,
    status: page?.status,
    setStatus: page ? (s) => void patchItem(page.id, { status: s }).catch(() => {}) : undefined,
    details: page ? () => setDetails(true) : undefined,
    reading: page ? { on: reading, toggle: toggleReading } : undefined,
    tasks: page ? { on: tasks, toggle: toggleTasks } : undefined,
    download,
    copy,
    print: pageHooks.print,
    hide: () => setFocus(true),
    scale: onScale,
    earlier,
    later,
  }
  const actionsRef = useRef(actions)
  actionsRef.current = actions
  /* before paint, so a page the route has just followed never shows the previous page's status */
  useLayoutEffect(() => {
    const d = frameRef.current?.contentDocument
    if (merged && d) mountBar(d, actionsRef.current)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [merged, url, page?.url, page?.status, reading, tasks, backHash, earlier?.url, later?.url])

  return (
    <div className="fixed inset-0 flex flex-col bg-background pt-[var(--safe-top)]">
      {merged === null ? (
        <IconTip label="Back to the list" side="bottom">
          <Button variant="ghost" size="icon" asChild className="absolute top-[calc(var(--safe-top)+0.5rem)] left-1.5 z-30 desk:size-7">
            <a href={backHash} aria-label="Back to the list">
              <HouseIcon className="size-5 desk:size-4" />
            </a>
          </Button>
        </IconTip>
      ) : null}
      {merged === false ? (
      <header className="relative z-20 shrink-0 border-b bg-card">
        <div className="flex h-[3.25rem] items-center gap-1 px-1.5 desk:h-12 desk:gap-1.5 desk:px-2">
          <IconTip label="Back to the list" side="bottom">
            <Button variant="ghost" size="icon" asChild className="shrink-0 desk:size-7">
              <a href={backHash} aria-label="Back to the list">
                <HouseIcon className="size-5 desk:size-4" />
              </a>
            </Button>
          </IconTip>
          <div className="min-w-0 flex-1">
            <div className="truncate text-[14px] leading-tight font-semibold tracking-[-0.01em] desk:text-[13.5px]" title={shown}>
              {shown}
            </div>
            {page ? (
              <div className="mt-0.5 truncate font-mono text-[11px] text-muted-foreground" title={page.path}>
                {page.path}
              </div>
            ) : null}
          </div>
          {page ? (
            <>
              <TagsButton item={page} className="shrink-0" />
              <StatusMenu item={page} className="shrink-0" />
            </>
          ) : null}
          <DropdownMenu>
            <IconTip label="More" side="bottom">
              <DropdownMenuTrigger asChild>
                <Button variant="ghost" size="icon" className="shrink-0 desk:size-7" aria-label="More">
                  <MoreHorizontalIcon className="size-[18px] desk:size-4" />
                </Button>
              </DropdownMenuTrigger>
            </IconTip>
            <DropdownMenuContent align="end" className="w-56">
              <ThemeMenuItem />
              <DropdownMenuSeparator />
              {page ? (
                <DropdownMenuItem onSelect={toggleReading}>
                  {reading ? <BookmarkMinusIcon /> : <BookmarkPlusIcon />} {reading ? 'Remove from reading list' : 'Add to reading list'}
                </DropdownMenuItem>
              ) : null}
              {page ? (
                <DropdownMenuItem onSelect={toggleTasks}>
                  {tasks ? <ListMinusIcon /> : <ListPlusIcon />} {tasks ? 'Remove from task list' : 'Add to task list'}
                </DropdownMenuItem>
              ) : null}
              <DropdownMenuItem onSelect={copy}>
                <LinkIcon /> Copy link
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={download}>
                <CloudDownloadIcon /> Download for offline
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => setTimeout(pageHooks.print)}>
                <PrinterIcon /> Print
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => setFrame((f) => ({ src, n: f.n + 1 }))}>
                <RotateCwIcon /> Reload the page
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </header>
      ) : null}
      <div className="relative min-h-0 flex-1 bg-background pb-[var(--safe-bottom)]">
        <div className={cn('pointer-events-none absolute inset-x-0 top-0 z-10 h-0.5 overflow-hidden transition-opacity', ready ? 'opacity-0' : 'opacity-100')}>
          <div className="h-full w-1/3 animate-[tl-load_1.1s_ease-in-out_infinite] bg-primary/60" />
        </div>
        <iframe
          key={frame.n}
          ref={frameRef}
          src={frame.src}
          title={shown}
          allow="clipboard-write"
          className="absolute inset-0 size-full border-0"
          onLoad={() => {
            /* a compare view or another site: Back from it is no return over a permanent link (below) */
            const closed = () => {
              left.current = { href: '', entries: 0 }
              frameRef.current?.contentWindow?.postMessage('tidemark:reader', '*') // a compare view then sends its links
              setMerged(false)
            }
            try {
              const d = frameRef.current?.contentDocument
              /* an ordinary link took the frame to another page of the library: the route follows it in place */
              const { pages, apps } = useStore.getState()
              const at = d?.defaultView ? framePage(d.defaultView, [...pages, ...apps]) : null
              if (at && !showsPage(d?.defaultView, url)) navigate(apps.some((a) => samePage(a.url, at)) ? appHash(at) : pageHash(at), { replace: true })
              const w = d?.defaultView
              if (w) {
                /* the page's permanent link to itself came back to the page over the server's redirect, which made a
                   history entry of the page it already was: gone again, so one Back leaves the page */
                if (w.location.href === left.current.href && history.length > left.current.entries) history.back()
                w.addEventListener('pagehide', () => { left.current = { href: w.location.href, entries: history.length } })
              }
              if (d) {
                frameRef.current?.contentWindow?.addEventListener('tidemark:item', () => {
                  useStore.getState().loadPages().catch(() => {})
                })
                dressPage(d, pageHooks)
                setMerged(mountBar(d, actionsRef.current))
                if (d.defaultView) toSection(d.defaultView)
                bindPageTheme(d)
                borrowPageTokens(d)
                if (d.title) setTitle(d.title)
                /* bn.liveUpdate rebuilt the page in place after an edit: the app's buttons go into the new bar,
                   and the title may have changed */
                d.defaultView?.addEventListener('tidemark:live-update', () => {
                  setMerged(mountBar(d, actionsRef.current))
                  if (d.title) setTitle(d.title)
                })
              } else closed()
            } catch {
              closed() /* another origin */
            }
            setReady(true)
          }}
        />
      </div>
      <div
        aria-live="polite"
        className={cn(
          'pointer-events-none absolute inset-x-0 bottom-[calc(var(--safe-bottom)+1rem)] z-30 flex justify-center transition-[opacity,translate] duration-200',
          hint ? 'translate-y-0 opacity-100' : 'translate-y-1 opacity-0',
        )}
      >
        {hint ? (
          <span className="rounded-full bg-zinc-900/85 px-3.5 py-1.5 text-[12.5px] font-medium text-white shadow-pop backdrop-blur">
            {desk && !coarse ? 'Press Esc to show the bar' : 'Tap the text to show the bar'}
          </span>
        ) : null}
      </div>
      {page ? <DetailsDialog item={page} open={details} onOpenChange={setDetails} /> : null}
    </div>
  )
}
