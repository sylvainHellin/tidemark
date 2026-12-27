/* App frame. Desktop (>= 900 px): a narrow sidebar. Phone: a slim header + bottom tab bar. The readers use the whole screen.
   Below All pages, the reading list (the pages with the tag reading-list), then the task list (the pages with the tag
   task-list), then the lessons, then one entry per app (a page marked tidemark-kind app, in no list). The sidebar's lower list narrows the one list: the projects (and "Not linked yet"), then the areas (group, then its
   sub-areas once the group is picked), counted for the status picked in the list; on a phone the header title is the
   same picker. */
import { useState, type ReactNode } from 'react'
import { AppWindowIcon, ArrowUpRightIcon, BookIcon, BookOpenIcon, BookmarkIcon, CheckIcon, ChevronDownIcon, FilesIcon, RefreshCwIcon, SquareCheckIcon } from 'lucide-react'
import { toast } from 'sonner'
import { VAULT, type AppPage } from '@/lib/api'
import { areaGroups, groupOf } from '@/lib/areas'
import { useCommands, type Cmd } from '@/lib/commands'
import type { Route } from '@/lib/router'
import { appHash, areaHash, lessonsHash, navigate, projectHash, readingHash, tasksHash } from '@/lib/router'
import { filterItems, useStore } from '@/lib/store'
import { isLesson, onReadingList, onTaskList } from '@/lib/tags'
import { toggleMode, useTheme } from '@/lib/theme'
import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { IconTip, ProjectDot } from './bits'
import { AutoSaveMenuItem, AutoSaveRow, ResetOfflineMenuItem, ResetOfflineRow } from './offline'
import { ThemeButton } from './theme-toggle'

export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 64 64" className={className} aria-hidden>
      {/* the same geometry as template/icon/icon.svg, in the theme's colours */}
      <rect width="64" height="64" rx="17.6" fill="var(--primary)" />
      <path d="M15.5 24.5q5.5-6.5 11 0t11 0t11 0M15.5 37h33M15.5 46.5h20" fill="none" stroke="var(--primary-foreground)" strokeWidth="5.4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

/** Refresh, one for the frame: the sidebar, the phone header and the palette run it and show it busy together. */
function useRefresh() {
  const loadPages = useStore((s) => s.loadPages)
  const [busy, setBusy] = useState(false)
  return {
    busy,
    run: async () => {
      setBusy(true)
      try {
        await loadPages()
        toast.success('Updated')
      } catch (e) {
        toast.error((e as Error).message)
      }
      setBusy(false)
    },
  }
}

/** The pages of the status picked in the list. */
function useCounted() {
  const pages = useStore((s) => s.pages)
  const status = useStore((s) => s.status)
  return filterItems(pages, status, [])
}

/** Pages per project (and without one), as the list counts them. */
function useProjectCounts() {
  const shown = useCounted()
  const per = new Map<string, number>()
  for (const l of shown) for (const p of l.projects) per.set(p, (per.get(p) || 0) + 1)
  const ids = [...per.keys()].sort((a, b) => a.localeCompare(b))
  return {
    total: shown.length,
    per,
    ids,
    unlinked: shown.filter((l) => !l.projects.length).length,
    reading: shown.filter(onReadingList).length,
    tasks: shown.filter(onTaskList).length,
    lessons: shown.filter(isLesson).length,
  }
}

/** The areas, as groups with their sub-areas, and the area picked in the route. */
function useAreas(route: Route) {
  const pages = useCounted()
  return { groups: areaGroups(pages), total: pages.length, area: route.name === 'area' ? route.area : '' }
}

function AreaList({ route }: { route: Route }) {
  const { groups, total, area } = useAreas(route)
  const open = groupOf(area)
  const link = (key: string, a: string, text: string, n: number, sub = false) => (
    <a key={key} href={areaHash(a)} aria-current={area === a ? 'page' : undefined} className={cn(sideItem, sub && 'pl-[1.6rem] text-[12.5px]')}>
      <span className="min-w-0 flex-1 truncate">{text}</span>
      <span className="text-[11.5px] font-normal text-faint tabular-nums">{n}</span>
    </a>
  )
  if (!total) return null
  return (
    <>
      <div className="mt-5 mb-1 px-2 text-[11.5px] font-medium text-faint">Areas</div>
      {groups.map((g) => (
        <div key={g.id} className="flex flex-col gap-px">
          {link(g.id, g.id, g.id, g.n)}
          {open === g.id ? g.subs.map(([a, n]) => link(a, a, a.slice(g.id.length + 1), n, true)) : null}
        </div>
      ))}
    </>
  )
}

