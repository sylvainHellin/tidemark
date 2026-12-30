/* Hash routes (kept from the two old front ends):
     #/                 the one list: every page under the roots, by status and tag
     #/p/<id>           the list of one registry project
     #/unlinked         the list of pages without a project
     #/reading          the reading list: the pages with the tag reading-list
     #/tasks            the task list: the pages with the tag task-list
     #/lessons          the lessons: the pages with the tag lesson
     #/reports[?area=a]  the list of one area (first folders under a root); without an area, the whole list
     #/l/<slug>         an old link to a lesson: read as #/r/ of its old address /lessons/<slug>/, which the server resolves
     #/app/<url>        a page that is an app of its own (tidemark-kind app), under a bar with only its title
     #/r/<url>          read one page in the app, a lesson included (url: its server path, encoded, with the query and
                        the section it was opened with). A browser tab that opens a page's own address, its permanent
                        link /p/<id> or an old lesson address comes here (app.py INTO_APP, sw.js intoApp)
   Any other route shows the one list, #/new, #/links, #/jobs and #/add of the old screens too. */
import { useSyncExternalStore } from 'react'
import { APP_ROOT, appRootOf, pageUrl, rootUrl, type Item } from './api'

export type Route =
  | { name: 'home' }
  | { name: 'project'; id: string }
  | { name: 'unlinked' }
  | { name: 'reading' }
  | { name: 'tasks' }
  | { name: 'lessons' }
  | { name: 'area'; area: string }
  | { name: 'page'; url: string }
  | { name: 'app'; url: string }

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
  if (parts[0] === 'l' && parts[1]) return { name: 'page', url: `/lessons/${encodeURIComponent(dec(parts[1]))}/${qs ? `?${qs}` : ''}` }
  if (parts[0] === 'p' && parts[1]) return { name: 'project', id: dec(parts[1]) }
  if (parts[0] === 'r' && parts[1]) return { name: 'page', url: '/' + dec(parts[1]) }
  if (parts[0] === 'app' && parts[1]) return { name: 'app', url: '/' + dec(parts[1]) }
  if (parts[0] === 'unlinked') return { name: 'unlinked' }
  if (parts[0] === 'reading') return { name: 'reading' }
  if (parts[0] === 'tasks') return { name: 'tasks' }
  if (parts[0] === 'lessons') return { name: 'lessons' }
  if (parts[0] === 'reports') {
    const area = new URLSearchParams(qs || '').get('area') || ''
    return area ? { name: 'area', area } : { name: 'home' }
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

export const projectHash = (id: string) => `#/p/${encodeURIComponent(id)}`
export const pageHash = (url: string) => `#/r/${encodeURIComponent(url.replace(/^\//, ''))}`
export const appHash = (url: string) => `#/app/${encodeURIComponent(url.replace(/^\//, ''))}`
export const readingHash = '#/reading'
export const tasksHash = '#/tasks'
export const lessonsHash = '#/lessons'
export const areaHash = (area = '') => (area ? `#/reports?area=${encodeURIComponent(area)}` : '#/')
/** Where a page of the list opens: the page reader, for a lesson too. */
export const itemHash = (i: Pick<Item, 'url'>) => pageHash(i.url)

/* The app's own addresses below its root: the app, and the phone entry point */
const SHELL = new Set(['', 'index.html', 'app/', 'app/index.html'])

/** The app opened inside its own reader's frame (a page's link to an address of the app, as Copy link gives it):
    the reader around it takes the route instead, so its frame shows the page under the app's bar, as the list opens
    it, and never the app itself. True when it did; the app then does not start in the frame. */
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

/** Whether two server paths name one page, whatever their query, their section, their encoding and a folder's index.html. */
export const samePage = (a: string, b: string) => pathOf(a) === pathOf(b)
const pathOf = (url: string) => {
  const p = url.split(/[?#]/)[0].replace(/\/index\.html$/, '/')
  try {
    return decodeURIComponent(p)
  } catch {
    return p
  }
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

/** The url of a link that leads to an earlier round or a compare view of a page (?round=, ?compare=), or from one back
    to its page; null for any other. from: the address of the document the link is in. The app opens these by a route of
    their own, since a compare view is closed to it: it could not follow the frame there. */
export function viewLink(href: string, from: string): string | null {
  if (!href.startsWith(APP_ROOT.href) || href.split('#')[0] === from.split('#')[0]) return null // a section of the same document
  const view = (u: string) => /[?&](round|compare)=/.test(u.split('#')[0])
  if (!view(href) && !(view(from) && samePage(href, from))) return null
  return '/' + href.slice(APP_ROOT.href.length)
}

/** The route for a link that a compare view hands to the app: the reader on that address, or the route the link names
    when it leads to the app itself; null for an address outside the app's root. */
export function linkHash(href: string): string | null {
  if (!href.startsWith(APP_ROOT.href)) return null
  const rel = href.slice(APP_ROOT.href.length)
  return SHELL.has(rel.split(/[?#]/)[0]) ? new URL(href).hash || '#/' : pageHash('/' + rel)
}

/** The url the reader's route names (#/r/<url>) for the page its frame w shows, once an ordinary link in a page has
    taken the frame there: the list's url for a page it has, else the page's path for a page with report.js (one
    written after the list was loaded) and, with any, for every HTML file the server has (a mockup, part of the page that
    links it). Null for anything else, which leaves the route alone: a document of another origin, outside the app's
    root or not HTML, the app itself (handToReader), an error page of the server or the offline worker, a permanent
    link that leads nowhere. The section the frame was opened at stays in the url. */
export function framePage(w: Window, pages: Pick<Item, 'url'>[], any = false): string | null {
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
  if (SHELL.has(rel)) return null
  const known = pages.find((p) => pageKey(pageUrl(p)) === pageKey(href))
  if (known) return known.url + u.hash
  /* the error pages are known by their titles: WebKit does not tell a page its status */
  if (!(w as Window & { bn?: unknown }).bn && (!any || rel.startsWith('p/') || ['Error response', 'Offline'].includes(w.document.title))) return null
  return '/' + rel + u.search + u.hash
}

/** Absolute link to a route of this app (for "Copy link"). */
export const hereUrl = (hash: string) => location.origin + location.pathname + hash
