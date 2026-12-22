/* The one list: #/ (every page), #/p/<id> (one project), #/unlinked (no project), #/reports?area=a (one area),
   #/reading (the reading list: the pages with the tag reading-list), #/tasks (the task list: the pages with the tag
   task-list), #/lessons (the lessons); a page marked Done leaves the Open tab of these lists and keeps its tag.
   Every page has one status (open, sent, done, archived) and tags; the status tabs (Open by default, Sent, Done,
   Archived, All) and the Tags menu filter the list, the search matches title, topic, summary, path, projects and tags.
   The header is two lines: search, Select and List / Month; then the status tabs and the Tags menu, with the picked
   tags on a line of their own under them only while some are picked.
   The list is newest change first under day and month headings; Month shows the same pages on the month board
   (components/board.tsx), whose month is kept per list in the store, so it survives opening a page and coming back.
   Select puts a checkbox on every row and a bar under the list: Select all shown, then Open, Done or Archived for the
   selection in one PATCH api/items (pages whose data-doc-id is shared cannot be picked: their status cannot be set),
   and Reading list and Task list, which add the selection to that list.
   A row's status mark is a button (not on those shared pages): its menu sets Open, Done or Archived, with Undo in the
   toast, and opens nothing; below them it adds the page to the reading list and the task list or takes it off.
   On a touch screen a row swiped right past SWIPE_PX archives its page (an archived page
   goes back to Open), with Undo in the toast; the row follows the finger, and a swipe released short of it springs
   back and opens nothing. */
import { useEffect, useMemo, useRef, useState, type PointerEvent, type ReactNode } from 'react'
import { ArchiveIcon, ArchiveRestoreIcon, ArrowUpRightIcon, BookmarkMinusIcon, BookmarkPlusIcon, CalendarDaysIcon, CheckIcon, CopyIcon, ListChecksIcon, ListIcon, ListMinusIcon, ListPlusIcon, TagIcon, XIcon } from 'lucide-react'
import { toast } from 'sonner'
import { SETTABLE, STATUSES, registryUrl, type Item, type Status } from '@/lib/api'
import { areaBelow, inArea } from '@/lib/areas'
import { useCommands } from '@/lib/commands'
import { useListKeys } from '@/lib/list-keys'
import { addMonths, MONTHS, plural, WDAYS, ymKey } from '@/lib/format'
import { copyText, useIsDesktop } from '@/lib/hooks'
import { hereUrl, itemHash, projectHash } from '@/lib/router'
import { filterItems, matchesSearch, useStore, type StatusFilter } from '@/lib/store'
import { isLesson, onList, rankTags, TAG_LISTS, type TagList } from '@/lib/tags'
import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from '@/components/ui/command'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import { Empty, ProjectDot, STATUS_LABEL, StatusMark } from '@/components/bits'
import { defaultMonth, itemColor, Legend, MonthGrid, MonthNav, MonthSummary, MonthTitle, PhoneMonth, SearchField } from '@/components/board'
import { LessonsEmptyHowto } from '@/components/lessons'
import { SavedMark } from '@/components/offline'

export type ListScope = { kind: 'all' } | { kind: 'project'; id: string } | { kind: 'unlinked' } | { kind: 'area'; area: string } | { kind: 'lessons' } | { kind: TagList }

export const scopeKey = (s: ListScope) => (s.kind === 'project' ? `p:${s.id}` : s.kind === 'area' ? `a:${s.area}` : s.kind)

export function inScope(i: Item, s: ListScope): boolean {
  if (s.kind === 'project') return i.projects.includes(s.id)
  if (s.kind === 'unlinked') return !i.projects.length
  if (s.kind === 'area') return inArea(i.area, s.area)
  if (s.kind === 'lessons') return isLesson(i)
  if (isTagList(s)) return onList(s.kind, i)
  return true
}

const isTagList = (s: ListScope): s is { kind: TagList } => s.kind in TAG_LISTS

/** What each tag list holds, its icons to add a page and take it off, and the order the menus offer them in. */
const LIST_UI: Record<TagList, { about: string; add: ReactNode; remove: ReactNode }> = {
  reading: { about: 'Pages you put aside to read.', add: <BookmarkPlusIcon />, remove: <BookmarkMinusIcon /> },
  tasks: { about: 'Pages that still need your answer, comment or decision.', add: <ListPlusIcon />, remove: <ListMinusIcon /> },
}
const LISTS = Object.keys(TAG_LISTS) as TagList[]

const DAY = 86400

function LoadError() {
  const err = useStore((s) => s.loadError)
  const load = useStore((s) => s.loadPages)
  return (
    <Empty title="Could not load the pages" className="my-10">
      <p>{err}</p>
      <Button variant="outline" className="mt-4" onClick={() => load().catch(() => {})}>
        Try again
      </Button>
    </Empty>
  )
}

