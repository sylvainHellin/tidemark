/* One queue per key: a task starts once the one queued before it under the same key is through, failed or not, so it
   reads what that one left; tasks under other keys run alongside. The store runs the tag edits of a page this way.
   Pure, so tests/serial.test.mjs runs it under node. */

export function serialByKey() {
  const tails = new Map<string, Promise<unknown>>()
  return function run<T>(key: string, task: () => Promise<T>): Promise<T> {
    const next = (tails.get(key) || Promise.resolve()).then(task)
    const tail = next.catch(() => {})
    tails.set(key, tail)
    void tail.then(() => {
      if (tails.get(key) === tail) tails.delete(key)
    })
    return next
  }
}
