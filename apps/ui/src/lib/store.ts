/* App data: the one list of pages (tutor lessons and the pages under the roots), the registry projects, the shared
   link inbox and the jobs, and the list's filters (status, tags, search) and view (list or month).
   Lists are refreshed in place; nothing here owns form state (see draft.ts), so a refresh never
   touches what the user is typing. */
import { create } from 'zustand'
import { toast } from 'sonner'
import { api, isActive, type InboxItem, type Item, type Job, type Project, type Status } from './api'
import { useDraft } from './draft'
import { setProjectOrder } from './format'

import { lessonHash, navigate } from './router'
import { serialByKey } from './serial'
import { TAG_LISTS, type TagList } from './tags'

const LS_VIEW = 'ap-view'

export type StatusFilter = Status | 'all'
export type ViewMode = 'list' | 'month'
/** add_tags and remove_tags change only the tags they name, on the tags the server has when it writes */
export type ItemPatch = Partial<Pick<Item, 'title' | 'topic' | 'summary' | 'projects' | 'tags' | 'status'>> & {
  add_tags?: string[]
  remove_tags?: string[]
}

function readView(): ViewMode {
  try {
    return localStorage.getItem(LS_VIEW) === 'month' ? 'month' : 'list'
  } catch {
    return 'list'
  }
}

interface State {
  pages: Item[]
  projects: Project[]
  pagesLoaded: boolean
  loadError: string | null
  items: InboxItem[]
  jobs: Job[]
  inboxLoaded: boolean
  q: string
  /** the list's filters, kept while a page is open: one status (Open by default) and tags that must all be on a page */
  status: StatusFilter
  tags: string[]
  mode: ViewMode
  /** the month the board shows, for the list it was set on (#/, #/p/<id>, #/unlinked, an area) */
  board: { key: string; ym: string } | null

  setQ(q: string): void
  setStatus(s: StatusFilter): void
  toggleTag(t: string): void
  clearTags(): void
  setMode(m: ViewMode): void
  setBoard(key: string, ym: string): void
  loadPages(): Promise<void>
  loadInbox(): Promise<void>
  refreshAll(): Promise<void>
  /** PATCH api/items/<id>; a lesson whose lesson tag is taken away goes on to the page reader when it is the one open. */
  patchItem(id: string, body: ItemPatch): Promise<Item>
  /** PATCH api/items {ids, status}: one status for several pages, all or none. */
  patchMany(ids: string[], status: Status): Promise<Item[]>
  /** Change a page's tags: the edits of one page run one after the other, each on the tags the one before left (the
      page's tags in the list when it runs), so an edit never sends tags another one has changed meanwhile. Null when
      the edit changes nothing (no PATCH); quiet: a failure shows no toast. */
  editTags(id: string, edit: (tags: string[]) => string[], quiet?: boolean): Promise<Item | null>
  /** Add a page to the reading list or the task list or take it off, with Undo in the toast; quiet: no toast. It sends
      only the list's tag (add_tags or remove_tags), so a tag set elsewhere since the list loaded stays. */
  setOnList(list: TagList, id: string, on: boolean, quiet?: boolean): Promise<void>
  /** Add several pages to the list in turn (one PATCH with add_tags each), every one tried: how many were added, how
      many were on it already, and the ids of those that failed. */
  addManyToList(list: TagList, ids: string[]): Promise<{ added: number; already: number; failed: string[] }>
  linkProject(id: string, project: string): Promise<void>
  unlinkProject(id: string, project: string): Promise<void>
  addLinks(text: string, note: string): Promise<InboxItem[]>
  removeLink(id: string): Promise<void>
  createJob(body: { items: string[]; focus: string; project: string; search: boolean }): Promise<Job>
  cancelJob(id: string): Promise<void>
}

let pollT: ReturnType<typeof setTimeout> | undefined