function ProjectHeader({ id, count }: { id: string; count: number }) {
  const projects = useStore((s) => s.projects)
  const pages = useStore((s) => s.pages)
  const loaded = useStore((s) => s.pagesLoaded)
  const [more, setMore] = useState(false)
  const pr = projects.find((p) => p.id === id)
  const topics = [...new Set(pages.filter((l) => l.projects.includes(id)).map((l) => l.topic).filter(Boolean))]
  const facts = pr ? [pr.status, pr.type, pr.path].filter(Boolean).join(' · ') : ''
  const copyLink = async () => ((await copyText(hereUrl(projectHash(id)))) ? toast.success('Link copied') : toast.error('Could not copy'))
  useCommands(() => [
    ...(pr ? [{ id: 'project.obsidian', name: 'Open in Obsidian', run: () => void window.open(registryUrl(id), '_blank', 'noopener') }] : []),
    { id: 'project.link', name: 'Copy link to this page', run: copyLink },
  ])
  return (
    <section className="flex flex-col gap-1.5 border-b pb-3 desk:mb-1">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h2 className="flex min-w-0 items-center gap-2 text-[15px] font-semibold tracking-[-0.01em]">
          <ProjectDot id={id} className="size-2.5" />
          <span className="break-all">{id}</span>
        </h2>
        <span className="text-[12.5px] text-muted-foreground">
          {facts || (loaded && !pr ? <span className="text-attention">not an open project in the vault</span> : null)}
          {count ? null : loaded ? <span>{facts ? ' · ' : ''}no page linked yet</span> : null}
        </span>
        <span className="flex-1" />
        <span className="flex items-center gap-1 max-desk:-ml-2 max-desk:w-full">
          {pr ? (
            <Button variant="ghost" size="sm" asChild>
              <a href={registryUrl(id)} target="_blank" rel="noopener">
                <ArrowUpRightIcon /> Open in Obsidian
              </a>
            </Button>
          ) : null}
          <Button
            variant="ghost"
            size="sm"
            title="For the project README"
            onClick={copyLink}
          >
            <CopyIcon /> Copy link to this page
          </Button>
        </span>
      </div>
      {pr?.notes ? (
        <p
          onClick={() => setMore(!more)}
          className={cn('max-w-4xl cursor-pointer text-[12.5px] leading-relaxed text-muted-foreground break-keep', !more && 'line-clamp-2 desk:line-clamp-1')}
          title={more ? undefined : 'Show all'}
        >
          {pr.notes}
        </p>
      ) : null}
      {topics.length ? <p className="truncate text-xs text-faint">Topics: {topics.join(' · ')}</p> : null}
      {!count && loaded ? <p className="text-[12.5px] text-muted-foreground">Link a page with “Link to projects” in its bar{pr?.folders?.length ? <>, or save it under <code className="font-mono text-[11.5px]">{pr.folders.join(', ')}</code></> : <>, or list its folders under <code className="font-mono text-[11.5px]">pages:</code> in the project note</>}.</p> : null}
    </section>
  )
}

function ScopeHeader({ scope, count }: { scope: ListScope; count: number }) {
  if (scope.kind === 'project') return <ProjectHeader id={scope.id} count={count} />
  const [title, text] =
    scope.kind === 'unlinked'
      ? ['Not linked yet', 'Pages without a project. Open one and use “Link to projects” in its bar.']
      : scope.kind === 'area'
        ? [scope.area, 'The pages under this folder.']
        : scope.kind === 'lessons'
          ? ['Lessons', 'The pages with the tag lesson.']
          : isTagList(scope)
            ? [TAG_LISTS[scope.kind].title, `${LIST_UI[scope.kind].about} Use “Add to ${TAG_LISTS[scope.kind].name}” in a page’s More menu.`]
            : [null, null]
  if (!title) return null
  return (
    <section className="flex flex-wrap items-baseline gap-x-3 gap-y-1 border-b pb-3 desk:mb-1">
      <h2 className="text-[15px] font-semibold tracking-[-0.01em] break-all">{title}</h2>
      <p className="text-[12.5px] text-muted-foreground">{text}</p>
    </section>
  )
}

/** Open, Sent, Done, Archived, All as tabs, each with its count in the list as filtered by tags and search. */
function StatusTabs({ items }: { items: Item[] }) {
  const status = useStore((s) => s.status)
  const setStatus = useStore((s) => s.setStatus)
  const n = (s: StatusFilter) => (s === 'all' ? items.length : items.filter((i) => i.status === s).length)
  return (
    <div role="radiogroup" aria-label="Status" className="-mb-px flex min-w-0 flex-1 items-stretch gap-3.5 overflow-x-auto [scrollbar-width:none] desk:gap-5 [&::-webkit-scrollbar]:hidden">
      {([...STATUSES, 'all'] as StatusFilter[]).map((s) => {
        const on = status === s
        return (
          <button
            key={s}
            type="button"
            role="radio"
            aria-checked={on}
            onClick={() => setStatus(s)}
            className={cn(
              'inline-flex h-9 shrink-0 items-center gap-1.5 border-b-2 text-[13px] font-medium whitespace-nowrap transition-colors duration-150 outline-none focus-visible:text-foreground',
              on ? 'border-foreground text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground',
            )}
          >
            {s === 'all' ? 'All' : STATUS_LABEL[s]}
            <span className={cn('text-[12px] font-normal tabular-nums', on ? 'text-muted-foreground' : 'text-faint')}>{n(s)}</span>
          </button>
        )
      })}
    </div>
  )
}

