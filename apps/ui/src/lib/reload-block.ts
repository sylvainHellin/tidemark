/* What reloading the app now would interrupt or lose (app-update.ts), in the app and in each page its frames show.
   A page's report.js says it itself through bn.reloadBlock (a comment being typed, an image uploading, a Send to
   agent under way, what its live reload waits for, a focused text box); for a page whose report.js is older, and for
   the app, the checks here: an open dialog or menu or a page's comment box (with typed text in it: lost), an image
   uploading, a focused text box, and in the app a press or drag. */
import type { Block } from './app-update'
import { worst } from './app-update'
import { BLOCKING } from './list-keys'

const TEXT_INPUT = /^(text|search|email|url|tel|password|number)$/

/** A box the reader types into (not a checkbox, radio or button, which keep the focus after a click). */
export function textEntry(el: Element | null): boolean {
  if (!el) return false
  if ((el as HTMLElement).isContentEditable) return true
  const f = el as HTMLInputElement
  if (el.tagName === 'TEXTAREA') return !f.readOnly && !f.disabled
  return el.tagName === 'INPUT' && TEXT_INPUT.test(f.type) && !f.readOnly && !f.disabled
}

const shown = (el: Element) => el.getClientRects().length > 0
const typed = (el: Element) =>
  textEntry(el) && ((el as HTMLInputElement).value ?? el.textContent ?? '').trim() !== ''

/* report.js's comment box is a plain div, so a comment typed in it and not saved counts here too */
/* Known over-hold, unfixable without a marker: on a report.js without bn.reloadBlock, an unchanged saved one holds it */
const COMMENT_BOX = '.anno-pop'

function docBlock(doc: Document): Block {
  const open = [...doc.querySelectorAll(`dialog[open],${BLOCKING},${COMMENT_BOX}`)].filter(shown)
  if (open.some((d) => [...d.querySelectorAll('input, textarea, [contenteditable]')].some(typed))) return 'lose'
  if (doc.querySelector('textarea[aria-busy="true"]')) return 'lose'
  return open.length || textEntry(doc.activeElement) ? 'busy' : ''
}

type PageWindow = Window & { bn?: { reloadBlock?: () => Block } }

function frameBlock(f: HTMLIFrameElement): Block {
  try {
    const w = f.contentWindow as PageWindow | null
    const doc = f.contentDocument
    if (!w || !doc) return ''
    const own = w.bn?.reloadBlock
    return typeof own === 'function' ? own() || '' : docBlock(doc)
  } catch {
    return '' // a page of another origin
  }
}

let pressed = false
let dragging = false

/** Once, at start: a press (mouse, finger or pen held down) or a drag in the app. */
export function trackPresses(w: Window = window): void {
  const on = (t: string, fn: () => void) => w.addEventListener(t, fn, { capture: true, passive: true })
  on('pointerdown', () => (pressed = true))
  for (const t of ['pointerup', 'pointercancel']) on(t, () => (pressed = false))
  on('dragstart', () => (dragging = true))
  for (const t of ['dragend', 'drop']) on(t, () => (dragging = false))
  w.addEventListener('blur', () => {
    pressed = false
    dragging = false
  })
}

/** The app and its frames now, with `extra` (the app's own work under way). */
export function reloadBlock(extra: Block = ''): Block {
  return worst([
    extra,
    pressed || dragging ? 'busy' : '',
    docBlock(document),
    ...[...document.querySelectorAll('iframe')].map(frameBlock),
  ])
}
