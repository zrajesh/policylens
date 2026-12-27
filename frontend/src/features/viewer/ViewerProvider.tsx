import * as Dialog from '@radix-ui/react-dialog'
import { useRouterState } from '@tanstack/react-router'
import { Component, createContext, lazy, Suspense, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import useMediaQuery from '@/features/shell/useMediaQuery'
import type { ViewerCitation } from './api'
import ViewerSkeleton from './ViewerSkeleton'

// The viewer and pdf.js are their own chunk, fetched the first time a citation is opened (1.18).
const DocumentViewer = lazy(() => import('./DocumentViewer'))

/** If the viewer's code can't be fetched (offline, or a new deploy), say so in the viewer, with Retry. */
// lazy() remembers a failed import, so Retry loads the app again (which also picks up a new deploy).
class ChunkBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  override state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  override render() {
    if (!this.state.failed) return this.props.children
    return (
      <div className="flex flex-1 flex-col items-center justify-center gap-4 p-6 text-center">
        <p role="alert" className="max-w-sm text-body">
          We couldn't load the document viewer. Check your connection and try again.
        </p>
        <button type="button" onClick={() => window.location.reload()} className="min-h-11 rounded-md bg-primary px-4 font-medium text-on-primary">
          Retry
        </button>
      </div>
    )
  }
}

export type ViewerRequest = { citations: ViewerCitation[]; index: number }
type Layout = 'docked' | 'slide-over' | 'sheet'

type ViewerState = {
  open: (request: ViewerRequest, opener?: HTMLElement | null) => void
  close: () => void
  setIndex: (index: number) => void
  current: ViewerRequest | null
  docked: boolean
}

const ViewerContext = createContext<ViewerState | null>(null)

export function useDocumentViewer(): ViewerState {
  const found = useContext(ViewerContext)
  if (!found) throw new Error('useDocumentViewer needs a ViewerProvider')
  return found
}

/** Optional form for screens that may render outside the app shell (tests, public pages). */
export function useOptionalDocumentViewer(): ViewerState | null {
  return useContext(ViewerContext)
}

const CONVERSATION = /^\/ask\/[^/]+$/

/**
 * Holds which citation the viewer shows, and places it by width (UI_DESIGN.md 4.1 and 5.6): docked
 * beside a conversation from 1440 px, a slide-over from the right from 640 px, a bottom sheet below.
 * Closing gives focus back to what opened it. A new page closes the viewer.
 */
export default function ViewerProvider({ children }: { children: ReactNode }) {
  const wide = useMediaQuery('(min-width: 1440px)')
  const small = !useMediaQuery('(min-width: 640px)')
  const pathname = useRouterState({ select: (state) => state.location.pathname })
  const docked = wide && CONVERSATION.test(pathname)
  const layout: Layout = docked ? 'docked' : small ? 'sheet' : 'slide-over'

  const [current, setCurrent] = useState<ViewerRequest | null>(null)
  const opener = useRef<HTMLElement | null>(null)

  const open = useCallback((request: ViewerRequest, from?: HTMLElement | null) => {
    opener.current = from ?? (document.activeElement instanceof HTMLElement ? document.activeElement : null)
    setCurrent(request)
  }, [])
  const close = useCallback(() => {
    setCurrent(null)
    const back = opener.current
    // After the viewer has gone, so the dialog's own focus handling doesn't win.
    if (back) requestAnimationFrame(() => back.isConnected && back.focus())
  }, [])
  const setIndex = useCallback((index: number) => setCurrent((was) => (was ? { ...was, index } : was)), [])

  // Moving to another screen closes the viewer.
  const [shownAt, setShownAt] = useState(pathname)
  if (shownAt !== pathname) {
    setShownAt(pathname)
    if (current) setCurrent(null)
  }

  const value = useMemo(() => ({ open, close, setIndex, current, docked }), [open, close, setIndex, current, docked])

  return (
    <ViewerContext.Provider value={value}>
      {children}
      {current && layout !== 'docked' ? <ViewerDialog layout={layout} request={current} onIndexChange={setIndex} onClose={close} /> : null}
    </ViewerContext.Provider>
  )
}

type ViewerProps = { request: ViewerRequest; onIndexChange: (index: number) => void; onClose: () => void }

function Viewer({ request, onIndexChange, onClose, layout }: ViewerProps & { layout: Layout }) {
  return (
    <ChunkBoundary>
      <Suspense fallback={<ViewerSkeleton />}>
        <DocumentViewer request={request} onIndexChange={onIndexChange} onClose={onClose} layout={layout} />
      </Suspense>
    </ChunkBoundary>
  )
}

const SHEET_HEIGHT = { half: 'h-[50dvh]', full: 'h-[95dvh]' } as const

function ViewerDialog({ layout, ...props }: ViewerProps & { layout: Exclude<Layout, 'docked'> }) {
  const [snap, setSnap] = useState<'half' | 'full'>('half')
  const drag = useRef<number | null>(null)
  const sheet = layout === 'sheet'
  const place = sheet
    ? `inset-x-0 bottom-0 ${SHEET_HEIGHT[snap]} rounded-t-xl border-t transition-[height] duration-(--motion-standard) ease-(--ease-standard)`
    : 'inset-y-0 right-0 w-[min(44rem,calc(100vw-4rem))] border-l'
  return (
    <Dialog.Root open onOpenChange={(next) => !next && props.onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/40 data-[state=open]:animate-[fade-in_var(--motion-quick)_var(--ease-standard)]" />
        <Dialog.Content
          aria-label="Document viewer"
          // Named "Document viewer"; the file name is its visible heading.
          aria-labelledby={undefined}
          aria-describedby={undefined}
          onCloseAutoFocus={(event) => event.preventDefault()}
          className={`viewer-${layout} fixed z-50 flex flex-col border-border bg-surface shadow-elev-3 focus:outline-none ${place}`}
        >
          {sheet ? (
            <button
              type="button"
              aria-label={snap === 'half' ? 'Expand document' : 'Shrink document'}
              onClick={() => setSnap(snap === 'half' ? 'full' : 'half')}
              onPointerDown={(event) => {
                drag.current = event.clientY
              }}
              onPointerUp={(event) => {
                const start = drag.current
                drag.current = null
                if (start === null) return
                const moved = event.clientY - start
                if (moved < -40) setSnap('full')
                else if (moved > 120 && snap === 'half') props.onClose()
                else if (moved > 40) setSnap('half')
              }}
              className="flex min-h-11 w-full shrink-0 touch-none items-center justify-center"
            >
              <span aria-hidden="true" className="h-1.5 w-10 rounded-full bg-border" />
            </button>
          ) : null}
          <Viewer {...props} layout={layout} />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

/** The docked viewer's body, inside the shell's panel at 1440 px and wider. */
export function DockedViewer() {
  const { current, close, setIndex, docked } = useDocumentViewer()
  const panel = useRef<HTMLDivElement>(null)
  const shown = Boolean(current && docked)
  useEffect(() => {
    const element = panel.current
    if (!shown || !element) return undefined
    element.focus()
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') close()
    }
    element.addEventListener('keydown', onKey)
    return () => element.removeEventListener('keydown', onKey)
  }, [shown, close])
  if (!current || !docked) return null
  return (
    <div
      ref={panel}
      tabIndex={-1}
      className="flex h-full flex-col focus:outline-none"
    >
      <Viewer request={current} onIndexChange={setIndex} onClose={close} layout="docked" />
    </div>
  )
}