export const useStore = create<State>()((set, get) => {
  /** 5 s while a job is active, 20 s otherwise; nothing while the page is hidden (it refreshes on return). */
  function schedulePoll() {
    clearTimeout(pollT)
    const active = get().jobs.some(isActive)
    pollT = setTimeout(() => {
      if (document.hidden) return schedulePoll()
      get().loadInbox().catch(() => schedulePoll())
    }, active ? 5000 : 20000)
  }

  /* A PATCH moves a page's change time to now: the list stays newest change first, as the server sends it, so the
     list's month sections never repeat (a repeated section key leaves stale rows behind in React). Pages are matched
     by URL: two copies of one page share an id when they carry the same data-doc-id. */
  const newestFirst = (pages: Item[]) => [...pages].sort((a, b) => b.changed - a.changed)

  function withUnknown(i: Item): Item {
    const known = new Set(get().projects.map((p) => p.id))
    return { ...i, unknown_projects: get().projects.length ? i.projects.filter((p) => !known.has(p)) : i.unknown_projects || [] }
  }

  /** The pages changed here (by URL) and when, counted in changes: a list asked for before a change leaves that page
      as it is. The offline worker does the same for the list it saves (public/sw.js). */
  const changed = new Map<string, { item: Item; at: number }>()
  let changes = 0
  /** The changed pages, as the server sent them back, put into the list. */
  function took(items: Item[]): Item[] {
    changes++
    const now = items.map(withUnknown)
    now.forEach((item) => changed.set(item.url, { item, at: changes }))
    set({ pages: newestFirst(since(changes - 1, get().pages)) })
    return now
  }
  const since = (asked: number, pages: Item[]) =>
    pages.map((i) => {
      const c = changed.get(i.url)
      return c && c.at > asked ? c.item : i
    })

  /** PATCH api/items/<id> and put the page the server sends back into the list; no toast. */
  async function sendPatch(id: string, body: ItemPatch): Promise<Item> {
    return took([await api<Item>(`items/${encodeURIComponent(id)}`, { method: 'PATCH', body })])[0]
  }

  /** the tag edits, one queue per page (editTags, listTag) */
  const tagEdits = serialByKey()

  /** Put the list's tag on a page or take it off with a tag delta, in the page's queue; null when the page already
      is as asked (no PATCH). */
  function listTag(list: TagList, id: string, on: boolean, quiet?: boolean): Promise<Item | null> {
    return tagEdits(id, async () => {
      const i = get().pages.find((x) => x.id === id)
      if (!i) throw new Error('This page is no longer in the list')
      const tag = TAG_LISTS[list].tag
      if (i.tags.includes(tag) === on) return null
      const body = on ? { add_tags: [tag] } : { remove_tags: [tag] }
      return quiet ? sendPatch(id, body) : get().patchItem(id, body)
    })
  }

  return {
    pages: [],
    projects: [],
    pagesLoaded: false,
    loadError: null,
    items: [],
    jobs: [],
    inboxLoaded: false,
    q: '',
    status: 'open',
    tags: [],
    mode: readView(),
    board: null,

    setQ: (q) => set({ q }),
    setStatus: (status) => set({ status }),
    toggleTag: (t) => set({ tags: get().tags.includes(t) ? get().tags.filter((x) => x !== t) : [...get().tags, t] }),
    clearTags: () => set({ tags: [] }),
    setMode: (mode) => {
      try {
        localStorage.setItem(LS_VIEW, mode)
      } catch {
        /* private mode */
      }
      set({ mode })
    },
    setBoard: (key, ym) => set({ board: { key, ym } }),

    async loadPages() {
      const asked = changes
      try {
        const [l, p] = await Promise.all([api<{ items: Item[] }>('items'), api<{ projects: Project[] }>('projects')])
        setProjectOrder(p.projects.map((x) => x.id))
        set({ pages: newestFirst(since(asked, l.items)), projects: p.projects, pagesLoaded: true, loadError: null })
      } catch (e) {
        set({ pagesLoaded: true, loadError: (e as Error).message })
        throw e
      }
    },

    async loadInbox() {
      try {
        const r = await api<{ items: InboxItem[]; jobs: Job[] }>('inbox')
        const prev = new Map(get().jobs.map((j) => [j.id, j.status]))
        const hadList = get().inboxLoaded
        set({ items: r.items || [], jobs: r.jobs || [], inboxLoaded: true })
        useDraft.getState().prune((r.items || []).map((i) => i.id))
        if (hadList) {
          let pagesChanged = false
          for (const j of r.jobs || []) {
            const was = prev.get(j.id)
            if (!was || was === j.status || !['queued', 'running', 'attention'].includes(was)) continue
            if (j.status === 'done') {
              pagesChanged = true
              if (j.kind === 'lesson' && j.slug) {
                const slug = j.slug
                toast.success('A lesson is ready', { duration: 12000, action: { label: 'Read', onClick: () => navigate(lessonHash(slug)) } })
              }
            } else if (j.status === 'failed') {
              toast.error(j.kind === 'revise' ? 'Revision failed' : 'The lesson job failed', { description: j.error || undefined })
            } else if (j.status === 'attention') {
              toast.warning('The tutor is waiting for you', { description: 'Look at tuios session “tutor”.' })
            }
          }
          if (pagesChanged) get().loadPages().catch(() => {})
        }
      } finally {
        schedulePoll()
      }
    },

    async refreshAll() {
      await Promise.all([get().loadPages(), get().loadInbox()])
    },

    async patchItem(id, body) {
      try {
        return await sendPatch(id, body)
      } catch (e) {
        toast.error((e as Error).message)
        throw e
      }
    },

    async patchMany(ids, status) {
      try {
        const r = await api<{ items: Item[] }>('items', { method: 'PATCH', body: { ids, status } })
        return took(r.items)
      } catch (e) {
        toast.error((e as Error).message)
        throw e
      }
    },

    editTags(id, edit, quiet) {
      return tagEdits(id, async () => {
        const i = get().pages.find((x) => x.id === id)
        if (!i) throw new Error('This page is no longer in the list')
        const tags = edit(i.tags)
        if (tags.length === i.tags.length && tags.every((t, n) => t === i.tags[n])) return null
        return quiet ? sendPatch(id, { tags }) : get().patchItem(id, { tags })
      })
    },

    async setOnList(list, id, on, quiet) {
      const i = get().pages.find((x) => x.id === id)
      if (!i) return
      await listTag(list, id, on)
      const { name } = TAG_LISTS[list]
      if (!quiet)
        toast.success(on ? `Added to ${name}` : `Removed from ${name}`, {
          description: i.title,
          action: { label: 'Undo', onClick: () => void get().setOnList(list, id, !on, true).catch(() => {}) },
        })
    },

    async addManyToList(list, ids) {
      let added = 0
      let already = 0
      const failed: string[] = []
      for (const id of ids) {
        try {
          if (await listTag(list, id, true, true)) added++
          else already++
        } catch {
          failed.push(id)
        }
      }
      return { added, already, failed }
    },

    async linkProject(id, project) {
      const l = get().pages.find((x) => x.id === id)
      if (!l) return
      if (l.projects.includes(project)) {
        toast(`Already linked to ${project}`)
        return
      }
      await get().patchItem(id, { projects: [...l.projects, project] })
      toast.success(`Linked to ${project}`)
    },

    async unlinkProject(id, project) {
      const l = get().pages.find((x) => x.id === id)
      if (!l) return
      await get().patchItem(id, { projects: l.projects.filter((p) => p !== project) })
    },

    async addLinks(text, note) {
      const r = await api<{ added: InboxItem[] }>('inbox', { method: 'POST', body: { text, note } })
      await get().loadInbox()
      // titles are fetched by the server a moment later
      setTimeout(() => get().loadInbox().catch(() => {}), 3000)
      return r.added || []
    },

    async removeLink(id) {
      await api(`inbox/${encodeURIComponent(id)}`, { method: 'DELETE' })
      useDraft.getState().unselect(id)
      await get().loadInbox()
    },

    async createJob(body) {
      const j = await api<Job>('jobs', { method: 'POST', body })
      set({ jobs: [j, ...get().jobs.filter((x) => x.id !== j.id)] })
      get().loadInbox().catch(() => {})
      return j
    },

    async cancelJob(id) {
      await api(`jobs/${id}/cancel`, { method: 'POST' })
      await get().loadInbox()
    },
  }
})

/** Whether a page matches every word of a search in its title, topic, summary, path, projects or tags. */
export function matchesSearch(i: Item, q: string): boolean {
  const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean)
  if (!words.length) return true
  const text = [i.title, i.topic, i.summary, i.path, i.slug || '', i.projects.join(' '), i.tags.join(' ')].join(' ').toLowerCase()
  return words.every((w) => text.includes(w))
}

/** The pages a list shows for a status filter and tags (every picked tag must be on the page). */
export function filterItems(items: Item[], status: StatusFilter, tags: string[]): Item[] {
  return items.filter((i) => (status === 'all' || i.status === status) && tags.every((t) => i.tags.includes(t)))
}

export const activeJobCount = (jobs: Job[]) => jobs.filter(isActive).length
