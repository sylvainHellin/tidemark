/* The app's command palette: Cmd+K (Ctrl+K off the Mac), or : with Vim keys outside a text box (lib/list-keys.ts),
   while no page is open; a page's own palette takes Cmd+K in the
   reader (views/PageView.tsx). It lists the commands the mounted views offer as it opens (lib/commands.ts), recent ones
   first (localStorage tl-palette-recent; pages are not remembered), and once something is typed the library's pages by title, topic, area and
   path. Enter closes the palette, gives the focus back and runs the command as the views offer it now, so one their
   buttons no longer offer (the view changed or the button is off) runs nothing; Esc only closes it. The look
   is the page palette's (template/report.css .bn-pal). */
import { useEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { Command, defaultFilter } from 'cmdk'
import { viewCommands, type Cmd } from '@/lib/commands'
import { BLOCKING, typingIn, vimKeys } from '@/lib/list-keys'
import { itemHash, navigate } from '@/lib/router'
import { useStore } from '@/lib/store'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { Kbd } from './bits'

const RECENT = 'tl-palette-recent'

function recentIds(): string[] {
  try {
    const a = JSON.parse(localStorage.getItem(RECENT) || '[]')
    return Array.isArray(a) ? a : []
  } catch {
    return []
  }
}

function noteRecent(id: string) {
  try {
    localStorage.setItem(RECENT, JSON.stringify([id, ...recentIds().filter((x) => x !== id)].slice(0, 12)))
  } catch {
    /* private mode */
  }
}

/** Recent commands first, in the order they were last run, then the rest in the views' order. */
function byRecent(cmds: Cmd[]): Cmd[] {
  const rank = new Map(recentIds().map((id, i) => [id, i]))
  const r = (c: Cmd) => rank.get(c.id) ?? 1e9
  return cmds.map((c, i) => ({ c, i })).sort((a, b) => r(a.c) - r(b.c) || a.i - b.i).map((x) => x.c)
}

const row = 'flex cursor-pointer items-center gap-3 rounded-md px-[0.7rem] py-2 text-[0.9rem] leading-[1.3] text-foreground data-[selected=true]:bg-muted'

export function AppPalette({ off }: { off: boolean }) {
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const [cmds, setCmds] = useState<Cmd[]>([])
  const pages = useStore((s) => s.pages)
  const prev = useRef<HTMLElement | null>(null)
  const ran = useRef(false)
  const openRef = useRef(open)
  openRef.current = open
  useEffect(() => {
    if (off) setOpen(false)
  }, [off])

  useEffect(() => {
    if (off) return
    const onKey = (e: KeyboardEvent) => {
      if (e.isComposing) return
      const colon = e.key === ':' && !e.metaKey && !e.ctrlKey && !e.altKey && !openRef.current && !typingIn(e.target) && vimKeys()
      if (!colon) {
        if (!(e.metaKey || e.ctrlKey) || e.altKey || e.shiftKey) return
        if (e.key.toLowerCase() !== 'k' && e.code !== 'KeyK') return
      }
      if (openRef.current) {
        e.preventDefault()
        setOpen(false)
        return
      }
      if (document.querySelector(BLOCKING)) return
      e.preventDefault()
      prev.current = document.activeElement as HTMLElement | null
      ran.current = false
      setCmds(byRecent(viewCommands()))
      setQ('')
      setOpen(true)
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [off])

  // close at once (no exit animation, so Cmd+K right after finds no dialog), hand the focus back, then run
  const run = (go: (() => void) | undefined, id?: string) => {
    ran.current = true
    flushSync(() => setOpen(false))
    if (prev.current?.isConnected) prev.current.focus()
    if (!go) return
    if (id) noteRecent(id)
    go()
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent
        showCloseButton={false}
        aria-describedby={undefined}
        onCloseAutoFocus={(e) => {
          e.preventDefault()
          if (!ran.current && prev.current?.isConnected) prev.current.focus()
        }}
        className="top-[min(14vh,8rem)] flex max-h-[min(30rem,calc(100dvh-3rem))] w-[min(34rem,calc(100%-1.5rem))] max-w-none translate-y-0 flex-col gap-0 overflow-hidden p-0 data-closed:animate-none! sm:max-w-none max-[720px]:top-[calc(var(--safe-top)+var(--header-h)+0.5rem)]"
      >
        <DialogTitle className="sr-only">Commands</DialogTitle>
        <Command loop filter={(_v, search, keywords) => defaultFilter((keywords || []).join(' '), search)} className="flex min-h-0 flex-1 flex-col">
          <Command.Input
            value={q}
            onValueChange={setQ}
            placeholder="Type a command"
            spellCheck={false}
            className="w-full flex-none border-b bg-transparent px-[1.1rem] py-[0.85rem] text-base leading-[1.4] text-foreground outline-none placeholder:text-faint"
          />
          <Command.List aria-label="Commands" className="min-h-0 flex-1 overflow-y-auto p-[0.35rem]">
            <Command.Empty className="px-[0.75rem] py-[0.55rem] text-[0.9rem] text-muted-foreground">No command matches</Command.Empty>
            {cmds.map((c) => (
              <Command.Item key={c.id} value={c.id} keywords={[c.name, ...(c.keywords || [])]} onSelect={() => run(viewCommands().find((x) => x.id === c.id)?.run, c.id)} className={row}>
                <span className="min-w-0 flex-1 truncate">{c.name}</span>
                {c.keys ? (
                  <span aria-hidden className="flex-none">
                    <Kbd>{c.keys}</Kbd>
                  </span>
                ) : null}
              </Command.Item>
            ))}
            {q.trim() ? (
              <Command.Group heading="Pages" className="[&_[cmdk-group-heading]]:px-[0.7rem] [&_[cmdk-group-heading]]:pt-2 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:text-xs [&_[cmdk-group-heading]]:font-medium [&_[cmdk-group-heading]]:text-faint">
                {pages.map((p) => (
                  <Command.Item
                    key={p.url}
                    value={`page:${p.url}`}
                    keywords={[p.title, p.topic, p.area, p.path]}
                    onSelect={() => run(() => navigate(itemHash(p)))}
                    className={row}
                  >
                    <span className="min-w-0 flex-1 truncate">{p.title}</span>
                    {p.area ? (
                      <span aria-hidden className="max-w-[40%] flex-none truncate text-[0.8rem] text-muted-foreground">
                        {p.area}
                      </span>
                    ) : null}
                  </Command.Item>
                ))}
              </Command.Group>
            ) : null}
          </Command.List>
        </Command>
        <p className="m-0 flex flex-none items-center gap-1 border-t px-[1.1rem] py-2 text-[0.76rem] text-muted-foreground max-[720px]:hidden">
          <Kbd>↑</Kbd> <Kbd>↓</Kbd> move <Kbd className="ml-2">Enter</Kbd> runs <Kbd className="ml-2">Esc</Kbd> closes
        </p>
      </DialogContent>
    </Dialog>
  )
}
