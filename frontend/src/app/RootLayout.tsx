import { Outlet } from '@tanstack/react-router'
import ThemeSwitch from '@/features/theme/ThemeSwitch'

// Minimal shell for the foundation. The full shell (sidebar, tab bar, routes) is feature 0.5.
export default function RootLayout() {
  return (
    <div className="min-h-dvh bg-bg text-text">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:inline-flex focus:min-h-11 focus:items-center focus:top-2 focus:left-2 focus:z-50 focus:rounded-sm focus:bg-surface-raised focus:px-3 focus:py-2"
      >
        Skip to content
      </a>
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex max-w-3xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <span className="text-h3 font-semibold text-primary">PolicyLens</span>
          <ThemeSwitch />
        </div>
      </header>
      <main id="main" tabIndex={-1} className="mx-auto max-w-3xl px-4 pt-8 pb-16 focus:outline-none">
        <Outlet />
      </main>
    </div>
  )
}