const sideItem =
  'flex h-7 items-center gap-2 rounded-md px-2 text-[13px] text-sidebar-foreground transition-colors duration-150 hover:bg-foreground/[0.04] hover:text-foreground aria-[current=page]:bg-foreground/[0.06] aria-[current=page]:font-medium aria-[current=page]:text-foreground'

/** The icons an app page can ask for with its tidemark-icon marker; any other name shows the window. */
const APP_ICONS = new Map([['book-open', BookOpenIcon]])

function AppIcon({ app, className }: { app: AppPage; className?: string }) {
  const Icon = APP_ICONS.get(app.icon ?? '') ?? AppWindowIcon
  return <Icon className={className} />
}

function NavItem({ href, icon, label, active, count }: { href: string; icon: ReactNode; label: string; active: boolean; count?: number }) {
  return (
    <a href={href} aria-current={active ? 'page' : undefined} className={cn(sideItem, '[&_svg]:size-[15px] [&_svg]:text-muted-foreground aria-[current=page]:[&_svg]:text-foreground')}>
      {icon}
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {count ? <span className="text-[11.5px] font-normal text-faint tabular-nums">{count}</span> : null}
    </a>
  )
}

type Refresh = ReturnType<typeof useRefresh>

function Sidebar({ route, refresh }: { route: Route; refresh: Refresh }) {
  const { total, per, ids, unlinked, reading, tasks, lessons } = useProjectCounts()
  const areas = useAreas(route)
  const apps = useStore((s) => s.apps)
  const dark = useTheme((s) => s.mode) === 'dark'
  // the sidebar's links and buttons (mounted on a phone too, where the header and tab bar offer the same)
  useCommands(() => {
    const go = (id: string, name: string, hash: string, here: boolean, keywords?: string[]): Cmd[] =>
      here ? [] : [{ id, name, keywords, run: () => navigate(hash) }]
    const open = groupOf(areas.area)
    return [
      ...go('app.all', 'All pages', '#/', route.name === 'home', ['home', 'homepage', 'go home', 'back home', 'library']),
      ...go('app.reading', 'Reading list', readingHash, route.name === 'reading', ['read later', 'bookmarks']),
      ...go('app.tasks', 'Task list', tasksHash, route.name === 'tasks', ['to do', 'todo', 'tasks', 'to answer', 'action']),
      ...go('app.lessons', 'Lessons', lessonsHash, route.name === 'lessons'),
      ...apps.flatMap((a) => go(`app.app.${a.url}`, a.title, appHash(a.url), false, ['app'])),
      ...ids.flatMap((id) => go(`app.project.${id}`, `Project: ${id}`, projectHash(id), route.name === 'project' && route.id === id)),
      ...(unlinked ? go('app.unlinked', 'Not linked yet', '#/unlinked', route.name === 'unlinked') : []),
      ...(areas.total
        ? areas.groups.flatMap((g) => [
            ...go(`app.area.${g.id}`, `Area: ${g.id}`, areaHash(g.id), areas.area === g.id),
            ...(open === g.id ? g.subs.flatMap(([a]) => go(`app.area.${a}`, `Area: ${a}`, areaHash(a), areas.area === a)) : []),
          ])
        : []),
      { id: 'app.theme', name: dark ? 'Light mode' : 'Dark mode', run: toggleMode },
      ...(refresh.busy ? [] : [{ id: 'app.refresh', name: 'Refresh', run: refresh.run }]),
      { id: 'app.vault', name: 'Open the vault', run: () => window.open(VAULT, '_blank', 'noopener') },
    ]
  }, 2)
  return (
    <aside className="fixed inset-y-0 left-0 z-30 hidden w-[220px] flex-col border-r bg-sidebar desk:flex">
      <div className="flex h-12 shrink-0 items-center gap-2 pr-2 pl-4">
        <LogoMark className="size-[18px]" />
        <a href="#/" className="flex-1 text-[13.5px] font-semibold tracking-[-0.01em]">
          Tidemark
        </a>
        <ThemeButton size="icon-sm" iconClassName="size-3.5" />
        <IconTip label="Refresh the pages">
          <Button variant="ghost" size="icon-sm" onClick={refresh.run} disabled={refresh.busy} aria-label="Refresh">
            <RefreshCwIcon className={cn('size-3.5', refresh.busy && 'animate-spin')} />
          </Button>
        </IconTip>
      </div>
      <nav className="flex flex-col gap-px px-2 pt-1">
        <NavItem href="#/" icon={<FilesIcon />} label="All pages" active={route.name === 'home'} count={total} />
        <NavItem href={readingHash} icon={<BookmarkIcon />} label="Reading list" active={route.name === 'reading'} count={reading} />
        <NavItem href={tasksHash} icon={<SquareCheckIcon />} label="Task list" active={route.name === 'tasks'} count={tasks} />
        <NavItem href={lessonsHash} icon={<BookIcon />} label="Lessons" active={route.name === 'lessons'} count={lessons} />
        {apps.map((a) => (
          <NavItem key={a.url} href={appHash(a.url)} icon={<AppIcon app={a} />} label={a.title} active={false} />
        ))}
      </nav>
      <div className="mt-6 flex min-h-0 flex-1 flex-col gap-px overflow-y-auto px-2 pb-3">
        <div className="mb-1 px-2 text-[11.5px] font-medium text-faint">Projects</div>
        {ids.map((id) => (
          <a key={id} href={projectHash(id)} aria-current={route.name === 'project' && route.id === id ? 'page' : undefined} className={sideItem}>
            <ProjectDot id={id} className="mx-1 size-[7px]" />
            <span className="min-w-0 flex-1 truncate">{id}</span>
            <span className="text-[11.5px] font-normal text-faint tabular-nums">{per.get(id)}</span>
          </a>
        ))}
        {unlinked ? (
          <a href="#/unlinked" aria-current={route.name === 'unlinked' ? 'page' : undefined} className={cn(sideItem, 'text-muted-foreground')}>
            <span aria-hidden className="mx-1 size-[7px] shrink-0 rounded-full border-[1.5px] border-dashed border-faint" />
            <span className="min-w-0 flex-1 truncate">Not linked yet</span>
            <span className="text-[11.5px] font-normal text-faint tabular-nums">{unlinked}</span>
          </a>
        ) : null}
        {!ids.length && !unlinked ? <p className="px-2 text-xs text-faint">No projects linked yet.</p> : null}
        <AreaList route={route} />
      </div>
      <div className="flex flex-col gap-px border-t px-2 py-2">
        <AutoSaveRow />
        <ResetOfflineRow />
        <a href={VAULT} target="_blank" rel="noopener" className="flex h-7 items-center gap-1 rounded-md px-2 text-[12.5px] text-muted-foreground transition-colors duration-150 hover:bg-foreground/[0.04] hover:text-foreground">
          Vault <ArrowUpRightIcon className="size-3" />
        </a>
      </div>
    </aside>
  )
}

