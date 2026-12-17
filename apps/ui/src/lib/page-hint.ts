/* The "This page was updated" hint for a page in the reader's frame (offline.ts shows it with Reload): the worker
   served the frame a cached copy and then found a newer version (tidemark:updated). A page that follows its file
   (review-sync.js live reload, TutorSync.follows) catches up in place by itself, so only a page that cannot gets the
   hint. The worker can finish asking the server before the frame has shown the cached copy, so the frame's src
   counts too, and the choice waits until the frame has loaded the page. A frame keeps at most one choice pending,
   for the navigation it is in (the first commit not done yet, or a page still loading), and the next load ends it
   whatever page that load shows; a frame idle on another page (a link inside the page left the src) gets none.
   A page that follows its file but fails to show a new version asks for the hint itself (tidemark:stale from
   review-sync.js, posted to the app's window): stale(source) shows it for the frame whose window that is. */

/** The part of an iframe element the hint uses (tests/page-hint.test.mjs gives fakes). */
export interface HintFrame {
  src: string
  contentWindow: Window | null
  contentDocument: Document | null
  addEventListener(type: 'load', fn: () => void, opts?: { once?: boolean }): void
  removeEventListener(type: 'load', fn: () => void): void
}

export function frameShows(f: HintFrame, url: string): boolean {
  try {
    return f.contentWindow?.location.href.split('#')[0] === url
  } catch {
    return false // another origin
  }
}

/** Whether the page in the frame updates itself when its file changes (TutorSync.follows in review-sync.js). */
function followsFile(f: HintFrame): boolean {
  try {
    const w = f.contentWindow as (Window & { TutorSync?: { follows?: () => boolean } }) | null
    return !!w?.TutorSync?.follows?.()
  } catch {
    return false
  }
}

/** Whether the frame is in a navigation: its first page not committed yet, or the page it shows still loading. */
function navigating(f: HintFrame): boolean {
  try {
    return f.contentWindow?.location.href === 'about:blank' || f.contentDocument?.readyState !== 'complete'
  } catch {
    return false
  }
}

export function pageHinter<F extends HintFrame>(deps: { frames: () => F[]; show: (url: string, frame: F) => void }) {
  const pending = new WeakMap<F, () => void>() // the load listener of the frame's one pending choice
  const drop = (frame: F) => {
    const fn = pending.get(frame)
    if (fn) frame.removeEventListener('load', fn)
    pending.delete(frame)
  }
  return {
    /** The worker found a newer version of the page at url than the copy it served. */
    updated(url: string): void {
      const frame = deps.frames().find((f) => f.src.split('#')[0] === url || frameShows(f, url))
      if (!frame) return
      drop(frame) // a newer message replaces the frame's pending choice
      const hint = () => {
        if (frameShows(frame, url) && !followsFile(frame)) deps.show(url, frame)
      }
      if (frameShows(frame, url) && !navigating(frame)) return hint()
      if (!navigating(frame)) return // idle on another page: the copy that was stale is not shown
      const onLoad = () => {
        drop(frame)
        hint()
      }
      pending.set(frame, onLoad)
      frame.addEventListener('load', onLoad, { once: true })
    },
    /** A page in a frame failed to show a new version of itself in place (tidemark:stale from its window). */
    stale(source: unknown): void {
      const frame = deps.frames().find((f) => f.contentWindow != null && f.contentWindow === source)
      if (!frame) return
      try {
        const url = frame.contentWindow?.location.href.split('#')[0]
        if (url) deps.show(url, frame)
      } catch {
        // another origin
      }
    },
  }
}
