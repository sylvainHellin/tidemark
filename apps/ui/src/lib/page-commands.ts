/* The app's page-bar actions as commands of the page's own list (report.js, bn.addCommand), so the page's command
   palette (Cmd+K) offers them too. Pure, so tests/page-commands.test.mjs runs it under node. */

export interface PageCommand {
  id: string
  name: string
  help?: string
  /** the keys after Space with Vim keys on the page (report.js): 'b', or 'md' for m then d */
  leader?: string
  when?: () => boolean
  run: () => void
}

export interface BarCommandActions {
  back: () => void
  copy?: () => void
  /** the text size now, the step, the bounds and how to set it */
  scale?: { now: () => number; step: number; min: number; max: number; set: (f: number) => void }
  earlier?: { title: string; go: () => void }
  later?: { title: string; go: () => void }
  download?: () => void
  alone: () => void
  /** the page's status now, the statuses a person sets (with their labels) and how to set one */
  status?: { now: string; settable: readonly string[]; label: Record<string, string>; set: (s: string) => void }
  /** whether the page is on the reading list, and how to add it or take it off */
  reading?: { on: boolean; toggle: () => void }
  /** whether the page is on the task list, and how to add it or take it off */
  tasks?: { on: boolean; toggle: () => void }
}

export function barCommands(a: BarCommandActions): PageCommand[] {
  const out: PageCommand[] = [{ id: 'app.back', name: 'Back to the list', leader: 'b', run: a.back }]
  if (a.copy) out.push({ id: 'app.copy', name: 'Copy link', leader: 'l', help: 'Copy the link to this page in the app', run: a.copy })
  const s = a.scale
  if (s) {
    out.push({ id: 'app.text.larger', name: 'Larger text', leader: '+', when: () => s.now() < s.max - 0.001, run: () => s.set(s.now() + s.step) })
    out.push({ id: 'app.text.smaller', name: 'Smaller text', leader: '-', when: () => s.now() > s.min + 0.001, run: () => s.set(s.now() - s.step) })
  }
  if (a.earlier) out.push({ id: 'app.earlier', name: 'Earlier lesson', help: a.earlier.title, run: a.earlier.go })
  if (a.later) out.push({ id: 'app.later', name: 'Later lesson', help: a.later.title, run: a.later.go })
  if (a.download) out.push({ id: 'app.download', name: 'Download for offline', run: a.download })
  out.push({ id: 'app.alone', name: 'Open the page alone', help: 'Open the page alone in a new tab', run: a.alone })
  const st = a.status
  if (st) {
    for (const v of st.settable) {
      out.push({ id: `app.status.${v}`, name: `Status: ${st.label[v]}`, leader: `m${v[0]}`, help: `Set the page's status to ${st.label[v]}`, when: () => st.now !== v, run: () => st.set(v) })
    }
  }
  const r = a.reading
  if (r) out.push({ id: 'app.reading', name: r.on ? 'Remove from reading list' : 'Add to reading list', leader: 'r', help: 'The reading list: the pages put aside to read', run: r.toggle })
  const t = a.tasks
  if (t) out.push({ id: 'app.tasks', name: t.on ? 'Remove from task list' : 'Add to task list', leader: 'k', help: 'The task list: the pages that still need your answer, comment or decision', run: t.toggle })
  return out
}
