/* The offline badge (bottom of the screen while the app has no connection, or while the Open pages are being saved),
   the mark on a list row whose page this device can show offline, and the offline settings: the switch for saving
   every Open page, only in the installed app, and Reset offline data (src/lib/offline.ts). */
import { CloudCheckIcon, CloudDownloadIcon, Trash2Icon, WifiOffIcon } from 'lucide-react'
import { toast } from 'sonner'
import { rootUrl } from '@/lib/api'
import { useCommands } from '@/lib/commands'
import { canReset, installed, isOffline, resetOffline, setAutoSave, useAutoSave, useOffline, useSavedPages, useSaving } from '@/lib/offline'
import { savable, useStore } from '@/lib/store'
import { cn } from '@/lib/utils'
import { DropdownMenuItem } from '@/components/ui/dropdown-menu'
import { Switch } from '@/components/ui/switch'

export function OfflineBadge() {
  const offline = useOffline()
  const saving = useSaving()
  if (!offline && !saving) return null
  return (
    <div
      role="status"
      className="pointer-events-none fixed bottom-[calc(var(--safe-bottom)+4.25rem)] left-1/2 z-50 flex -translate-x-1/2 items-center gap-1.5 rounded-full border bg-card/95 px-3 py-1 text-xs text-muted-foreground shadow-sm backdrop-blur desk:bottom-4"
    >
      {offline ? (
        <>
          <WifiOffIcon className="size-3.5" />
          Offline: saved copies
        </>
      ) : (
        <>
          <CloudDownloadIcon className="size-3.5" />
          <span className="tabular-nums">
            Saving {Math.min(saving!.done + 1, saving!.total)} of {saving!.total}
          </span>
        </>
      )}
    </div>
  )
}

const AUTO_LABEL = 'Save Open pages offline'
const AUTO_HINT = 'Downloads every Open page (up to 150 MB) when the list loads; turn off on a cellular-heavy day'

function toggleAuto(on: boolean) {
  const s = useStore.getState()
  setAutoSave(on, s.pagesLoaded && !s.loadError ? savable(s) : null)
}

/** Desktop sidebar: the switch as a row. */
export function AutoSaveRow({ className }: { className?: string }) {
  const on = useAutoSave()
  useCommands(() => (installed ? [{ id: 'app.autosave', name: on ? 'Stop saving Open pages offline' : AUTO_LABEL, run: () => toggleAuto(!on) }] : []), 2)
  if (!installed) return null
  return (
    <label title={AUTO_HINT} className={cn('flex h-7 cursor-pointer items-center gap-2 rounded-md px-2 text-[12.5px] text-muted-foreground hover:text-foreground', className)}>
      <span className="flex-1">{AUTO_LABEL}</span>
      <Switch size="sm" checked={on} onCheckedChange={toggleAuto} aria-label={AUTO_LABEL} />
    </label>
  )
}

/** Phone header menu: the switch as a menu row. */
export function AutoSaveMenuItem() {
  const on = useAutoSave()
  if (!installed) return null
  return (
    <DropdownMenuItem
      onSelect={(e) => {
        e.preventDefault()
        toggleAuto(!on)
      }}
      role="menuitemcheckbox"
      aria-checked={on}
      className="gap-2.5"
    >
      <CloudDownloadIcon className="text-muted-foreground" />
      <span className="flex-1">{AUTO_LABEL}</span>
      <Switch size="sm" checked={on} tabIndex={-1} aria-hidden className="pointer-events-none" />
    </DropdownMenuItem>
  )
}

const RESET_LABEL = 'Reset offline data'
const RESET_HINT = 'Deletes every page saved on this device and loads the app again from the server'

/* Never disabled: the worker counts one request with no answer in time as offline, and a stalled server is a reason to
   reset. Offline, the question says what it costs. */
function reset() {
  const cost = isOffline() ? 'The server does not answer now: until it does, neither the app nor any page opens on this device. ' : ''
  if (!window.confirm(`Delete every page saved on this device and load the app again? ${cost}Your comments and pages on the server stay.`)) return
  resetOffline().then((done) => {
    if (done) return
    toast.warning('The reset is not finished', {
      id: 'reset-offline',
      duration: Infinity,
      description: 'An older or broken offline worker still runs in this browser. Close every other Tidemark tab and the app, then open it again.',
    })
  }).catch((e) => toast.error(`Could not reset the offline data: ${(e as Error).message}`))
}

/** Desktop sidebar: the reset as a row. */
export function ResetOfflineRow() {
  const can = canReset()
  useCommands(() => (can ? [{ id: 'app.reset-offline', name: RESET_LABEL, run: reset }] : []), 2)
  if (!can) return null
  return (
    <button
      type="button"
      title={RESET_HINT}
      onClick={reset}
      className="flex h-7 items-center rounded-md px-2 text-left text-[12.5px] text-muted-foreground transition-colors duration-150 hover:bg-foreground/[0.04] hover:text-foreground"
    >
      {RESET_LABEL}
    </button>
  )
}

/** Phone header menu: the reset as a menu row. */
export function ResetOfflineMenuItem() {
  if (!canReset()) return null
  return (
    <DropdownMenuItem onSelect={reset} className="gap-2.5">
      <Trash2Icon className="text-muted-foreground" />
      <span className="flex-1">{RESET_LABEL}</span>
    </DropdownMenuItem>
  )
}

/** A small cloud with a tick when the page at `url` (a server path) is saved on this device, shown only while the
    device is offline: online, with Open pages saved automatically, it would sit on almost every row. */
export function SavedMark({ url, className }: { url: string; className?: string }) {
  const saved = useSavedPages()
  const offline = useOffline()
  if (!offline || !saved.has(new URL(rootUrl(url.replace(/^\//, ''))).pathname)) return null
  return (
    <span title="Saved for offline reading" aria-label="Saved for offline reading" className={cn('inline-flex shrink-0 self-center text-faint', className)}>
      <CloudCheckIcon className="size-3.5" />
    </span>
  )
}
