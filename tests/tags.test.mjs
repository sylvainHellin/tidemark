// apps/ui/src/lib/tags.ts under node (type stripping): the tags the list's tag menu offers, and in what order.
//     node --test tests/*.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { rankTags, READING_TAG, onReadingList, withReading, TASK_TAG, onTaskList, onList, withList, isLesson } from '../apps/ui/src/lib/tags.ts'

const items = [{ tags: ['lesson', 'llm'] }, { tags: ['lesson', 'rope'] }, { tags: ['lesson', 'llm', 'attention'] }, { tags: [] }]

test('most used first, then by name, each with its count', () => {
  assert.deepEqual(rankTags(items, []), [
    { tag: 'lesson', count: 3 },
    { tag: 'llm', count: 2 },
    { tag: 'attention', count: 1 },
    { tag: 'rope', count: 1 },
  ])
})

test('picked tags come first, kept even when no page in view carries them', () => {
  assert.deepEqual(rankTags(items, ['rope', 'to-read']), [
    { tag: 'rope', count: 1 },
    { tag: 'to-read', count: 0 },
    { tag: 'lesson', count: 3 },
    { tag: 'llm', count: 2 },
    { tag: 'attention', count: 1 },
  ])
})

test('a page is on the reading list when it carries the tag reading-list', () => {
  assert.equal(READING_TAG, 'reading-list')
  assert.equal(onReadingList({ tags: ['lesson', 'reading-list'] }), true)
  assert.equal(onReadingList({ tags: ['reading', 'list', 'Reading-List'] }), false, 'only the exact lower-case tag counts')
  assert.equal(onReadingList({ tags: [] }), false)
})

test('a lesson is a page with the lesson tag, or a tutor lesson by its key', () => {
  assert.equal(isLesson({ key: '/documents/a.html', tags: ['llm', 'lesson'] }), true)
  assert.equal(isLesson({ key: 'tutor:how-it-works', tags: [] }), true)
  assert.equal(isLesson({ key: 'tutor-notes', tags: ['lessons', 'Lesson'] }), false, 'only the exact lower-case tag counts')
})

test('withReading adds or takes away the tag and keeps the others in their order', () => {
  assert.deepEqual(withReading(['lesson', 'llm'], true), ['lesson', 'llm', 'reading-list'])
  assert.deepEqual(withReading(['reading-list', 'lesson', 'llm'], false), ['lesson', 'llm'])
  assert.deepEqual(withReading(['lesson', 'reading-list'], true), ['lesson', 'reading-list'], 'no second copy')
  assert.deepEqual(withReading(['lesson'], false), ['lesson'])
  const tags = ['a']
  withReading(tags, true)
  assert.deepEqual(tags, ['a'], 'the list it was given is left alone')
})

test('a page is on the task list when it carries the tag task-list, which leaves the reading list alone', () => {
  assert.equal(TASK_TAG, 'task-list')
  assert.equal(onTaskList({ tags: ['lesson', 'task-list'] }), true)
  assert.equal(onTaskList({ tags: ['reading-list', 'tasks', 'Task-List'] }), false, 'only the exact lower-case tag counts')
  assert.equal(onReadingList({ tags: ['task-list'] }), false, 'the task list is not the reading list')
  assert.equal(onList('tasks', { tags: ['task-list'] }), true)
  assert.equal(onList('reading', { tags: ['task-list'] }), false)
  assert.equal(onList('reading', { tags: ['reading-list'] }), true)
})

test("withList adds or takes away one list's tag and keeps the other list's", () => {
  assert.deepEqual(withList(['reading-list', 'lesson'], 'tasks', true), ['reading-list', 'lesson', 'task-list'])
  assert.deepEqual(withList(['task-list', 'reading-list'], 'tasks', false), ['reading-list'])
  assert.deepEqual(withList(['task-list', 'reading-list'], 'reading', false), ['task-list'])
  assert.deepEqual(withList(['task-list'], 'tasks', true), ['task-list'], 'no second copy')
  const tags = ['a']
  withList(tags, 'tasks', true)
  assert.deepEqual(tags, ['a'], 'the list it was given is left alone')
})
