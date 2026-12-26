import { Link } from '@tanstack/react-router'
import { Search } from 'lucide-react'
import ThemeSwitch from '@/features/theme/ThemeSwitch'
import Logo from './Logo'
import PolicySwitcher from './PolicySwitcher'

const IS_MAC = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)

/** Policy switcher, search (opens the command palette) and theme toggle (UI_DESIGN.md 4.2). */
export default function TopBar({ onSearch }: { onSearch: () => void }) {
  return (
    <header className="sticky top-0 z-30 border-b border-border bg-surface">
      <div className="flex min-h-16 items-center gap-2 px-4 py-2 sm:px-6 lg:px-8">
        <Link to="/home" aria-label="PolicyLens home" className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-md sm:hidden">
          <Logo />
        </Link>
        <div className="flex min-w-0 flex-1">
          <PolicySwitcher />
        </div>
        <button
          type="button"
          onClick={onSearch}
          aria-keyshortcuts={IS_MAC ? 'Meta+K' : 'Control+K'}
          className="inline-flex min-h-11 min-w-11 items-center justify-center gap-2 rounded-md border border-border bg-surface px-3 text-small text-muted hover:bg-primary-soft hover:text-text"
        >
          <Search size={18} aria-hidden="true" />
          <span className="sr-only md:not-sr-only">Search</span>
          <kbd className="hidden rounded-sm border border-border px-1.5 text-caption font-sans md:inline">
            {IS_MAC ? '⌘K' : 'Ctrl K'}
          </kbd>
        </button>
        <ThemeSwitch />
      </div>
    </header>
  )
}
