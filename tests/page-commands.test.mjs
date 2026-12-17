// apps/ui/src/lib/page-commands.ts under node (type stripping): the app's page-bar actions as page commands.
//     node --test tests/*.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { barCommands } from '../apps/ui/src/lib/page-commands.ts'

const LABEL = { open: 'Open', sent: 'Sent', done: 'Done', archived: 'Archived' }

function actions(over = {}) {
  const log = []
  let size = 1
  const a = {
    back: () => log.push('back'),
    copy: () => log.push('copy'),
    scale: { now: () => size, step: 0.05, min: 0.8, max: 1.5, set: (f) => { size = f; log.push(`scale ${f.toFixed(2)}`) } },
    later: { title: 'Lesson 3', go: () => log.push('later') },
    download: () => log.push('download'),
    alone: () => log.push('alone'),
    status: { now: 'done', settable: ['open', 'done', 'archived'], label: LABEL, set: (s) => log.push(`status ${s}`) },
    reading: { on: false, toggle: () => log.push('reading') },
    ...over,
  }
  return { a, log, setSize: (v) => { size = v } }
}

const byId = (list) => Object.fromEntries(list.map((c) => [c.id, c]))

test('every bar action is a command, and a lesson step only where there is one', () => {
  const { a } = actions()
  assert.deepEqual(barCommands(a).map((c) => c.name), [
    'Back to the list', 'Copy link', 'Larger text', 'Smaller text', 'Later lesson', 'Download for offline',
    'Open the page alone', 'Status: Open', 'Status: Done', 'Status: Archived', 'Add to reading list',
  ])
  assert.equal(byId(barCommands(a))['app.later'].help, 'Lesson 3', 'the lesson title is searchable')
})

test('a status command sets that status and is not offered for the status the page has', () => {
  const { a, log } = actions()
  const c = byId(barCommands(a))
  assert.equal(c['app.status.done'].when(), false)
  assert.equal(c['app.status.archived'].when(), true)
  c['app.status.archived'].run()
  assert.deepEqual(log, ['status archived'])
  const sent = byId(barCommands({ ...a, status: { ...a.status, now: 'sent' } }))
  assert.deepEqual(['open', 'done', 'archived'].map((s) => sent[`app.status.${s}`].when()), [true, true, true], 'a sent page can take any')
  assert.equal(sent['app.status.sent'], undefined, 'Sent is not set by hand')
})

test('text size steps from the size now and stops at the bounds', () => {
  const { a, log, setSize } = actions()
  const c = byId(barCommands(a))
  c['app.text.larger'].run()
  c['app.text.larger'].run()
  assert.deepEqual(log, ['scale 1.05', 'scale 1.10'], 'each step starts from the size the previous one set')
  setSize(1.5)
  assert.equal(c['app.text.larger'].when(), false)
  assert.equal(c['app.text.smaller'].when(), true)
  setSize(0.8)
  assert.equal(c['app.text.smaller'].when(), false)
})

test('a page without a list entry has no status commands', () => {
  const { a } = actions({ status: undefined, later: undefined })
  const ids = barCommands(a).map((c) => c.id)
  assert.ok(!ids.some((i) => i.startsWith('app.status.')))
  assert.ok(!ids.includes('app.later'))
})

test('the reading list command is named by the state and toggles it', () => {
  const { a, log } = actions()
  const add = byId(barCommands(a))['app.reading']
  assert.equal(add.name, 'Add to reading list')
  add.run()
  assert.deepEqual(log, ['reading'])
  const remove = byId(barCommands({ ...a, reading: { on: true, toggle: a.reading.toggle } }))['app.reading']
  assert.equal(remove.name, 'Remove from reading list')
  assert.equal(byId(barCommands({ ...a, reading: undefined }))['app.reading'], undefined, 'no command for a page the list does not have')
})

test('the bar commands carry the leader keys of the key map', () => {
  const { a } = actions()
  const leader = Object.fromEntries(barCommands(a).filter((c) => c.leader).map((c) => [c.id, c.leader]))
  assert.deepEqual(leader, {
    'app.back': 'b', 'app.copy': 'l', 'app.text.larger': '+', 'app.text.smaller': '-',
    'app.status.open': 'mo', 'app.status.done': 'md', 'app.status.archived': 'ma', 'app.reading': 'r',
  })
})

test("the app's leader keys take no key of the page's own commands", () => {
  // every `leader: '…'` of template/report.js's own commands; a key both claim would run only one of them
  const src = readFileSync(new URL('../template/report.js', import.meta.url), 'utf8')
  const page = [...src.matchAll(/\bleader: '([^']+)'/g)].map((m) => m[1])
  assert.ok(page.includes('mr') && !page.includes('r'), 'Mark as read is Space m r, so Space r is free')
  const { a } = actions()
  for (const c of barCommands(a).filter((c) => c.leader)) {
    for (const p of page) {
      assert.ok(c.leader !== p && !c.leader.startsWith(p) && !p.startsWith(c.leader),
        `${c.id} on Space ${c.leader} clashes with the page's Space ${p}`)
    }
  }
})

test('the task list command comes after the reading list, is named by the state and toggles it with Space k', () => {
  const { a, log } = actions()
  const tasks = { on: false, toggle: () => log.push('tasks') }
  const list = barCommands({ ...a, tasks })
  assert.deepEqual(list.slice(-2).map((c) => c.name), ['Add to reading list', 'Add to task list'])
  const add = byId(list)['app.tasks']
  assert.equal(add.leader, 'k')
  add.run()
  assert.deepEqual(log, ['tasks'])
  assert.equal(byId(barCommands({ ...a, tasks: { ...tasks, on: true } }))['app.tasks'].name, 'Remove from task list')
  assert.equal(byId(barCommands(a))['app.tasks'], undefined, 'no command for a page the list does not have')
})

test("Space k takes no key of the page's own commands or of the app's other commands", () => {
  const src = readFileSync(new URL('../template/report.js', import.meta.url), 'utf8')
  const page = [...src.matchAll(/\bleader: '([^']+)'/g)].map((m) => m[1])
  const { a } = actions()
  const list = barCommands({ ...a, tasks: { on: false, toggle: () => {} } })
  const others = [...page, ...list.filter((c) => c.leader && c.id !== 'app.tasks').map((c) => c.leader)]
  for (const p of others) assert.ok(p !== 'k' && !p.startsWith('k'), `Space k clashes with Space ${p}`)
})
