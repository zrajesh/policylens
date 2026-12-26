import { Link, useRouterState } from '@tanstack/react-router'
import { TABS, isTabCurrent } from './navigation'
import useHideOnScroll from './useHideOnScroll'

/** Mobile navigation below 640 px (UI_DESIGN.md 4.2). Slides away on scroll down and back on scroll
 * up; with reduced motion it fades instead. Never hidden while it holds focus. */
export default function TabBar() {
  const hidden = useHideOnScroll()
  const pathname = useRouterState({ select: (state) => state.location.pathname })

  return (
    <nav
      aria-label="Tabs"
      data-hidden={hidden ? 'true' : 'false'}
      className="fixed inset-x-0 bottom-0 z-30 border-t border-border bg-surface pb-[env(safe-area-inset-bottom)] transition-[transform,opacity] duration-(--motion-standard) ease-standard data-[hidden=true]:pointer-events-none data-[hidden=true]:translate-y-full data-[hidden=true]:opacity-0 focus-within:pointer-events-auto focus-within:translate-y-0 focus-within:opacity-100 motion-reduce:data-[hidden=true]:translate-y-0 sm:hidden"
    >
      <ul className="grid grid-cols-5">
        {TABS.map((tab) => {
          const { label, to, icon: Icon } = tab
          const current = isTabCurrent(pathname, tab)
          return (
            <li key={label}>
              <Link
                to={to}
                aria-current={current ? 'page' : undefined}
                className={`flex min-h-14 flex-col items-center justify-center gap-0.5 text-caption font-medium ${current ? 'text-primary' : 'text-muted'}`}
              >
                <Icon size={22} aria-hidden="true" />
                {label}
              </Link>
            </li>
          )
        })}
      </ul>
    </nav>
  )
}