/** The Tags menu: every tag of the pages in view with its count, the picked ones first; a page must carry every picked tag. */
function TagMenu({ items }: { items: Item[] }) {
  const tags = useStore((s) => s.tags)
  const toggle = useStore((s) => s.toggleTag)
  const clear = useStore((s) => s.clearTags)
  const ranked = rankTags(items, tags)
  if (!ranked.length) return null
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="sm" className="h-7 shrink-0 gap-1.5 self-center px-2 text-muted-foreground hover:text-foreground data-[state=open]:bg-accent data-[state=open]:text-foreground" aria-label="Filter by tags">
          <TagIcon />
          <span className="max-desk:sr-only">Tags</span>
          {tags.length ? <span className="grid h-4 min-w-4 place-items-center rounded-full bg-foreground px-1 text-[10.5px] font-semibold text-background tabular-nums">{tags.length}</span> : null}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" sideOffset={6} className="w-64 gap-0 p-0">
        <Command loop>
          <CommandInput placeholder="Find a tag…" />
          <CommandList className="max-h-[min(50dvh,20rem)]">
            <CommandEmpty>No tag matches.</CommandEmpty>
            <CommandGroup>
              {ranked.map(({ tag, count }) => {
                const on = tags.includes(tag)
                return (
                  <CommandItem key={tag} value={tag} onSelect={() => toggle(tag)} className="gap-2.5 rounded-[5px] px-2 py-1.5">
                    <span className={cn('grid size-4 shrink-0 place-items-center rounded-[4px] border transition-colors', on ? 'border-primary bg-primary text-primary-foreground' : 'border-input bg-card')}>
                      {on ? <CheckIcon className="size-3" /> : null}
                    </span>
                    <span className="min-w-0 flex-1 truncate text-[13px]">#{tag}</span>
                    <span className="shrink-0 text-[11.5px] text-faint tabular-nums">{count}</span>
                  </CommandItem>
                )
              })}
            </CommandGroup>
          </CommandList>
        </Command>
        {tags.length ? (
          <div className="border-t p-1">
            <Button variant="ghost" size="sm" className="w-full justify-start text-muted-foreground" onClick={clear}>
              <XIcon /> Clear tags
            </Button>
          </div>
        ) : null}
      </PopoverContent>
    </Popover>
  )
}

/** The picked tags under the tabs, each removable, while some are picked. */
function PickedTags() {
  const tags = useStore((s) => s.tags)
  const toggle = useStore((s) => s.toggleTag)
  const clear = useStore((s) => s.clearTags)
  if (!tags.length) return null
  return (
    <div aria-label="Picked tags" className="flex flex-wrap items-center gap-1.5 pt-2.5">
      {tags.map((t) => (
        <button
          key={t}
          type="button"
          onClick={() => toggle(t)}
          aria-label={`Remove tag ${t}`}
          className="inline-flex h-6 items-center gap-1 rounded-full bg-foreground/[0.07] pr-1.5 pl-2.5 text-xs font-medium text-foreground transition-colors duration-150 hover:bg-foreground/[0.11]"
        >
          #{t}
          <XIcon className="size-3 text-muted-foreground" />
        </button>
      ))}
      {tags.length > 1 ? (
        <button type="button" onClick={clear} className="px-1 text-xs text-muted-foreground hover:text-foreground">
          Clear
        </button>
      ) : null}
    </div>
  )
}

function ModeToggle() {
  const mode = useStore((s) => s.mode)
  const setMode = useStore((s) => s.setMode)
  const b = (m: 'list' | 'month', icon: ReactNode, label: string) => (
    <button
      type="button"
      role="radio"
      aria-checked={mode === m}
      onClick={() => setMode(m)}
      className={cn('inline-flex h-7 items-center gap-1.5 rounded-[5px] px-2 text-[12.5px] font-medium transition-colors duration-150 [&_svg]:size-3.5', mode === m ? 'bg-card text-foreground shadow-xs' : 'text-muted-foreground hover:text-foreground')}
    >
      {icon}
      {label}
    </button>
  )
  return (
    <div role="radiogroup" aria-label="View" className="inline-flex shrink-0 items-center gap-0.5 rounded-md bg-foreground/[0.05] p-0.5">
      {b('list', <ListIcon />, 'List')}
      {b('month', <CalendarDaysIcon />, 'Month')}
    </div>
  )
}

const pad = (n: number) => String(n).padStart(2, '0')

/** The heading a page sorts under: Today, Yesterday, This week, then one per month. */
function bucketOf(d: Date, now: Date): string {
  const days = Math.round((new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime() - new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()) / (DAY * 1000))
  if (days <= 0) return 'Today'
  if (days === 1) return 'Yesterday'
  if (days < 7) return 'This week'
  return d.getFullYear() === now.getFullYear() ? MONTHS[d.getMonth()] : `${MONTHS[d.getMonth()]} ${d.getFullYear()}`
}

