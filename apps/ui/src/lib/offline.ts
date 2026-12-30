/* Offline reading: registers the service worker (public/sw.js, served at the app root), tracks whether the app is
   offline (navigator.onLine, or the worker saying a request failed or got no answer in time), keeps the set of pages
   saved on this device, downloads pages for offline reading (prefetchPages), has the worker save every Open page in
   the installed app unless the reader turned that off (autoSave, auto-save.ts), and deletes all of it
   (resetOffline). */
import { useSyncExternalStore } from 'react'
import { toast } from 'sonner'
import { APP_ROOT, rootUrl } from './api'
import { AUTO_BUDGET, autoSaver, isInstalled, notSavedCount, readAutoSetting, writeAutoSetting, type AutoReason, type AutoResult } from './auto-save'
import { READER_CSS } from './reader-page'
import { askWorker, type Msg } from './worker-ask'

export interface PrefetchResult {
  pages: number
  files: number
  bytes: number
  skipped: string[]
  failed: string[]
  error?: string
}

let workerOffline = false
let probeTimer: ReturnType<typeof setTimeout> | undefined
let saved = new Set<string>() // pathnames of the pages saved in the worker's cache
const subs = new Set<() => void>()
const emit = () => subs.forEach((f) => f())
const subscribe = (f: () => void) => {
  subs.add(f)
  return () => subs.delete(f)
}

export const isOffline = () => !navigator.onLine || workerOffline
export const useOffline = () => useSyncExternalStore(subscribe, isOffline)
const savedSnapshot = () => saved
/** The pathnames of the pages this device can show offline. */
export const useSavedPages = () => useSyncExternalStore(subscribe, savedSnapshot)

let saving: { done: number; total: number } | null = null // the worker's auto run, while it saves the Open pages
const savingSnapshot = () => saving
export const useSaving = () => useSyncExternalStore(subscribe, savingSnapshot)

let autoOn = typeof localStorage === 'undefined' ? true : readAutoSetting(localStorage)
const autoSnapshot = () => autoOn
/** Whether every Open page is downloaded (the switch, on by default). */
export const useAutoSave = () => useSyncExternalStore(subscribe, autoSnapshot)

const supported = () => 'serviceWorker' in navigator && window.isSecureContext && !import.meta.env.DEV

/** A request to the worker that controls the app (worker-ask.ts: it gives up after `timeout`, also when the worker
    never registered). */
async function ask<T>(msg: Msg, timeout = 10_000): Promise<T> {
  if (!supported()) throw new Error('Offline copies need the app over https (or on localhost)')
  return askWorker<T>(navigator.serviceWorker, msg, timeout)
}

const PROBE_EVERY = 5000

/** What the worker says of the server. While it is offline, the worker is told to ask again every few seconds: the app
    may send no other request, and a worker the browser started anew has forgotten that it said so. */
function setWorkerOffline(offline: boolean): void {
  workerOffline = offline
  emit()
  if (offline) probeTimer ??= setTimeout(probe, PROBE_EVERY)
}

async function probe(): Promise<void> {
  let online = false
  if (workerOffline && navigator.onLine && document.visibilityState === 'visible') {
    try {
      online = (await ask<{ online?: boolean }>({ type: 'tidemark:probe' })).online === true
    } catch {
      /* no answer from the worker: asked again */
    }
  }
  clearTimeout(probeTimer)
  probeTimer = undefined
  if (workerOffline) setWorkerOffline(!online)
}

export async function refreshSaved(): Promise<void> {
  try {
    const r = await ask<{ urls?: string[]; online?: boolean }>({ type: 'tidemark:cached' })
    saved = new Set((r.urls || []).map((u) => new URL(u).pathname))
    setWorkerOffline(r.online === false) // the worker's last request failed, even if the browser thinks it is online
  } catch {
    /* no worker: nothing is saved */
  }
}

/** Download pages (their HTML, the template files and the images they reference) for offline reading,
    adding at most `budget` bytes; files already saved cost nothing. */
