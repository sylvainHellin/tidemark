// template/rounds.js in a fake browser: the Earlier rounds item it puts into report.js's More menu, when it shows,
// and the rows of its dialog.
//     node --test tests/
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'

const SRC = readFileSync(new URL('../template/rounds.js', import.meta.url), 'utf8')
const PAGE = 'r0123456789abcdef'

function node(tag, attrs = {}) {
  return { tagName: tag, children: [], style: {}, hidden: false, listeners: {}, ...attrs,
    addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f) },
    setAttribute(k, v) { this[k] = v } }
}

function moreMenu() {
  const sep = node('div', { className: 'bn-menu-sep' })
  const send = node('button', { id: 'bn-send', className: 'bn-mi' })
  const m = node('div', { id: 'bn-menu' })
  m.children.push(send, sep)
  m.querySelector = (sel) => (sel === '.bn-menu-sep' ? sep : null)
  m.insertBefore = (el, before) => { el.isConnected = true; m.children.splice(m.children.indexOf(before), 0, el) }
  return m
}

function browser({ rounds = [], menu = true } = {}) {
  let m = moreMenu()
  const calls = []
  const docListeners = {}
  const winListeners = {}
  const win = {
    addEventListener: (t, f) => ((winListeners[t] = winListeners[t] || []).push(f)),
    document: {
      readyState: 'complete',
      documentElement: {},
      getElementById: (id) => (id === 'bn-menu' && menu ? m : null),
      createElement: (tag) => node(tag),
      addEventListener: (t, f) => ((docListeners[t] = docListeners[t] || []).push(f)),
    },
    MutationObserver: class { observe() {} disconnect() {} },
    fetch: async (url) => { calls.push(url); return { ok: true, json: async () => ({ rounds }) } },
  }
  win.window = win
  vm.createContext(win)
  vm.runInContext(SRC, win)
  /* bn.liveUpdate: report.js builds a new More menu, the old one leaves the page, and it fires tidemark:live-update */
  const liveUpdate = () => {
    m.children.forEach((c) => { c.isConnected = false })
    m = moreMenu()
    ;(winListeners['tidemark:live-update'] || []).forEach((f) => f())
    return m
  }
  return { win, menu: m, calls, liveUpdate, docListeners }
}

const settle = () => new Promise((r) => setImmediate(r))
const R = (n, at, sends) => ({ n, at, sends, sha256: 'x', size: 1, url: '/a/b.html' })

test('the item goes into the More menu before its separator, hidden while the page has no round', async () => {
  const b = browser()
  b.win.Rounds.page({ api: '/api/', page: PAGE })
  await settle()
  const ids = b.menu.children.map((c) => c.id || c.className)
  assert.deepEqual(ids, ['bn-send', 'bn-rounds', 'bn-menu-sep'])
  const item = b.menu.children[1]
  assert.equal(item.className, 'bn-mi')
  assert.match(item.innerHTML, /Earlier rounds/)
  assert.deepEqual(b.calls, [`/api/rounds?page=${PAGE}`])
  assert.equal(item.hidden, true)
})

test('the item shows once the page has a round', async () => {
  const b = browser({ rounds: [R(1, 1765000000, ['send-0001'])] })
  b.win.Rounds.page({ api: '/api/', page: PAGE })
  await settle()
  assert.equal(b.menu.children[1].hidden, false)
})

test('a live update puts the item into the new More menu, once', async () => {
  const b = browser({ rounds: [R(1, 1765000000, ['send-0001'])] })
  b.win.Rounds.page({ api: '/api/', page: PAGE })
  await settle()
  const fresh = b.liveUpdate()
  await settle()
  assert.deepEqual(fresh.children.map((c) => c.id || c.className), ['bn-send', 'bn-rounds', 'bn-menu-sep'])
  assert.equal(fresh.children[1].hidden, false)
  const again = b.liveUpdate()
  await settle()
  assert.deepEqual(again.children.map((c) => c.id || c.className), ['bn-send', 'bn-rounds', 'bn-menu-sep'])
  assert.equal(b.docListeners.click.length, 1, 'one listener on More for the page\'s life')
})

test('no boot, no item', async () => {
  const b = browser()
  b.win.Rounds.page({ api: '/api/' })
  await settle()
  assert.equal(b.menu.children.length, 2)
  assert.deepEqual(b.calls, [])
})

test('the rows link each round read-only and its export, the latest first and marked', () => {
  const b = browser()
  b.win.Rounds.page({ api: '/x/api/', page: PAGE })
  const at = new Date(2026, 11, 9, 8, 5).getTime() / 1000
  // a round is one Send (server/rounds.py), so its row carries only its time, even for an older list with two sends
  const rows = b.win.Rounds.rows([R(3, at, ['s3', 's4']), R(1, at - 3600, ['s1'])])
  assert.deepEqual(JSON.parse(JSON.stringify(rows)), [
    { n: 3, href: '?round=3', label: 'Round 3 (latest)', meta: '2026-12-09 08:05',
      exportHref: `/x/api/rounds/${PAGE}/3/export` },
    { n: 1, href: '?round=1', label: 'Round 1', meta: '2026-12-09 07:05', exportHref: `/x/api/rounds/${PAGE}/1/export` },
  ])
})

test('a comparison links round M against round N, or the live page against round N', () => {
  const b = browser()
  b.win.Rounds.page({ api: '/api/', page: PAGE })
  assert.equal(b.win.Rounds.compareHref(1, 2), '?round=2&compare=1')
  assert.equal(b.win.Rounds.compareHref(2, null), '?compare=2')
  assert.equal(b.win.Rounds.compareHref(2, ''), '?compare=2')
  // each row against the round before; the first round has none
  assert.equal(b.win.Rounds.changesHref(3), '?round=3&compare=2')
  assert.equal(b.win.Rounds.changesHref(1), '')
})

test('a search asks the server for the rounds holding every word, with what it found', async () => {
  const found = [{ ...R(1, 1765000000, ['s1']), hits: [{ in: 'page', snippet: 'Text about the heron.' }] }]
  const b = browser({ rounds: found })
  b.win.Rounds.page({ api: '/x/api/', page: PAGE })
  await settle()
  assert.equal(b.win.Rounds.findUrl('the heron & co'), `/x/api/rounds?page=${PAGE}&q=the%20heron%20%26%20co`)
  const hits = await b.win.Rounds.find('heron')
  assert.equal(b.calls.at(-1), `/x/api/rounds?page=${PAGE}&q=heron`)
  assert.deepEqual(JSON.parse(JSON.stringify(hits)), [
    { n: 1, href: '?round=1', label: 'Round 1', meta: b.win.Rounds.rows(found)[0].meta,
      hits: [{ in: 'page', snippet: 'Text about the heron.' }] },
  ])
})
