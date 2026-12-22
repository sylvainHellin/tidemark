/* The reader's changes to pages that the server has taken, laid over every list the app receives: a list may be one the
   offline worker saved before the change, or one asked for before it that comes late, and would show the old status
   again. What is kept is the page as the server answered the change; its change time (Item.changed, the server's clock)
   tells an older list from one that has the change or a later one. Kept in localStorage, so the app closed and opened
   again with a slow server, or another tab, shows the change too. store.ts uses it.
   No imports but types, so tests/kept-changes.test.mjs runs it under node. */
import type { Item } from './api'

export const KEPT_KEY = 'ap-kept-changes'
const HOUR = 3600e3
const WEEK = 7 * 24 * HOUR

/** at: when the change was kept; seen: a list had it. By the page's URL: two copies of a page may share an id. */
type Kept = Record<string, { item: Item; at: number; seen?: boolean }>
type KV = Pick<Storage, 'getItem' | 'setItem'>

const FIELDS = ['status', 'tags', 'projects', 'title', 'topic', 'summary'] as const
const says = (i: Item) => JSON.stringify(FIELDS.map((f) => i[f]))

/** Whether the list's row i has the change m or a later one. The time does not move when the page's file is dated in
    the future: the fields then tell. A page with another id at the address is another page. */
const has = (i: Item, m: Item) => i.id !== m.id || i.changed > m.changed || (i.changed === m.changed && says(i) === says(m))

export function keptChanges(storage: KV, now: () => number = Date.now) {
  let mine: Kept = {} // all of them, for a storage that cannot be written

  /** Those of this tab and of the others, the later change to a page first, without the ones no longer needed: a list
      had it and an hour has passed (an older list may still come late), or a week has. */
  function all(): Kept {
    let stored: Kept = {}
    try {
      stored = JSON.parse(storage.getItem(KEPT_KEY) || '{}') || {}
    } catch {
      /* private mode, or not JSON */
    }
    const out: Kept = {}
    for (const [url, k] of [...Object.entries(stored), ...Object.entries(mine)]) {
      if (!k?.item || now() - k.at > (k.seen ? HOUR : WEEK)) continue
      const had = out[url]
      if (!had || k.item.changed > had.item.changed || (k.item.changed === had.item.changed && k.at >= had.at)) out[url] = k
    }
    return out
  }

  function write(k: Kept) {
    mine = k
    try {
      storage.setItem(KEPT_KEY, JSON.stringify(k))
    } catch {
      /* private mode or full: kept for this visit */
    }
  }

  return {
    /** The pages as the server answered a change to them. */
    add(items: Item[]): void {
      const k = all()
      for (const item of items) if (!k[item.url] || item.changed >= k[item.url].item.changed) k[item.url] = { item, at: now() }
      write(k)
    },
    /** A list from the server or the offline worker, with the changes it does not have yet. */
    over(items: Item[]): Item[] {
      const k = all()
      const out = items.map((i) => {
        const c = k[i.url]
        if (!c) return i
        if (!has(i, c.item)) return c.item
        k[i.url] = { ...c, seen: true }
        return i
      })
      write(k)
      return out
    },
  }
}
