/* The app's own update (offline.ts wires it to the worker and the page): once the worker has saved a new version of
   the app, its shell and the files the shell names (tidemark:updated with shell), the app reloads itself onto it, on
   the same route (a reload keeps the hash), at the first moment that interrupts nothing: at once when nothing is
   going on, else as soon as nothing is, and while the app is hidden as soon as nothing would be lost. Never offline,
   and once per version in a tab (sessionStorage), so it cannot loop.
   No imports, so tests/app-update.test.mjs runs it under node. */

/** What reloading now would do: '' nothing, 'busy' interrupt the reader (a focused text box, an open dialog or menu,
    a press or drag), 'lose' lose something (a draft not saved, an image uploading, a Send to agent under way). */
export type Block = '' | 'busy' | 'lose'

export interface UpdateHooks {
  block: () => Block
  offline: () => boolean
  hidden: () => boolean
  reload: () => void
  /** Once per version, when the reload has to wait while the app is in view. */
  notify: () => void
  storage: Pick<Storage, 'getItem' | 'setItem'> | null
  later: (fn: () => void, ms: number) => unknown
}

export const VERSION_KEY = 'tidemark:app-version' // the version this tab last reloaded itself onto
export const RETRY_MS = 500

export const worst = (all: Block[]): Block => (all.includes('lose') ? 'lose' : all.includes('busy') ? 'busy' : '')

export function appUpdater(h: UpdateHooks) {
  let pending: string | null = null
  let told: string | null = null
  let gen = 0 // the retry still wanted; a check run for another reason replaces it

  function loaded(v: string): boolean {
    try {
      return h.storage?.getItem(VERSION_KEY) === v
    } catch {
      return false
    }
  }

  function check() {
    gen++
    if (pending === null) return
    const v = pending
    if (!h.offline()) {
      const b = h.block()
      if (h.hidden() ? b !== 'lose' : b === '') {
        try {
          h.storage?.setItem(VERSION_KEY, v)
        } catch {
          /* private mode: the version is known only to this page, which the reload replaces */
        }
        pending = null
        h.reload()
        return
      }
      if (!h.hidden() && told !== v) {
        told = v
        h.notify()
      }
    }
    const g = gen
    h.later(() => g === gen && check(), RETRY_MS)
  }

  return {
    /** The worker saved version `v` of the app. */
    updated(v: string) {
      if (loaded(v)) return
      pending = v
      check()
    },
    /** Now may be the moment (the app was hidden, or is back online). */
    nudge: check,
    pending: () => pending,
  }
}
