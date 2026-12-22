/* The tags the list's tag menu offers: the picked ones first (even when no page in view carries them),
   then the others, most used first and by name. Pure, so tests/tags.test.mjs runs it under node. */

export interface TagCount {
  tag: string
  count: number
}

export function rankTags(items: { tags: string[] }[], picked: string[]): TagCount[] {
  const counts = new Map<string, number>()
  for (const i of items) for (const t of i.tags) counts.set(t, (counts.get(t) || 0) + 1)
  const rest = [...counts.entries()]
    .filter(([t]) => !picked.includes(t))
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([tag, count]) => ({ tag, count }))
  return [...picked.map((tag) => ({ tag, count: counts.get(tag) || 0 })), ...rest]
}

/** The lists a page is put on by hand: the reading list (pages put aside to read) and the task list (pages that
    still wait for the reader's answer, comment or decision). Each is the pages that carry its tag: the tag goes through
    PATCH api/items like any other, so the list syncs, filters and searches as one, and the edit moves the page's change
    time, which orders the list. The key is also the list's route name (#/reading, #/tasks) and its ListScope kind. */
export const TAG_LISTS = {
  reading: { tag: 'reading-list', name: 'reading list', title: 'Reading list' },
  tasks: { tag: 'task-list', name: 'task list', title: 'Task list' },
} as const

export type TagList = keyof typeof TAG_LISTS

export const onList = (list: TagList, i: { tags: string[] }) => i.tags.includes(TAG_LISTS[list].tag)

/** The tags with the list's tag added (at the end) or taken away, the others kept in their order. */
export function withList(tags: string[], list: TagList, on: boolean): string[] {
  const tag = TAG_LISTS[list].tag
  if (!on) return tags.filter((t) => t !== tag)
  return tags.includes(tag) ? [...tags] : [...tags, tag]
}

export const LESSON_TAG = 'lesson'
/** A lesson: a page with the lesson tag. A tutor lesson (key tutor:<slug>) counts by its key as well, until the server
    lists lessons as ordinary pages (plan item S3), when only the tag is left. */
export const isLesson = (i: { key: string; tags: string[] }) => i.tags.includes(LESSON_TAG) || i.key.startsWith('tutor:')

export const READING_TAG = TAG_LISTS.reading.tag
export const TASK_TAG = TAG_LISTS.tasks.tag
export const onReadingList = (i: { tags: string[] }) => onList('reading', i)
export const onTaskList = (i: { tags: string[] }) => onList('tasks', i)
export const withReading = (tags: string[], on: boolean) => withList(tags, 'reading', on)
