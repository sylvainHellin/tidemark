/* Hash routes (kept from the two old front ends):
     #/                 the one list: every page, the tutor's lessons and the pages under the roots, by status and tag
     #/p/<id>           the list of one registry project
     #/unlinked         the list of pages without a project
     #/reading          the reading list: the pages with the tag reading-list
     #/tasks            the task list: the pages with the tag task-list
     #/reports[?area=a]  the list of one area (first folders under a root); without an area, the whole list
     #/l/<slug>         a lesson by its slug (a tutor lesson, or a page with the lesson tag: page-<hash>); goes on to #/r/<url>
     #/r/<url>          read one page in the app, a lesson included (url: its server path, encoded)
     #/new              new lesson: topic, project, shared link inbox   (#/links: old phone tab, same page)
     #/jobs             lesson and revision jobs
     #/add?u=<url>&n=<note>   add a link (iOS Shortcut target), then #/new */
import { useSyncExternalStore } from 'react'
import { APP_ROOT, appRootOf, pageUrl, rootUrl, type Item } from './api'

export type Route =
  | { name: 'home' }
  | { name: 'project'; id: string }
  | { name: 'unlinked' }
  | { name: 'reading' }
  | { name: 'tasks' }
  | { name: 'lesson'; slug: string }
  | { name: 'new' }
  | { name: 'jobs' }
  | { name: 'area'; area: string }
  | { name: 'page'; url: string }
  | { name: 'add'; url: string; note: string }

export function parse(hash: string): Route {
  const h = hash.replace(/^#\/?/, '')
  const [path, qs] = h.split('?')
  const parts = path.split('/').filter(Boolean)
  const dec = (s: string) => {
    try {
      return decodeURIComponent(s)
    } catch {
      return s
    }
  }
  if (parts[0] === 'l' && parts[1]) return { name: 'lesson', slug: dec(parts[1]) }
  if (parts[0] === 'p' && parts[1]) return { name: 'project', id: dec(parts[1]) }
  if (parts[0] === 'r' && parts[1]) return { name: 'page', url: '/' + dec(parts[1]) }
  if (parts[0] === 'unlinked') return { name: 'unlinked' }
  if (parts[0] === 'reading') return { name: 'reading' }
  if (parts[0] === 'tasks') return { name: 'tasks' }
  if (parts[0] === 'new' || parts[0] === 'links') return { name: 'new' }
  if (parts[0] === 'jobs') return { name: 'jobs' }
  if (parts[0] === 'reports') {
    const area = new URLSearchParams(qs || '').get('area') || ''
    return area ? { name: 'area', area } : { name: 'home' }
  }
  if (parts[0] === 'add') {
    const q = new URLSearchParams(qs || '')
    return { name: 'add', url: q.get('u') || q.get('url') || q.get('text') || '', note: q.get('n') || q.get('note') || '' }
  }
  return { name: 'home' }
}

const listeners = new Set<() => void>()
function emit() {
  listeners.forEach((l) => l())
}
window.addEventListener('hashchange', emit)

function subscribe(cb: () => void) {
  listeners.add(cb)
  return () => listeners.delete(cb)
}

export function useHash(): string {
  return useSyncExternalStore(subscribe, () => location.hash)
}

export function navigate(hash: string, opts: { replace?: boolean } = {}) {
  if (opts.replace) {
    history.replaceState(null, '', hash)
    emit()
  } else if (location.hash !== hash) {
    location.hash = hash
  }
}

export const lessonHash = (slug: string) => `#/l/${encodeURIComponent(slug)}`
export const projectHash = (id: string) => `#/p/${encodeURIComponent(id)}`
export const pageHash = (url: string) => `#/r/${encodeURIComponent(url.replace(/^\//, ''))}`
export const readingHash = '#/reading'
export const tasksHash = '#/tasks'
export const areaHash = (area = '') => (area ? `#/reports?area=${encodeURIComponent(area)}` : '#/')
/** Where a page of the list opens: the page reader, for a lesson too. */
export const itemHash = (i: Pick<Item, 'url'>) => pageHash(i.url)

/* The app's own addresses below its root: the app, and the phone entry point */
const SHELL = new Set(['', 'index.html', 'app/', 'app/index.html'])

/** The app opened inside its own reader's frame (a page's link to a permanent link /p/<id>, which the server and the
    offline worker answer with the app's reader route): the reader around it takes the route instead, so its frame
    shows the page under the app's bar, as the list opens it, and never the app itself. True when it did; the app
    then does not start in the frame. */
export function handToReader(): boolean {
  if (window.parent === window) return false
  let up: Location
  try {
    up = window.parent.location
    if (appRootOf(up.href).href !== APP_ROOT.href || !SHELL.has(up.href.split(/[?#]/)[0].slice(APP_ROOT.href.length))) return false
  } catch {
    return false /* another origin */
  }
  const hash = location.hash || '#/'
  const route = parse(hash)
  if (up.hash !== hash) up.hash = hash
  else if (route.name === 'page') { /* the reader is on it already */
    const page = rootUrl(route.url.replace(/^\//, ''))
    /* the page's link to itself: back to the page, so Back afterwards leaves it rather than showing it once more */
    if (document.referrer.split(/[?#]/)[0] === page.split(/[?#]/)[0]) history.back()
    else location.replace(page)
  }
  return true
}

/* a page's address without its fragment, its folder's index.html as the folder */
const pageKey = (href: string) => {
  const u = new URL(href)
  return u.origin + u.pathname.replace(/\/index\.html$/, '/') + u.search
}

/** Whether the window shows the page at the reader's url (#/r/<url>), whatever its fragment. */
export function showsPage(w: Window | null | undefined, url: string): boolean {
  try {
    return !!w && pageKey(w.location.href) === pageKey(rootUrl(url.replace(/^\//, '')))
  } catch {
    return false /* another origin */
  }
}

/** The url the reader's route names (#/r/<url>) for the page its frame w shows, once an ordinary link in a page has
    taken the frame there: the list's url for a page it has, else the page's path for a page with report.js (one
    written after the list was loaded). Null for anything else, which leaves the route alone: a document of another
    origin, outside the app's root or not HTML, the app itself (a permanent link, handToReader), a page neither in the
    list nor with report.js (the server's error page). */
export function framePage(w: Window, pages: Pick<Item, 'url'>[]): string | null {
  let u: URL
  try {
    if (w.document.contentType !== 'text/html') return null
    u = new URL(w.location.href)
  } catch {
    return null /* another origin */
  }
  const href = u.origin + u.pathname + u.search
  if (!href.startsWith(APP_ROOT.href)) return null
  const rel = u.pathname.slice(new URL(APP_ROOT.href).pathname.length)
  if (SHELL.has(rel) || rel.startsWith('p/')) return null
  const known = pages.find((p) => pageKey(pageUrl(p)) === pageKey(href))
  if (known) return known.url
  if (!(w as Window & { bn?: unknown }).bn) return null
  try {
    return '/' + decodeURIComponent(rel) + u.search
  } catch {
    return null
  }
}

/** Absolute link to a route of this app (for "Copy link"). */
export const hereUrl = (hash: string) => location.origin + location.pathname + hash
