import { Outlet } from '@tanstack/react-router'
import SessionGate from '@/features/session/SessionGate'
import useRouteFocus from '@/features/shell/useRouteFocus'

/** Wraps every page: the skip link, focus moving to the new page's heading after navigation, and the
 * anonymous session every page needs (no sign-in). */
export default function RootLayout() {
  useRouteFocus()
  return (
    <div className="min-h-dvh bg-bg text-text">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:inline-flex focus:min-h-11 focus:items-center focus:top-2 focus:left-2 focus:z-50 focus:rounded-sm focus:bg-surface-raised focus:px-3 focus:py-2"
      >
        Skip to content
      </a>
      <SessionGate>
        <Outlet />
      </SessionGate>
    </div>
  )
}
