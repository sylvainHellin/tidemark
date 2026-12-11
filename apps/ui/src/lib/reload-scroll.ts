/* The reader's place in each page the app's frames show, kept across the app's own reload onto a new version
   (app-update.ts, through offline.ts): saved in sessionStorage just before that reload, given back once when a frame
   shows the same page again (PageView), then forgotten. A page's report.js gives it as the blocks in view
   (bn.scrollState, bn.scrollRestore); for an older report.js it is the scroll offset. A reload by hand or a fresh
   open saves nothing and starts at the top, and an entry not given back within a minute is dropped. */

const KEY = 'tidemark:reload-scroll'
const MAX_AGE = 60_000

type PageWindow = Window & { bn?: { scrollState?: () => unknown; scrollRestore?: (s: unknown) => void } }
interface Entry {
  url: string
  at: number
  state: unknown
}

const pageOf = (w: Window) => w.location.origin + w.location.pathname + w.location.search

function read(): Entry[] {
  try {
    const v = JSON.parse(sessionStorage.getItem(KEY) || '[]')
    return Array.isArray(v) ? v : []
  } catch {
    return []
  }
}

function write(all: Entry[]) {
  try {
    if (all.length) sessionStorage.setItem(KEY, JSON.stringify(all))
    else sessionStorage.removeItem(KEY)
  } catch {
    /* private mode: the place is lost, as before */
  }
}

/** Just before the app reloads itself: the place in each same-origin frame. */
export function saveFrameScroll(doc: Document = document): void {
  const all: Entry[] = []
  for (const f of doc.querySelectorAll('iframe')) {
    try {
      const w = f.contentWindow as PageWindow | null
      if (!w || !f.contentDocument) continue
      const own = w.bn?.scrollState
      all.push({ url: pageOf(w), at: Date.now(), state: typeof own === 'function' ? own() : { y: w.scrollY, x: w.scrollX } })
    } catch {
      /* a page of another origin */
    }
  }
  write(all)
}

/** A frame has loaded its page: the place saved for that page before the app's reload, once. */
export function restoreFrameScroll(f: HTMLIFrameElement | null): void {
  const all = read()
  if (!all.length || !f) return
  try {
    const w = f.contentWindow as PageWindow | null
    if (!w) return
    const url = pageOf(w)
    const now = Date.now()
    const keep = all.filter((e) => now - e.at < MAX_AGE)
    const i = keep.findIndex((e) => e.url === url)
    if (i >= 0) {
      const s = keep.splice(i, 1)[0].state as { y?: number; x?: number } | null
      /* Some moments after the frame's load, the browser restores the scroll it kept for the frame of the reloaded
         app (the top), smoothly as the page's CSS asks, which undid this in about half the reloads. Not for this
         page then, until it is left: a reload of the page alone (review-sync.js) still gets its place back. */
      w.history.scrollRestoration = 'manual'
      w.addEventListener(
        'pagehide',
        () => {
          try {
            w.history.scrollRestoration = 'auto'
          } catch {
            /* the frame is gone */
          }
        },
        { once: true },
      )
      const own = w.bn?.scrollRestore
      if (typeof own === 'function') own(s)
      else w.scrollTo({ top: Number(s?.y) || 0, left: Number(s?.x) || 0, behavior: 'instant' })
    }
    write(keep)
  } catch {
    /* a page of another origin */
  }
}