export async function prefetchPages(urls: string[], { budget = 50e6 }: { budget?: number } = {}): Promise<PrefetchResult> {
  const r = await ask<PrefetchResult>({ type: 'tidemark:prefetch', urls: urls.map((u) => rootUrl(u.replace(/^\//, ''))), budget }, 300_000)
  if (r.error) throw new Error(r.error)
  refreshSaved()
  return r
}

/** Whether Open pages are saved here at all: only in the installed app. */
export const installed = typeof window !== 'undefined' && isInstalled(window)

const runAuto = autoSaver({
  enabled: () => installed && autoOn,
  online: () => supported() && !isOffline(),
  now: () => Date.now(),
  toUrl: (u) => rootUrl(u.replace(/^\//, '')),
  ask: (msg) => ask<AutoResult>(msg, 30 * 60_000),
  /* the worker's last progress message may never come (it was stopped mid-run, or the run was busy or failed) */
  settled: () => {
    if (!saving) return
    saving = null
    emit()
  },
})
let shownNotSaved = 0

/** Have the worker save every Open page of `items` (the list just loaded from the server), evict the ones it saved that
    are no longer open or no longer fit the budget, and say once how many Open pages this device cannot show offline
    (a page opened or saved with Download stays). Nothing in a browser tab or when the switch is off. */
export async function autoSave(items: { url: string; status: string; changed: number }[], reason: AutoReason): Promise<void> {
  let r: AutoResult | null
  try {
    r = await runAuto(items, reason)
  } catch {
    return // no worker, or it did not answer in time
  }
  if (!r || r.busy || r.error) return
  await refreshSaved()
  if (r.stopped) return
  const n = notSavedCount(r.notSaved, saved)
  if (n && n !== shownNotSaved) {
    toast.warning(`${n} Open page${n > 1 ? 's' : ''} not saved offline`, {
      id: 'auto-save',
      description: `Over the ${Math.round(AUTO_BUDGET / 1e6)} MB kept for Open pages: the ones changed last are saved. Open or download a page to keep it.`,
    })
  }
  shownNotSaved = n
}

/** The switch: kept in localStorage; turned on, it saves the Open pages of `items` at once (null: the list has not
    loaded, so nothing runs, since an empty list would evict every page saved so far); turned off, it stops the run
    going on, which asks for nothing more. */
export function setAutoSave(on: boolean, items: { url: string; status: string; changed: number }[] | null): void {
  autoOn = on
  writeAutoSetting(localStorage, on)
  emit()
  if (on && items) autoSave(items, 'switch')
  if (!on && supported()) ask({ type: 'tidemark:auto-stop' }).catch(() => {})
}

/* The lists the app's first screen loads (store.ts loadPages); the worker keeps their last copy for offline use.
   tests/sw.test.mjs checks the two agree. */
const LISTS = ['api/items', 'api/projects']

/** Everything the app and its page frames loaded before the worker controlled them, so the first visit is saved too,
    the lists, whose first requests may still have been on their way when the worker took over, and reader.css, which a
    frame loading at that moment asks for without the worker, as it does for the page's own files (saved with the page). */
function loadedUrls(): string[] {
  const out = new Set<string>([location.href.split('#')[0], READER_CSS, ...LISTS.map(rootUrl)])
  const add = (w: Window) => {
    try {
      out.add(w.location.href.split('#')[0])
      for (const e of w.performance.getEntriesByType('resource')) if (e.name.startsWith(location.origin)) out.add(e.name)
    } catch {
      /* another origin */
    }
  }
  add(window)
  document.querySelectorAll('iframe').forEach((f) => {
    if (f.src) out.add(f.src.split('#')[0]) // the page may still be on its way, its frame's location about:blank
    if (f.contentWindow) add(f.contentWindow)
  })
  return [...out]
}

let reloadLists = () => {}
/** f runs when the lists on screen are ones the worker saved earlier and the server has answered since. */
export function onNewerLists(f: () => void): () => void {
  reloadLists = f
  return () => {
    reloadLists = () => {}
  }
}

let saveAgain = () => {}
/** f runs when a new version of the worker takes over: it has none of the Open pages the one before had saved. */
export function onNewWorker(f: () => void): () => void {
  saveAgain = f
  return () => {
    saveAgain = () => {}
  }
}

function onMessage(e: MessageEvent) {
  const d = (e.data || {}) as Msg
  if (d.type === 'tidemark:net') {
    setWorkerOffline(d.online === false)
  } else if (d.type === 'tidemark:lists') {
    reloadLists()
  } else if (d.type === 'tidemark:progress') {
    const total = Number(d.total) || 0
    saving = d.running && total ? { done: Number(d.done) || 0, total } : null
    emit()
  } else if (d.type === 'tidemark:saved' && typeof d.url === 'string') {
    const p = new URL(d.url).pathname
    if (!saved.has(p)) {
      saved = new Set(saved).add(p)
      emit()
    }
  }
}

/** Once, at start: the worker, the online and offline events, and the list of saved pages. */
export function startOffline(): void {
  // back online says nothing of the server: the worker asks it at once, and only its answer ends workerOffline
  window.addEventListener('online', () => {
    emit()
    if (workerOffline) probe()
  })
  window.addEventListener('offline', emit)
  if (!supported()) return
  const first = !navigator.serviceWorker.controller
  navigator.serviceWorker.addEventListener('message', onMessage)
  // the first worker, or a new version of it, whose caches start empty
  navigator.serviceWorker.addEventListener('controllerchange', () => {
    ask({ type: 'tidemark:warm', urls: loadedUrls() }, 60_000).then(refreshSaved, () => {})
    if (!first) saveAgain()
  })
  if (!first) refreshSaved() // before register(), which fails offline (it fetches sw.js to look for a new one)
  navigator.serviceWorker
    .register(rootUrl('sw.js'), { scope: APP_ROOT.href })
    .then((reg) => {
      // a browser with another tab open on the worker keeps it through a reset, and it takes no control by itself
      if (!navigator.serviceWorker.controller) reg.active?.postMessage({ type: 'tidemark:claim' })
      persistOnce()
    })
    .catch((e) => first && console.warn('tidemark: no offline worker:', e))
}

/** Whether there is an offline worker and storage to reset here. */
export const canReset = supported

/** Everything this device keeps for offline use deleted, the worker with it, and the app loaded again from the server,
    which sets both up anew. The switch keeps its setting. The worker deletes the caches, since it knows what is still
    being written, for every tab open on it. false when a worker runs here and does not say it is done (it is broken, or
    from a version that does not know the message): the app then deletes the caches itself, but that worker may fill them
    again until the last tab open on it is closed, so nothing is loaded again. The cache tidemark-reset tells the worker
    that takes over from it to delete what it finds, not to keep it (public/sw.js). */
export async function resetOffline(): Promise<boolean> {
  const reg = await navigator.serviceWorker.getRegistration(APP_ROOT.href)
  const running = !!(reg?.active || navigator.serviceWorker.controller)
  const done = running ? await ask<{ ok?: boolean }>({ type: 'tidemark:reset' }, 5000).catch(() => null) : null
  await reg?.unregister()
  if (!done?.ok) {
    const names = await caches.keys()
    await Promise.all(names.filter((n) => n.startsWith('tidemark-')).map((n) => caches.delete(n)))
    if (running) {
      await caches.open('tidemark-reset')
      return false
    }
  }
  location.reload()
  return true
}

/** WebKit keeps a Home Screen app's storage when asked: asked once, and not again once granted. */
let persistAsked = false
function persistOnce() {
  if (persistAsked || !navigator.storage?.persist) return
  persistAsked = true
  Promise.resolve(navigator.storage.persisted?.())
    .then((granted) => granted || navigator.storage.persist())
    .catch(() => {})
}
