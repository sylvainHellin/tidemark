// The "This page was updated" hint for the page in the reader's frame (apps/ui/src/lib/page-hint.ts): only for a page
// that cannot catch up by itself, decided once the frame has loaded it, and at most one choice pending per frame.
// The browser tests (AppCachedPageUpdate in test_browser.py) check it in the built app.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { pageHinter } from '../apps/ui/src/lib/page-hint.ts'

const A = 'https://tidemark.example/documents/a.html'
const B = 'https://tidemark.example/documents/b.html'

/** An iframe element: src, the page it shows (href, null while the first navigation has not committed), its state. */
function frame({ src = A, href = null, state = 'complete', follows = false } = {}) {
  const f = {
    src,
    listeners: [],
    contentWindow: { location: { href: href ?? 'about:blank' }, TutorSync: { follows: () => follows } },
    contentDocument: { readyState: href ? state : 'complete' },
    addEventListener(t, fn, opts) { if (t === 'load') f.listeners.push({ fn, once: !!opts?.once }) },
    removeEventListener(t, fn) { f.listeners = f.listeners.filter((l) => l.fn !== fn) },
    /** The frame commits a navigation to href (still loading). */
    commit(to) { f.contentWindow.location.href = to; f.contentDocument.readyState = 'loading' },
    /** The page at href has loaded. */
    load(to) {
      f.commit(to)
      f.contentDocument.readyState = 'complete'
      const ls = f.listeners
      f.listeners = ls.filter((l) => !l.once)
      for (const l of ls) l.fn()
    },
  }
  return f
}

function setup(frames) {
  const shown = []
  const h = pageHinter({ frames: () => frames, show: (url, f) => shown.push([url, f]) })
  return { h, shown }
}

test('a page that cannot catch up gets the hint once loaded, at once when it already is', () => {
  const f = frame({ href: A })
  const s = setup([f])
  s.h.updated(A)
  assert.deepEqual(s.shown.map(([u]) => u), [A])
  const g = frame() // the worker answered before the frame showed the cached copy
  const t = setup([g])
  t.h.updated(A)
  assert.equal(t.shown.length, 0)
  g.load(A)
  assert.deepEqual(t.shown.map(([u]) => u), [A])
})

test('a page that follows its file gets no hint', () => {
  const f = frame({ href: A, follows: true })
  const s = setup([f])
  s.h.updated(A)
  assert.equal(s.shown.length, 0)
})

test('repeated messages for a page still loading leave one choice pending on the frame', () => {
  const f = frame()
  const s = setup([f])
  s.h.updated(A)
  s.h.updated(A)
  s.h.updated(A)
  assert.equal(f.listeners.length, 1)
  f.load(A)
  assert.equal(s.shown.length, 1)
  assert.equal(f.listeners.length, 0)
})

test('a pending choice ends with the load it waited for, whatever page that load shows', () => {
  const f = frame()
  const s = setup([f])
  s.h.updated(A)
  f.load(B) // the frame went elsewhere before A showed
  assert.equal(f.listeners.length, 0)
  f.load(A) // a later visit to A, from the cache the worker refreshed meanwhile
  assert.equal(s.shown.length, 0)
})

test('a message for the src of a frame idle on another page leaves nothing pending', () => {
  const f = frame({ src: A, href: B }) // a link inside the page took the frame from A to B
  const s = setup([f])
  s.h.updated(A)
  assert.equal(f.listeners.length, 0)
  f.load(A)
  assert.equal(s.shown.length, 0)
})

test('a page whose live update failed asks for the hint itself (tidemark:stale)', () => {
  const f = frame({ href: A + '?theme=dark', follows: true })
  const other = frame({ src: B, href: B })
  const s = setup([other, f])
  s.h.stale(f.contentWindow)
  assert.deepEqual(s.shown.map(([u, fr]) => [u, fr === f]), [[A + '?theme=dark', true]])
  s.h.stale({}) // a window that is none of the frames
  assert.equal(s.shown.length, 1)
})