/** The time beside a row: the hour today and yesterday, day and hour this week, the date before. */
function whenOf(d: Date, bucket: string): string {
  const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`
  if (bucket === 'Today' || bucket === 'Yesterday') return hm
  if (bucket === 'This week') return `${WDAYS[d.getDay()]} ${hm}`
  return `${d.getDate()} ${MONTHS[d.getMonth()].slice(0, 3)}`
}

/** The rows' checkboxes while the list is in select mode. */
interface Picking {
  has(id: string): boolean
  toggle(id: string): void
}

/** Whether a page can join a selection: a page whose data-doc-id other pages share has no status of its own. */
const pickable = (i: Item) => !i.shared?.length

const SWIPE_PX = 96 // how far right a row must be swiped to archive it

/** A row's swipe to the right, touch only: the offset to draw it at and the handlers for its link. The row keeps
    `touch-action: pan-y`, so a vertical drag still scrolls the list (the browser then cancels the pointer). */
function useSwipe(onSwipe: (() => void) | null) {
  const [dx, setDx] = useState(0)
  const start = useRef<{ x: number; id: number } | null>(null)
  const moved = useRef(false)
  const end = (e: PointerEvent, commit: boolean) => {
    if (!start.current || start.current.id !== e.pointerId) return
    start.current = null
    if (commit && dx >= SWIPE_PX) onSwipe?.()
    setDx(0)
  }
  return {
    dx,
    handlers: onSwipe
      ? {
          onPointerDown: (e: PointerEvent) => {
            if (e.pointerType !== 'touch') return
            start.current = { x: e.clientX, id: e.pointerId }
            moved.current = false
          },
          onPointerMove: (e: PointerEvent) => {
            if (!start.current || start.current.id !== e.pointerId) return
            const d = Math.max(0, e.clientX - start.current.x)
            if (!moved.current && d > 8) {
              moved.current = true
              try {
                ;(e.currentTarget as Element).setPointerCapture(e.pointerId) // keeps the row when the finger leaves it
              } catch {
                /* the pointer is already gone */
              }
            }
            if (moved.current) setDx(d)
          },
          onPointerUp: (e: PointerEvent) => end(e, true),
          onPointerCancel: (e: PointerEvent) => end(e, false),
          // a swipe ends with a click on the link: it must not open the page
          onClickCapture: (e: React.MouseEvent) => {
            if (moved.current) {
              e.preventDefault()
              e.stopPropagation()
              moved.current = false
            }
          },
          style: { touchAction: 'pan-y' as const },
        }
      : {},
  }
}

/** The toast's Undo for a status change from `was`: none when the app cannot set `was` (Sent), as the server
    would refuse it. */
function undoTo(id: string, was: Status, patch: (id: string, p: { status: Status }) => Promise<unknown>) {
  return SETTABLE.includes(was) ? { action: { label: 'Undo', onClick: () => void patch(id, { status: was }).catch(() => {}) } } : {}
}

/** A row's status mark as a button: its menu sets the status, with Undo in the toast. It keeps the mark's 7 px box,
    so the row looks the same; it is not positioned, so its ::before takes the row as its box and makes the hit area:
    the row's whole height, from its left edge to where the title starts (the row's px-3, the mark, the gap-3).
    Radix opens the menu on a mouse or pen pointer down; a tap, or a click with no pointer down before it (assistive
    tech), opens it on click, so a scroll that starts on the mark opens nothing and a swipe's click is swallowed by
    the row. */
function RowStatus({ item: i, color }: { item: Item; color?: string }) {
  const patch = useStore((s) => s.patchItem)
  const setOnList = useStore((s) => s.setOnList)
  const [open, setOpen] = useState(false)
  const down = useRef<string | null>(null) // the pointer type of the press this click ends
  const set = (s: Status) => {
    const was = i.status
    if (s === was) return
    patch(i.id, { status: s })
      .then(() => toast.success(`Marked ${STATUS_LABEL[s]}`, { description: i.title, ...undoTo(i.id, was, patch) }))
      .catch(() => {}) // the store shows the error
  }
  return (
    <DropdownMenu open={open} onOpenChange={setOpen}>
      <DropdownMenuTrigger
        aria-label={`Status: ${STATUS_LABEL[i.status]}`}
        title={`${STATUS_LABEL[i.status]}: set the status`}
        onPointerDown={(e) => {
          down.current = e.pointerType
          if (e.pointerType === 'touch') e.preventDefault() // Radix opens on pointer down; a tap opens on click below
        }}
        onClick={() => {
          if (down.current === null || down.current === 'touch') setOpen(true)
          down.current = null
        }}
        className={cn(
          'group/mark z-[1] inline-flex size-[7px] shrink-0 cursor-pointer rounded-full outline-none',
          'before:absolute before:inset-y-0 before:left-0 before:w-[calc(1.5rem+7px)]',
        )}
      >
        <StatusMark
          status={i.status}
          color={color}
          className={cn(
            '-translate-y-px transition-shadow duration-150 group-hover/mark:ring-4 group-hover/mark:ring-foreground/10 group-data-[state=open]/mark:ring-4 group-data-[state=open]/mark:ring-foreground/10',
            'group-focus-visible/mark:ring-2 group-focus-visible/mark:ring-ring group-focus-visible/mark:ring-offset-2 group-focus-visible/mark:ring-offset-background',
          )}
        />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-auto min-w-40">
        {i.status === 'sent' ? (
          <>
            <DropdownMenuLabel className="flex items-center gap-2.5 font-normal text-muted-foreground">
              <StatusMark status="sent" color={color} /> Sent to an agent
            </DropdownMenuLabel>
            <DropdownMenuSeparator />
          </>
        ) : null}
        <DropdownMenuRadioGroup value={i.status} onValueChange={(v) => set(v as Status)}>
          {SETTABLE.map((s) => (
            <DropdownMenuRadioItem key={s} value={s} className="gap-2.5">
              <StatusMark status={s} color={color} /> {STATUS_LABEL[s]}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
        <DropdownMenuSeparator />
        {LISTS.map((l) => {
          const on = onList(l, i)
          return (
            <DropdownMenuItem key={l} className="gap-2.5" onSelect={() => void setOnList(l, i.id, !on).catch(() => {})}>
              {on ? LIST_UI[l].remove : LIST_UI[l].add}
              {on ? `Remove from ${TAG_LISTS[l].name}` : `Add to ${TAG_LISTS[l].name}`}
            </DropdownMenuItem>
          )
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

function Row({ item: i, area, when, prefer, picking }: { item: Item; area: string; when: string; prefer?: string; picking?: Picking }) {
  const sub = areaBelow(i.area, area)
  const t = new Date(i.changed * 1000)
  const facts = [sub, i.topic].filter(Boolean).join(' · ')
  const rowClass = 'group flex items-baseline gap-3 rounded-lg px-3 py-2 transition-colors duration-150 hover:bg-foreground/[0.035] active:bg-foreground/[0.05]'
  const patch = useStore((s) => s.patchItem)
  const to: Status = i.status === 'archived' ? 'open' : 'archived'
  const swipe = useSwipe(
    pickable(i)
      ? () => {
          const was = i.status
          patch(i.id, { status: to })
            .then(() => toast.success(to === 'archived' ? 'Archived' : 'Back to Open', { description: i.title, ...undoTo(i.id, was, patch) }))
            .catch(() => {}) // the store shows the error
        }
      : null,
  )
  const mark = <StatusMark status={i.status} color={itemColor(i, prefer)} className="-translate-y-px" />
  const content = (
    <>
      <span className="min-w-0 flex-1">
          <span className={cn('block text-[14px] leading-snug font-medium group-hover:text-primary', i.status === 'open' ? 'text-foreground' : 'text-foreground/70')}>{i.title}</span>
          {facts || i.projects.length || i.tags.length ? (
            <span className="mt-0.5 flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-[12px] leading-snug text-muted-foreground">
              {facts ? <span className="min-w-0 truncate">{facts}</span> : null}
              {i.projects.map((p) => (
                <span key={p} className="inline-flex items-center gap-1">
                  <ProjectDot id={p} className="size-1.5" />
                  {p}
                </span>
              ))}
              {i.tags.map((t) => (
                <span key={t} className="text-faint">
                  #{t}
                </span>
              ))}
            </span>
          ) : null}
        </span>
      {/* above the link's ::after, so their own tooltips show (a click on them still opens the page) */}
      <SavedMark url={i.url} className="relative z-[1]" />
      <span className="relative z-[1] shrink-0 text-xs whitespace-nowrap text-faint tabular-nums" title={`${STATUS_LABEL[i.status]} · changed ${t.toLocaleString()}`}>
        {when}
      </span>
    </>
  )
  if (picking) {
    const can = pickable(i)
    const on = can && picking.has(i.id)
    return (
      <li>
        <label
          title={can ? i.path : 'Other pages share its data-doc-id: open it to see which'}
          className={cn(rowClass, 'cursor-pointer select-none', on && 'bg-primary/[0.06] hover:bg-primary/[0.08]', !can && 'cursor-not-allowed opacity-55')}
        >
          <Checkbox data-list-row className="translate-y-[3px] scroll-mt-[calc(var(--header-h)+var(--safe-top)+2.5rem)] scroll-mb-[calc(var(--tabbar-h)+var(--safe-bottom)+7rem)] desk:scroll-mb-28" checked={on} disabled={!can} onCheckedChange={() => picking.toggle(i.id)} aria-label={`Select ${i.title}`} />
          {mark}
          {content}
        </label>
      </li>
    )
  }
  const armed = swipe.dx >= SWIPE_PX
  /* the link covers the whole row through its ::after; the status button sits above it, outside the link, and so do
     the saved mark and the timestamp for their tooltips. The li clips sideways, for the swipe. */
  return (
    <li className="relative overflow-x-clip rounded-lg">
      {swipe.dx > 0 ? (
        <span
          aria-hidden
          className={cn(
            'absolute inset-0 flex items-center gap-2 rounded-lg px-4 text-[13px] font-medium transition-colors duration-150',
            armed ? 'bg-primary/15 text-primary' : 'bg-foreground/[0.06] text-muted-foreground',
          )}
        >
          {to === 'archived' ? <ArchiveIcon className="size-4" /> : <ArchiveRestoreIcon className="size-4" />}
          {to === 'archived' ? 'Archive' : 'Open'}
        </span>
      ) : null}
      <div
        className={cn(rowClass, 'relative bg-background has-[a:focus-visible]:bg-primary/[0.07]', !swipe.dx && 'transition-[transform,background-color] duration-200')}
        {...swipe.handlers}
        style={{ ...swipe.handlers.style, transform: swipe.dx ? `translateX(${swipe.dx}px)` : undefined }}
      >
        {pickable(i) ? <RowStatus item={i} color={itemColor(i, prefer)} /> : mark}
        <a
          href={itemHash(i)}
          title={i.path}
          data-list-row
          className="flex min-w-0 scroll-mt-[calc(var(--header-h)+var(--safe-top)+2.5rem)] scroll-mb-[calc(var(--tabbar-h)+var(--safe-bottom)+1rem)] flex-1 desk:scroll-mb-4 items-baseline gap-3 outline-none after:absolute after:inset-0 after:rounded-lg focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-ring/50"
        >
          {content}
        </a>
      </div>
    </li>
  )
}

function Rows({ items, area, prefer, picking }: { items: Item[]; area: string; prefer?: string; picking?: Picking }) {
  /* consecutive runs of the same heading: the list comes newest change first */
  const now = new Date()
  const buckets: { label: string; rows: { item: Item; when: string }[] }[] = []
  for (const i of items) {
    const d = new Date(i.changed * 1000)
    const label = bucketOf(d, now)
    let b = buckets[buckets.length - 1]
    if (!b || b.label !== label) buckets.push((b = { label, rows: [] }))
    b.rows.push({ item: i, when: whenOf(d, label) })
  }
  return (
    <>
      {buckets.map((b, n) => (
        <section key={`${n}-${b.label}`}>
          <h2 className="sticky top-[calc(var(--header-h)+var(--safe-top))] z-10 -mx-1 mt-4 bg-background/90 px-1 py-1.5 text-[11.5px] font-medium tracking-[0.04em] text-faint uppercase backdrop-blur desk:top-0">
            {b.label}
          </h2>
          <ul className="-mx-3 flex flex-col">
            {b.rows.map(({ item, when }) => (
              <Row key={item.url} item={item} area={area} when={when} prefer={prefer} picking={picking} />
            ))}
          </ul>
        </section>
      ))}
    </>
  )
}

const typing = (t: EventTarget | null) => {
  const el = t as HTMLElement | null
  return !!el && (/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable)
}

/** The month board of the pages in view (the list's filters applied). */
function MonthBoard({ items, boardKey, prefer, withProjects }: { items: Item[]; boardKey: string; prefer?: string; withProjects: boolean }) {
  const desk = useIsDesktop()
  const board = useStore((s) => s.board)
  const setBoard = useStore((s) => s.setBoard)
  const q = useStore((s) => s.q)
  const ym = board?.key === boardKey ? board.ym : defaultMonth(items)
  const setYm = (m: string) => setBoard(boardKey, m)
  const inMonth = items.filter((l) => (l.created || '').startsWith(ym))
  useCommands(() => [
    { id: 'month.prev', name: 'Previous month', keys: '←', run: () => setYm(addMonths(ym, -1)) },
    { id: 'month.next', name: 'Next month', keys: '→', run: () => setYm(addMonths(ym, 1)) },
    ...(ym === ymKey(new Date()) ? [] : [{ id: 'month.today', name: 'This month', run: () => setYm(ymKey(new Date())) }]),
  ])

  // ← → change the month (not while typing or with a menu / dialog open)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') || e.metaKey || e.ctrlKey || e.altKey || e.shiftKey || typing(e.target)) return
      if (document.querySelector('[role="dialog"],[role="menu"],[data-slot="popover-content"]')) return
      e.preventDefault()
      setBoard(boardKey, addMonths(ym, e.key === 'ArrowLeft' ? -1 : 1))
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [boardKey, ym, setBoard])

  const summary = <MonthSummary ym={ym} inMonth={inMonth} matches={q.trim() ? items : null} setYm={setYm} projects={withProjects} />
  if (desk)
    return (
      <>
        <header className="flex h-11 shrink-0 items-center gap-2">
          <MonthTitle ym={ym} className="w-[10.75rem] text-lg" />
          <MonthNav ym={ym} setYm={setYm} />
        </header>
        <MonthGrid ym={ym} items={items} prefer={prefer} />
        <footer className="flex h-7 shrink-0 items-end justify-between gap-6 text-xs text-muted-foreground">
          {summary}
          <Legend />
        </footer>
      </>
    )
  return (
    <div className="-mx-4">
      <header className="flex items-center gap-2 px-4 pt-1 pb-2.5">
        <MonthTitle ym={ym} className="flex-1 text-[19px]" />
        <MonthNav ym={ym} setYm={setYm} compact />
      </header>
      <PhoneMonth ym={ym} items={items} prefer={prefer} footer={<div className="flex items-center justify-between gap-3 px-4 pt-1 pb-3 text-xs text-muted-foreground">{summary}</div>} />
    </div>
  )
}

/** Under the list in select mode: how many are picked, Select all shown, the status for the selection and the lists to add it to. */
function SelectBar({ items, sel, setSel, onClose }: { items: Item[]; sel: string[]; setSel: (ids: string[]) => void; onClose: () => void }) {
  const patchMany = useStore((s) => s.patchMany)
  const addManyToList = useStore((s) => s.addManyToList)
  const [busy, setBusy] = useState(false)
  const can = items.filter(pickable)
  const picked = can.filter((i) => sel.includes(i.id))
  const all = can.length > 0 && picked.length === can.length
  const apply = async (s: Status) => {
    if (!picked.length || busy) return
    setBusy(true)
    try {
      await patchMany(picked.map((i) => i.id), s)
      toast.success(`${plural(picked.length, 'page')} marked ${STATUS_LABEL[s]}`)
      setSel([])
    } catch {
      /* toast shown by the store */
    }
    setBusy(false)
  }
  const toList = async (l: TagList) => {
    if (!picked.length || busy) return
    setBusy(true)
    // every page is tried; only the ones that failed stay selected, to try again
    const { name } = TAG_LISTS[l]
    const { added, already, failed } = await addManyToList(l, picked.map((i) => i.id))
    if (failed.length) toast.error(`Added ${added} of ${picked.length - already} to the ${name}; ${failed.length} failed`)
    else toast.success(added ? `${plural(added, 'page')} added to ${name}` : `Already on the ${name}`)
    setSel(failed)
    setBusy(false)
  }
  useCommands(() => [
    ...(can.length ? [{ id: 'select.all', name: all ? 'Select none' : `Select all shown (${can.length})`, run: () => setSel(all ? [] : can.map((i) => i.id)) }] : []),
    ...(picked.length && !busy ? SETTABLE.map((s) => ({ id: `select.${s}`, name: `Mark selected ${STATUS_LABEL[s]}`, run: () => apply(s) })) : []),
    ...(picked.length && !busy ? LISTS.map((l) => ({ id: `select.${l}`, name: `Add selected to ${TAG_LISTS[l].name}`, run: () => toList(l) })) : []),
  ])
  return (
    <div className="fixed inset-x-0 bottom-[calc(var(--tabbar-h)+var(--safe-bottom))] z-20 px-3 pb-2 desk:bottom-0 desk:left-[220px] desk:px-6 desk:pb-4">
      <div role="toolbar" aria-label="Selection" className="mx-auto flex max-w-3xl flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border bg-card/95 px-3 py-2 shadow-lg backdrop-blur">
        <span className="text-[12.5px] font-medium tabular-nums">{picked.length} selected</span>
        <button
          type="button"
          disabled={!can.length}
          onClick={() => setSel(all ? [] : can.map((i) => i.id))}
          className="text-[12.5px] text-muted-foreground underline decoration-border underline-offset-[3px] hover:text-foreground disabled:opacity-50"
        >
          {all ? 'Select none' : `Select all shown (${can.length})`}
        </button>
        <span className="flex-1" />
        <Button variant="ghost" size="icon" className="size-7 desk:hidden" onClick={onClose} aria-label="Leave select mode">
          <XIcon />
        </Button>
        {/* one row of five; below 560 px, where five columns would clip Reading list, the three statuses on one row and
            the two lists on the next (six columns, a status spans two, a list three) */}
        <div className="grid grid-cols-5 gap-1.5 max-desk:w-full max-[559px]:grid-cols-6">
          {SETTABLE.map((s) => (
            <Button key={s} variant="outline" size="sm" className="max-[559px]:col-span-2" disabled={!picked.length || busy} onClick={() => apply(s)}>
              <StatusMark status={s} />
              {STATUS_LABEL[s]}
            </Button>
          ))}
          {LISTS.map((l) => (
            <Button key={l} variant="outline" size="sm" className="max-[559px]:col-span-3" disabled={!picked.length || busy} onClick={() => toList(l)} title={`Add the selected pages to the ${TAG_LISTS[l].name}`}>
              {LIST_UI[l].add}
              {TAG_LISTS[l].title}
            </Button>
          ))}
        </div>
      </div>
    </div>
  )
}

export function ListView({ scope }: { scope: ListScope }) {
  const desk = useIsDesktop()
  const pages = useStore((s) => s.pages)
  const loaded = useStore((s) => s.pagesLoaded)
  const err = useStore((s) => s.loadError)
  const status = useStore((s) => s.status)
  const tags = useStore((s) => s.tags)
  const q = useStore((s) => s.q)
  const mode = useStore((s) => s.mode)
  const key = scopeKey(scope)
  const pid = scope.kind === 'project' ? scope.id : undefined
  const area = scope.kind === 'area' ? scope.area : ''

  const base = useMemo(() => pages.filter((i) => inScope(i, scope)), [pages, key]) // eslint-disable-line react-hooks/exhaustive-deps
  const searched = useMemo(() => base.filter((i) => matchesSearch(i, q)), [base, q])
  const tagged = filterItems(searched, 'all', tags)
  const shown = filterItems(tagged, status, [])
  const month = mode === 'month'
  const [selecting, setSelecting] = useState(false)
  const [sel, setSel] = useState<string[]>([])
  const picking = selecting && !month
  const stopPicking = () => {
    setSelecting(false)
    setSel([])
  }

  // Escape leaves select mode (not while typing or with a dialog or menu open)
  useEffect(() => {
    if (!picking) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || typing(e.target) || document.querySelector('[role="dialog"],[role="menu"]')) return
      setSelecting(false)
      setSel([])
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [picking])

  // Vim keys: j, k, gg and G move a cursor over the rows (lib/list-keys.ts)
  useListKeys(loaded && !month)

  // the palette's commands for the tabs, the view switch, the search box, the Tags menu and Select
  useCommands(() => {
    const s = useStore.getState()
    return [
      ...([...STATUSES, 'all'] as StatusFilter[])
        .filter((x) => x !== status)
        .map((x) => ({ id: `status.${x}`, name: `Show ${x === 'all' ? 'All' : STATUS_LABEL[x]}`, run: () => s.setStatus(x) })),
      month ? { id: 'view.list', name: 'List view', run: () => s.setMode('list') } : { id: 'view.month', name: 'Month view', run: () => s.setMode('month') },
      { id: 'search', name: 'Search', keys: '/', run: () => document.querySelector<HTMLInputElement>('input[data-slot="search"]')?.focus() },
      ...rankTags(filterItems(searched, status, []), tags).map(({ tag }) => ({ id: `tag.${tag}`, name: tags.includes(tag) ? `Remove tag #${tag}` : `Filter by #${tag}`, run: () => s.toggleTag(tag) })),
      ...(tags.length ? [{ id: 'tags.clear', name: 'Clear tags', run: s.clearTags }] : []),
      ...(month ? [] : [picking ? { id: 'select.leave', name: 'Leave select mode', run: stopPicking } : { id: 'select', name: 'Select pages', run: () => setSelecting(true) }]),
    ]
  }, 0)

  const body = !loaded ? (
    <div className="mt-4 flex flex-col gap-2">
      <Skeleton className="h-14 w-full rounded-[10px]" />
      <Skeleton className="h-14 w-full rounded-[10px]" />
      <Skeleton className="h-14 w-full rounded-[10px]" />
    </div>
  ) : err && !pages.length ? (
    <LoadError />
  ) : !pages.length ? (
    <LessonsEmptyHowto />
  ) : isTagList(scope) && !base.length ? (
    <Empty title={`Nothing on the ${TAG_LISTS[scope.kind].name}`} className="mt-4">
      Open a page and use “Add to {TAG_LISTS[scope.kind].name}” in its More menu, or the menu of a row’s status mark in any list.
    </Empty>
  ) : month ? (
    <MonthBoard items={shown} boardKey={key} prefer={pid} withProjects={scope.kind === 'all'} />
  ) : !shown.length ? (
    <Empty title={status === 'all' ? 'No page matches' : `Nothing ${STATUS_LABEL[status].toLowerCase()} here`} className="mt-4">
      {q.trim() || tags.length ? 'Try other words or tags, or another status.' : status === 'all' ? 'No page in this list yet.' : 'Pick another status above, or All.'}
    </Empty>
  ) : (
    <Rows
      items={shown}
      area={area}
      prefer={pid}
      picking={picking ? { has: (id) => sel.includes(id), toggle: (id) => setSel(sel.includes(id) ? sel.filter((x) => x !== id) : [...sel, id]) } : undefined}
    />
  )

  return (
    <div className={cn('mx-auto flex w-full flex-col px-4 pt-3 pb-12 desk:px-6', month && desk ? 'h-dvh min-h-[38rem] max-w-none pb-3' : 'max-w-3xl desk:pt-6', picking && 'pb-36 desk:pb-24')}>
      <ScopeHeader scope={scope} count={base.length} />
      <div className="flex shrink-0 flex-col pt-2 pb-1">
        <div className="flex items-center gap-2">
          <SearchField className={cn('min-w-0 flex-1', month && 'desk:max-w-md')} compact={!desk} />
          {month ? <span className="flex-1 max-desk:hidden" /> : null}
          {month ? null : (
            <Button
              variant={picking ? 'secondary' : 'ghost'}
              size="sm"
              aria-pressed={picking}
              title={picking ? 'Leave select mode' : 'Pick pages and set their status at once'}
              onClick={() => (picking ? stopPicking() : setSelecting(true))}
              className="max-desk:px-2"
            >
              {picking ? <XIcon /> : <ListChecksIcon />}
              <span className="max-desk:sr-only">{picking ? 'Cancel' : 'Select'}</span>
            </Button>
          )}
          <ModeToggle />
        </div>
        <div className="mt-2 flex items-stretch gap-2 border-b">
          <StatusTabs items={tagged} />
          <TagMenu items={filterItems(searched, status, [])} />
        </div>
        <PickedTags />
      </div>
      {body}
      {picking && loaded && pages.length ? <SelectBar items={shown} sel={sel} setSel={setSel} onClose={stopPicking} /> : null}
    </div>
  )
}
