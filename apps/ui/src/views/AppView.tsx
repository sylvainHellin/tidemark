/* #/app/<url>: a page that is an app of its own (tidemark-kind app, "apps" in GET api/items). It fills the screen under a
   slim bar with the way back and its title; status, tags, path and the reader's menu belong to pages in the lists.
   The bar's house asks the app first: it sends the app's window a `tidemark:home` event, and an app that has a view of
   its own to go back to calls preventDefault() and goes there. Only an app at its own start is left for the list.
   Cmd+P (Ctrl+P) prints the page itself. */
import { useEffect, useRef, useState, type MouseEvent } from 'react'
import { HouseIcon } from 'lucide-react'
import { pageUrl } from '@/lib/api'
import { onPrintKey, printFrame } from '@/lib/reader-page'
import { framePage, navigate, pageHash, samePage } from '@/lib/router'
import { useStore } from '@/lib/store'
import { IconTip } from '@/components/bits'
import { Button } from '@/components/ui/button'

export function AppView({ url, backHash }: { url: string; backHash: string }) {
  const listed = useStore((s) => s.apps.find((a) => samePage(a.url, url))?.title)
  const [own, setOwn] = useState('') // the page's own title, for an app the list does not have (yet)
  const title = listed || own
  useEffect(() => {
    document.title = title ? `${title} · Tidemark` : 'Tidemark'
  }, [title])
  const frame = useRef<HTMLIFrameElement>(null)
  const goHome = (e: MouseEvent) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return // the list in a tab of its own
    try {
      if (frame.current?.contentWindow?.dispatchEvent(new CustomEvent('tidemark:home', { cancelable: true })) === false) e.preventDefault()
    } catch {
      /* another origin */
    }
  }
  // Cmd+P (Ctrl+P) prints the page itself, with the focus in the app or (onLoad) in the page
  const print = () => printFrame(frame.current!.contentWindow!)
  useEffect(() => onPrintKey(window, print), [])
  return (
    <div className="fixed inset-0 flex flex-col bg-background pt-[var(--safe-top)]">
      <header className="flex h-11 shrink-0 items-center gap-1 border-b bg-card px-1.5 desk:h-10 desk:px-2">
        <IconTip label="Back to the list" side="bottom">
          <Button variant="ghost" size="icon" asChild className="shrink-0 desk:size-7">
            <a href={backHash} onClick={goHome} aria-label="Back to the list">
              <HouseIcon className="size-5 desk:size-4" />
            </a>
          </Button>
        </IconTip>
        <span className="min-w-0 truncate text-[14px] font-semibold tracking-[-0.01em] desk:text-[13.5px]">{title}</span>
      </header>
      <iframe
        ref={frame}
        data-tidemark-home="" /* tells the app that the bar's house asks it, so it can leave out a house of its own */
        src={pageUrl({ url })}
        title={title || 'App'}
        allow="clipboard-write"
        className="min-h-0 w-full flex-1 border-0"
        onLoad={(e) => {
          try {
            /* an ordinary link to a page of the lists: the page reader shows it, with its own bar; the app's own
               page, which a report.js in it would make look like one, stays here */
            const at = e.currentTarget.contentWindow && framePage(e.currentTarget.contentWindow, useStore.getState().pages)
            if (at && !samePage(at, url)) return navigate(pageHash(at), { replace: true })
            setOwn(e.currentTarget.contentDocument?.title || '')
            onPrintKey(e.currentTarget.contentWindow!, print)
          } catch {
            /* another origin */
          }
        }}
      />
    </div>
  )
}
