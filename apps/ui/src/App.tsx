import { useEffect, useRef } from 'react'
import { toast } from 'sonner'
import { autoSave, onNewerLists, onNewWorker } from '@/lib/offline'
import { useIsDesktop } from '@/lib/hooks'
import { appHash, navigate, pageHash, parse, useHash } from '@/lib/router'
import { savable, useStore } from '@/lib/store'
import { TAG_LISTS } from '@/lib/tags'
import { Toaster } from '@/components/ui/sonner'
import { TooltipProvider } from '@/components/ui/tooltip'
import { AppShell } from '@/components/shell'
import { OfflineBadge } from '@/components/offline'
import { AppPalette } from '@/components/palette'
import { AppView } from '@/views/AppView'
import { ListView } from '@/views/LibraryView'
import { LessonRedirect, PageView } from '@/views/PageView'

export default function App() {
  const hash = useHash()
  const route = parse(hash)
  const desk = useIsDesktop()
  const back = useRef('#/') // the list a page was opened from

  // first load, and fresh lists whenever the app comes back to the front or back online, or the server answers after the
  // offline worker had to show the lists it saved (onNewerLists); each list loaded from the
  // server has the offline worker save its Open pages (lib/offline.ts autoSave: on load, then at most every 30 min)
  useEffect(() => {
    const save = (reason: 'load' | 'visible' | 'online') => autoSave(savable(useStore.getState()), reason)
    useStore.getState().loadPages().then(
      () => save('load'),
      (e) => toast.error(`Could not load the pages: ${(e as Error).message}`),
    )
    let last = Date.now()
    const again = () => {
      if (document.visibilityState !== 'visible' || Date.now() - last < 5000) return
      last = Date.now()
      useStore.getState().loadPages().then(() => save('visible'), () => {})
    }
    const online = () => {
      useStore.getState().loadPages().then(() => save('online'), () => {})
    }
    document.addEventListener('visibilitychange', again)
    window.addEventListener('focus', again)
    window.addEventListener('online', online)
    const stop = onNewerLists(online)
    const stopSaving = onNewWorker(() => save('load'))
    return () => {
      stop()
      stopSaving()
      document.removeEventListener('visibilitychange', again)
      window.removeEventListener('focus', again)
      window.removeEventListener('online', online)
    }
  }, [])

  useEffect(() => {
    if (route.name === 'lesson' || route.name === 'page' || route.name === 'app') return // the reader sets the page title
    back.current = hash || '#/'
    document.title =
      route.name === 'project'
        ? `${route.id} · Tidemark`
        : route.name === 'area'
          ? `${route.area} · Tidemark`
          : route.name === 'lessons'
            ? 'Lessons · Tidemark'
            : route.name === 'reading' || route.name === 'tasks'
              ? `${TAG_LISTS[route.name].title} · Tidemark`
              : 'Tidemark'
    window.scrollTo(0, 0)
  }, [hash]) // eslint-disable-line react-hooks/exhaustive-deps

  // a link to an app in the page reader (an old one, Copy link) goes on to the app, and one to a page that is no app
  // any more to the page reader
  const goesTo = useStore((s) =>
    route.name === 'page' && s.apps.some((a) => a.url === route.url)
      ? appHash(route.url)
      : route.name === 'app' && s.pages.some((p) => p.url === route.url)
        ? pageHash(route.url)
        : null,
  )
  useEffect(() => {
    if (goesTo) navigate(goesTo, { replace: true })
  }, [goesTo])

  let view: React.ReactNode
  switch (route.name) {
    case 'lesson':
      view = <LessonRedirect slug={route.slug} />
      break
    case 'project':
      view = <ListView scope={{ kind: 'project', id: route.id }} />
      break
    case 'unlinked':
      view = <ListView scope={{ kind: 'unlinked' }} />
      break
    case 'reading':
    case 'tasks':
    case 'lessons':
      view = <ListView scope={{ kind: route.name }} />
      break
    case 'area':
      view = <ListView scope={{ kind: 'area', area: route.area }} />
      break
    case 'page':
      view = <PageView url={route.url} backHash={back.current} />
      break
    case 'app':
      view = <AppView key={route.url} url={route.url} backHash={back.current} />
      break
    default:
      view = <ListView scope={{ kind: 'all' }} />
  }

  return (
    <TooltipProvider delayDuration={400} skipDelayDuration={200}>
      <AppShell route={route}>{view}</AppShell>
      <OfflineBadge />
      <AppPalette off={route.name === 'page' || route.name === 'lesson' || route.name === 'app'} />
      <Toaster
        position={desk ? 'bottom-right' : 'top-center'}
        offset={desk ? { right: 20, bottom: 64 } : undefined}
        mobileOffset={{ top: 'calc(var(--safe-top) + 3.75rem)', left: '0.75rem', right: '0.75rem' }}
        closeButton={desk}
      />
    </TooltipProvider>
  )
}
