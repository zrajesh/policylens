import { Outlet, useRouterState } from '@tanstack/react-router'
import { useCallback, useState } from 'react'
import AnswerAnnouncer from '@/features/ask/announcer'
import ViewerProvider from '@/features/viewer/ViewerProvider'
import CommandPalette from './CommandPalette'
import DocumentViewerPanel from './DocumentViewerPanel'
import Sidebar from './Sidebar'
import TabBar from './TabBar'
import TopBar from './TopBar'
import useCommandShortcut from './useCommandShortcut'
import useMediaQuery from './useMediaQuery'

const CONVERSATION = /^\/ask\/[^/]+$/

/** Signed-in layout (UI_DESIGN.md 4.1 and 4.2): sidebar from 640 px (a 64 px rail until 1024 px),
 * bottom tab bar below 640 px, top bar, main, and the docked viewer on conversations from 1440 px. */
export default function AppShell() {
  const large = useMediaQuery('(min-width: 1024px)')
  // A choice made at one breakpoint does not carry over to the other.
  const [choice, setChoice] = useState<{ large: boolean; expanded: boolean } | null>(null)
  const { large: choiceLarge = !large, expanded: choiceExpanded = large } = choice ?? {}
  const expanded = choiceLarge === large ? choiceExpanded : large
  const toggle = () => setChoice({ large, expanded: !expanded })

  const [paletteOpen, setPaletteOpen] = useState(false)
  const openPalette = useCallback(() => setPaletteOpen(true), [])
  useCommandShortcut(openPalette)

  const pathname = useRouterState({ select: (state) => state.location.pathname })

  return (
    <ViewerProvider>
    <div className="flex min-h-dvh">
      <Sidebar expanded={expanded} onToggle={toggle} />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar onSearch={openPalette} />
        <div className="flex min-w-0 flex-1">
          <main id="main" tabIndex={-1} className="min-w-0 flex-1 px-4 pt-6 pb-24 focus:outline-none sm:px-6 sm:pt-8 sm:pb-16 lg:px-8">
            <div className="mx-auto max-w-3xl">
              <Outlet />
            </div>
          </main>
          {CONVERSATION.test(pathname) ? <DocumentViewerPanel /> : null}
        </div>
      </div>
      <TabBar />
      <AnswerAnnouncer />
      <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} />
    </div>
    </ViewerProvider>
  )
}