/** Phone: the header title picks the list: all pages, the reading list, the task list, the lessons, one project, not linked, one area; an app opens from it too. */
function FilterMenu({ route }: { route: Route }) {
  const { total, per, ids, unlinked, reading, tasks, lessons } = useProjectCounts()
  const { groups, area } = useAreas(route)
  const apps = useStore((s) => s.apps)
  const label =
    route.name === 'project'
      ? route.id
      : route.name === 'unlinked'
        ? 'Not linked yet'
        : route.name === 'area'
          ? route.area
          : route.name === 'reading'
            ? 'Reading list'
            : route.name === 'tasks'
              ? 'Task list'
              : route.name === 'lessons'
                ? 'Lessons'
                : 'All pages'
  const row = (key: string, href: string, icon: ReactNode, text: string, n: number | null, on: boolean) => (
    <DropdownMenuItem key={key} onSelect={() => navigate(href)} className="gap-2.5">
      {icon}
      <span className="min-w-0 flex-1 truncate">{text}</span>
      <span className="text-xs text-faint tabular-nums">{n}</span>
      <CheckIcon className={cn('size-4 text-primary', !on && 'invisible')} />
    </DropdownMenuItem>
  )
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="quiet" className="h-8 max-w-[70vw] gap-1.5 px-2 text-base font-semibold tracking-[-0.015em]">
          {route.name === 'project' ? <ProjectDot id={route.id} /> : null}
          <span className="truncate">{label}</span>
          <ChevronDownIcon className="size-4 text-muted-foreground" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-h-[70vh] w-72 max-w-[calc(100vw-1rem)] overflow-y-auto">
        {row('all', '#/', <FilesIcon className="text-muted-foreground" />, 'All pages', total, route.name === 'home')}
        {row('reading', readingHash, <BookmarkIcon className="text-muted-foreground" />, 'Reading list', reading, route.name === 'reading')}
        {row('tasks', tasksHash, <SquareCheckIcon className="text-muted-foreground" />, 'Task list', tasks, route.name === 'tasks')}
        {row('lessons', lessonsHash, <BookIcon className="text-muted-foreground" />, 'Lessons', lessons, route.name === 'lessons')}
        {apps.map((a) => row(`app:${a.url}`, appHash(a.url), <AppIcon app={a} className="text-muted-foreground" />, a.title, null, false))}
        {unlinked
          ? row('un', '#/unlinked', <span className="mx-1 size-[7px] shrink-0 rounded-full border-[1.5px] border-dashed border-faint" />, 'Not linked yet', unlinked, route.name === 'unlinked')
          : null}
        {ids.length ? <DropdownMenuLabel>Projects</DropdownMenuLabel> : null}
        {ids.map((id) => row(id, projectHash(id), <ProjectDot id={id} className="mx-1 size-[7px]" />, id, per.get(id)!, route.name === 'project' && route.id === id))}
        {groups.length ? (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuLabel>Areas</DropdownMenuLabel>
          </>
        ) : null}
        {groups.map((g) => [
          row(g.id, areaHash(g.id), <span className="mx-1 size-[7px] shrink-0" />, g.id, g.n, area === g.id),
          ...(area === g.id || area.startsWith(`${g.id}/`)
            ? g.subs.map(([a, n]) => row(a, areaHash(a), <span className="mx-1 size-[7px] shrink-0" />, a.slice(g.id.length + 1), n, area === a))
            : []),
        ])}
        <DropdownMenuSeparator />
        <AutoSaveMenuItem />
        <ResetOfflineMenuItem />
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

function MobileHeader({ route, refresh }: { route: Route; refresh: Refresh }) {
  return (
    <header className="sticky top-0 z-30 border-b border-foreground/[0.06] bg-background/80 pt-[var(--safe-top)] backdrop-blur-xl backdrop-saturate-150 desk:hidden">
      <div className="flex h-[var(--header-h)] items-center gap-1 px-2">
        <FilterMenu route={route} />
        <span className="flex-1" />
        <ThemeButton iconClassName="size-[17px]" />
        <Button variant="ghost" size="icon" onClick={refresh.run} disabled={refresh.busy} aria-label="Refresh">
          <RefreshCwIcon className={cn('size-[17px]', refresh.busy && 'animate-spin')} />
        </Button>
      </div>
    </header>
  )
}

/** Phone: all pages and the two lists put together by hand; a list picked in the header (a project, an area, the lessons)
    counts as Pages. */
function TabBar({ route }: { route: Route }) {
  const here = route.name === 'reading' || route.name === 'tasks' ? route.name : 'pages'
  const tab = (key: typeof here, href: string, icon: ReactNode, label: string) => (
    <a
      href={href}
      aria-current={here === key ? 'page' : undefined}
      className={cn(
        'flex h-[var(--tabbar-h)] flex-1 flex-col items-center justify-center gap-[3px] text-[10.5px] font-medium text-muted-foreground transition-colors duration-150',
        here === key && 'text-primary',
      )}
    >
      <span className="[&_svg]:size-5 [&_svg]:stroke-[1.75]">{icon}</span>
      {label}
    </a>
  )
  return (
    <nav className="fixed inset-x-0 bottom-0 z-30 flex border-t border-foreground/[0.06] bg-background/75 pb-[var(--safe-bottom)] backdrop-blur-xl backdrop-saturate-150 desk:hidden">
      {tab('pages', '#/', <FilesIcon />, 'Pages')}
      {tab('reading', readingHash, <BookmarkIcon />, 'Reading list')}
      {tab('tasks', tasksHash, <SquareCheckIcon />, 'Task list')}
    </nav>
  )
}

export function AppShell({ route, children }: { route: Route; children: ReactNode }) {
  const refresh = useRefresh()
  if (route.name === 'lesson' || route.name === 'page' || route.name === 'app') return <>{children}</>
  return (
    <div className="min-h-dvh">
      <Sidebar route={route} refresh={refresh} />
      <MobileHeader route={route} refresh={refresh} />
      <main className="pb-[calc(var(--tabbar-h)+var(--safe-bottom))] desk:pb-0 desk:pl-[220px]">{children}</main>
      <TabBar route={route} />
    </div>
  )
}
