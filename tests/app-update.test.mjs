// The app's reload onto a new version of itself (apps/ui/src/lib/app-update.ts): when it may happen, and once per
// version. The browser tests (AppSelfUpdate in test_browser.py) check it in the built app.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { appUpdater, VERSION_KEY } from '../apps/ui/src/lib/app-update.ts'

function setup({ block = '', offline = false, hidden = false, stored = null } = {}) {
  const s = { block, offline, hidden, reloads: 0, notices: 0, timers: [], store: new Map(stored ? [[VERSION_KEY, stored]] : []) }
  s.u = appUpdater({
    block: () => s.block,
    offline: () => s.offline,
    hidden: () => s.hidden,
    reload: () => s.reloads++,
    notify: () => s.notices++,
    storage: { getItem: (k) => s.store.get(k) ?? null, setItem: (k, v) => s.store.set(k, v) },
    later: (fn) => s.timers.push(fn),
  })
  s.tick = () => s.timers.splice(0).forEach((fn) => fn())
  return s
}

test('nothing going on: the app reloads at once and records the version', () => {
  const s = setup()
  s.u.updated('v2')
  assert.equal(s.reloads, 1)
  assert.equal(s.notices, 0)
  assert.equal(s.store.get(VERSION_KEY), 'v2')
})

test('the version this tab already reloaded onto does not reload it again', () => {
  const s = setup({ stored: 'v2' })
  s.u.updated('v2')
  s.tick()
  assert.equal(s.reloads, 0)
  s.u.updated('v3')
  assert.equal(s.reloads, 1)
})

test('in view and busy: it waits, says so once, and reloads once nothing is going on', () => {
  const s = setup({ block: 'busy' })
  s.u.updated('v2')
  s.tick()
  s.tick()
  assert.equal(s.reloads, 0)
  assert.equal(s.notices, 1)
  s.block = ''
  s.tick()
  assert.equal(s.reloads, 1)
  s.tick()
  assert.equal(s.reloads, 1)
})

test('hidden: it reloads through an interruption but not when something would be lost', () => {
  const busy = setup({ block: 'busy', hidden: true })
  busy.u.updated('v2')
  assert.equal(busy.reloads, 1)
  const lose = setup({ block: 'lose' })
  lose.u.updated('v2')
  lose.hidden = true
  lose.u.nudge()
  assert.equal(lose.reloads, 0)
  lose.block = 'busy'
  lose.u.nudge()
  assert.equal(lose.reloads, 1)
})

test('offline: it waits for the connection, with no notice', () => {
  const s = setup({ offline: true })
  s.u.updated('v2')
  s.tick()
  assert.equal(s.reloads, 0)
  assert.equal(s.notices, 0)
  s.offline = false
  s.u.nudge()
  assert.equal(s.reloads, 1)
})

test('a nudge replaces the retry, so the checks do not multiply', () => {
  const s = setup({ block: 'busy' })
  s.u.updated('v2')
  s.u.nudge()
  s.u.nudge()
  s.tick()
  assert.equal(s.timers.length, 1)
})
