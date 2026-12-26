import { Link, Outlet } from '@tanstack/react-router'
import type { ReactNode } from 'react'
import ThemeSwitch from '@/features/theme/ThemeSwitch'
import Logo from './Logo'

/** Landing, sign-in and onboarding pages: no app navigation, just the brand and the theme toggle. */
export default function PublicLayout({ children }: { children?: ReactNode }) {
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <Link to="/" className="inline-flex min-h-11 items-center gap-2 rounded-md">
            <Logo />
            <span className="text-h3 font-semibold text-text">PolicyLens</span>
          </Link>
          <div className="flex items-center gap-3">
            <ThemeSwitch />
            <Link to="/login" className="inline-flex min-h-11 items-center rounded-md px-2 font-medium text-primary underline-offset-4 hover:underline">
              Sign in
            </Link>
          </div>
        </div>
      </header>
      <main id="main" tabIndex={-1} className="mx-auto w-full max-w-3xl flex-1 px-4 pt-8 pb-16 focus:outline-none">
        {children ?? <Outlet />}
      </main>
    </div>
  )
}
