/* The commands of the app's palette (components/palette.tsx). A view lists, with useCommands, the commands of the
   buttons it shows now, under the same conditions and running the same handlers, so a command is offered exactly when
   its button is; the palette asks every mounted view for its list as it opens, and again for the command it runs. */
import { useEffect, useRef } from 'react'

export interface Cmd {
  id: string
  name: string
  /** the key that does the same outside the palette, shown at the right */
  keys?: string
  /** other words the palette finds it by ("home" for All pages) */
  keywords?: string[]
  run: () => void
}

type Source = { get: { current: () => Cmd[] }; rank: number }
const sources = new Set<Source>()

/** Offer `get()`'s commands while the calling component is mounted; get runs as the palette opens and again as it runs
    a command. The palette lists them by rank (0 a view's own controls, 1 the parts inside it, 2 the app frame), then in mount order. */
export function useCommands(get: () => Cmd[], rank = 1) {
  const ref = useRef(get)
  useEffect(() => {
    ref.current = get
  })
  useEffect(() => {
    const s = { get: ref, rank }
    sources.add(s)
    return () => {
      sources.delete(s)
    }
  }, [rank])
}

/** The commands the mounted views offer now. */
export const viewCommands = (): Cmd[] => [...sources].sort((a, b) => a.rank - b.rank).flatMap((s) => s.get.current())
