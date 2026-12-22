// apps/ui/src/lib/kept-changes.ts under node (type stripping): the changes the server took, laid over older lists.
//     node --test tests/*.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { keptChanges } from '../apps/ui/src/lib/kept-changes.ts'

const HOUR = 3600e3
const row = (o = {}) => ({ id: 'a', url: '/a.html', title: 'A', status: 'open', tags: [], projects: [], topic: '', summary: '', changed: 100, ...o })
const storage = () => {
  const m = new Map()
  return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: (k) => m.delete(k) }
}
const setup = (store = storage()) => {
  const clock = { now: 1e12 }
  return { store, clock, kept: keptChanges(store, () => clock.now) }
}
const statuses = (kept, ...rows) => kept.over(rows).map((i) => i.status)

test('a list from before the change shows the change, however often it comes and after a newer one too', () => {
  const { kept } = setup()
  kept.add([row({ status: 'done', changed: 200 })])
  assert.deepEqual(statuses(kept, row(), row({ id: 'b', url: '/b.html' })), ['done', 'open'])
  assert.deepEqual(statuses(kept, row({ status: 'done', changed: 200 })), ['done'])
  assert.deepEqual(statuses(kept, row()), ['done'])
})

test('a list from after a later change, on another device, wins', () => {
  const { kept } = setup()
  kept.add([row({ status: 'done', changed: 200 })])
  assert.deepEqual(statuses(kept, row({ status: 'archived', changed: 201 })), ['archived'])
})

test('of two changes to one page the later one is kept, in whatever order their answers come', () => {
  for (const order of [[200, 300], [300, 200]]) {
    const { kept } = setup()
    for (const changed of order) kept.add([row({ status: changed === 300 ? 'archived' : 'done', changed })])
    assert.deepEqual(statuses(kept, row()), ['archived'], order.join())
  }
})

test('a page whose file is dated in the future: the change time does not move, and the older list still shows the change', () => {
  const { kept } = setup()
  kept.add([row({ status: 'done', changed: 900 })])
  assert.deepEqual(statuses(kept, row({ changed: 900 })), ['done'])
})

test('another page at the same address is not given the change', () => {
  const { kept } = setup()
  kept.add([row({ status: 'done', changed: 200 })])
  assert.deepEqual(statuses(kept, row({ id: 'z' })), ['open'])
})

test('the changes outlive the app: closed and opened again, or in another tab, an older list shows them', () => {
  const { store, kept } = setup()
  const other = keptChanges(store, () => 1e12)
  kept.add([row({ status: 'done', changed: 200 })])
  assert.deepEqual(statuses(other, row()), ['done'])
  assert.deepEqual(statuses(keptChanges(store, () => 1e12), row()), ['done'])
})

test('a change is dropped once a list has it and an hour has passed, or after a week without one', () => {
  const seen = setup()
  seen.kept.add([row({ status: 'done', changed: 200 })])
  seen.clock.now += HOUR + 1
  assert.deepEqual(statuses(seen.kept, row()), ['done'], 'no list has it yet')
  seen.kept.over([row({ status: 'done', changed: 200 })])
  assert.deepEqual(statuses(seen.kept, row()), ['open'])
  assert.deepEqual(statuses(keptChanges(seen.store, () => seen.clock.now), row()), ['open'])
  const never = setup()
  never.kept.add([row({ status: 'done', changed: 200 })])
  never.clock.now += 7 * 24 * HOUR + 1
  assert.deepEqual(statuses(never.kept, row()), ['open'])
})

test('without storage (private mode, full) the changes are kept for this visit; a broken entry is no change', () => {
  const no = () => { throw new Error('no storage') }
  const { kept } = setup({ getItem: no, setItem: no, removeItem: no })
  kept.add([row({ status: 'done', changed: 200 })])
  assert.deepEqual(statuses(kept, row()), ['done'])
  for (const broken of ['{', 'null', '[1]', '{"/a.html":{}}']) {
    const store = storage()
    store.getItem = () => broken
    assert.deepEqual(statuses(setup(store).kept, row()), ['open'], broken)
  }
})
