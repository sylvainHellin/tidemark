// apps/ui/src/lib/serial.ts under node (type stripping): one queue per key, as the store runs the tag edits of a page.
//     node --test tests/*.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { serialByKey } from '../apps/ui/src/lib/serial.ts'

const later = (ms, v) => new Promise((r) => setTimeout(() => r(v), ms))

test('tasks with one key run one after the other, in the order given, a slow first one included', async () => {
  const run = serialByKey()
  const log = []
  const a = run('p', async () => (log.push('a start'), await later(30), log.push('a end'), 'a'))
  const b = run('p', async () => (log.push('b start'), log.push('b end'), 'b'))
  assert.deepEqual(await Promise.all([a, b]), ['a', 'b'])
  assert.deepEqual(log, ['a start', 'a end', 'b start', 'b end'])
})

test('a task starts only once the one before it is through, so it reads what that one left', async () => {
  const run = serialByKey()
  let tags = ['x', 'reading-list']
  const edit = (f, ms) => run('p', async () => {
    const next = f(tags) // read when the task runs, not when it is queued
    await later(ms)
    tags = next
  })
  await Promise.all([edit((t) => t.filter((x) => x !== 'reading-list'), 30), edit((t) => [...t, 'lesson'], 0)])
  assert.deepEqual(tags, ['x', 'lesson'])
})

test('tasks with other keys do not wait for each other', async () => {
  const run = serialByKey()
  const log = []
  const slow = run('p', async () => (await later(30), log.push('p')))
  const fast = run('q', async () => log.push('q'))
  await Promise.all([slow, fast])
  assert.deepEqual(log, ['q', 'p'])
})

test('a failed task rejects its own promise and the next one still runs', async () => {
  const run = serialByKey()
  const a = run('p', async () => {
    throw new Error('404')
  })
  const b = run('p', async () => 'b')
  await assert.rejects(a, /404/)
  assert.equal(await b, 'b')
})
