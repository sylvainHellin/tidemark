/* Vim keys in the app's lists, with the pages' own Vim keys setting (report.js: localStorage bn-vim, on by default
   with a mouse, off on a touch screen, an explicit switch winning on any device). A row cursor is the focus on a row's
   link (its checkbox in select mode, [data-list-row]): j and k step through the rows, gg and G jump to the first and
   the last, Enter opens the row's page (the link's own Enter); a row that cannot take the focus (a disabled checkbox)
   is skipped. In the search box a plain Enter goes to the first match, the one key that acts from a text box; : opens
   the app's palette (components/palette.tsx). No other key acts while a text box has focus or a menu or dialog is open. */
import { useEffect } from 'react'

const KEY = 'bn-vim'
export const BLOCKING = '[role="dialog"],[role="alertdialog"],[role="menu"],[role="listbox"],[data-slot="popover-content"],[data-slot="select-content"]'

/** Vim keys on now: the stored switch, else on unless the main pointer is coarse (a touch screen). */
export function vimKeys(): boolean {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) || 'null')
    if (typeof v === 'boolean') return v
  } catch {
    /* private mode, or not JSON */
  }
  return !matchMedia('(pointer: coarse)').matches
}

export const typingIn = (t: EventTarget | null) => {
  const el = t as HTMLElement | null
  return !!el && (/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable)
}

const rows = () => [...document.querySelectorAll<HTMLElement>('[data-list-row]:not(:disabled):not([aria-disabled="true"])')]

/** Put the row cursor on row n (of the rows shown now); false when there is none. */
export function focusRow(n: number): boolean {
  const all = rows()
  const r = all[Math.max(0, Math.min(n, all.length - 1))]
  if (!r) return false
  r.focus({ preventScroll: true })
  r.scrollIntoView({ block: 'nearest' })
  return true
}

/** j, k, gg and G over the rows of the list in view, while `on`. */
export function useListKeys(on: boolean) {
  useEffect(() => {
    if (!on) return
    let g = false // the first g of gg
    const onKey = (e: KeyboardEvent) => {
      if (e.isComposing || e.metaKey || e.ctrlKey || e.altKey || typingIn(e.target) || !vimKeys()) return
      if (document.querySelector(BLOCKING)) return
      const k = e.key
      if (k !== 'j' && k !== 'k' && k !== 'g' && k !== 'G') {
        g = false
        return
      }
      const all = rows()
      if (!all.length) return
      e.preventDefault()
      const a = document.activeElement
      const at = all.findIndex((r) => r === a || (!!a && !!r.closest('li')?.contains(a)))
      if (k === 'g' && !g) {
        g = true
        return
      }
      g = false
      focusRow(k === 'G' ? all.length - 1 : k === 'g' || at < 0 ? 0 : at + (k === 'j' ? 1 : -1))
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [on])
}
