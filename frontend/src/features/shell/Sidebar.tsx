import { Link } from '@tanstack/react-router'
import { PanelLeftClose, PanelLeftOpen, Plus } from 'lucide-react'
import Logo from './Logo'
import { ASK, CLAIM_TOOLS, MAIN_NAV, PRIVACY } from './navigation'
import SidebarLink from './SidebarLink'
import UserMenu from './UserMenu'

type SidebarProps = { expanded: boolean; onToggle: () => void }

/** Desktop and tablet navigation (UI_DESIGN.md 4.2). Hidden below 640 px, where the tab bar takes over. */
export default function Sidebar({ expanded, onToggle }: SidebarProps) {
  const { label: askLabel, to: askTo } = ASK
  return (
    <aside
      aria-label="Sidebar"
      className={`sticky top-0 hidden h-dvh shrink-0 flex-col border-r border-border bg-surface sm:flex ${expanded ? 'w-64' : 'w-16'}`}
    >
      <div className={`flex items-center gap-2 py-3 ${expanded ? 'justify-between px-3' : 'flex-col px-2'}`}>
        <Link to="/home" aria-label="PolicyLens home" className="flex min-h-11 min-w-11 items-center justify-center gap-2 rounded-md">
          <Logo />
          {expanded ? <span className="text-h3 font-semibold text-text">PolicyLens</span> : null}
        </Link>
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={expanded}
          aria-controls="sidebar-nav"
          aria-label={expanded ? 'Collapse sidebar' : 'Expand sidebar'}
          className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-md text-muted hover:bg-primary-soft hover:text-text"
        >
          {expanded ? <PanelLeftClose size={20} aria-hidden="true" /> : <PanelLeftOpen size={20} aria-hidden="true" />}
        </button>
      </div>

      <div className={expanded ? 'px-3' : 'px-2'}>
        <Link
          to={askTo}
          className="group relative flex min-h-11 items-center justify-center gap-2 rounded-md bg-primary px-3 text-small font-semibold text-on-primary transition-transform duration-(--motion-instant) ease-standard active:scale-[0.98]"
        >
          <Plus size={20} aria-hidden="true" className="shrink-0" />
          <span className={expanded ? '' : 'sr-only'}>{askLabel}</span>
        </Link>
      </div>

      <div id="sidebar-nav" className={`mt-4 flex min-h-0 flex-1 flex-col gap-5 ${expanded ? 'overflow-y-auto px-3' : 'px-2'}`}>
        <nav aria-label="Main" className="flex flex-col gap-5">
          <ul className="flex flex-col gap-1">
            {MAIN_NAV.map((item) => (
              <li key={item.to}>
                <SidebarLink item={item} expanded={expanded} />
              </li>
            ))}
          </ul>
          <div>
            {expanded ? <p className="px-3 pb-1 text-caption text-muted">Claim tools</p> : null}
            <ul className="flex flex-col gap-1" aria-label={expanded ? undefined : 'Claim tools'}>
              {CLAIM_TOOLS.map((item) => (
                <li key={item.to}>
                  <SidebarLink item={item} expanded={expanded} />
                </li>
              ))}
            </ul>
          </div>
          <ul className="flex flex-col gap-1">
            <li>
              <SidebarLink item={PRIVACY} expanded={expanded} />
            </li>
          </ul>
        </nav>

        {expanded ? (
          <section aria-labelledby="recent-conversations">
            <h2 id="recent-conversations" className="px-3 pb-1 text-caption text-muted">
              Recent conversations
            </h2>
            {/* Filled from the conversations API (1.16). */}
            <p className="px-3 text-small text-muted">No conversations yet.</p>
          </section>
        ) : null}
      </div>

      <div className={`border-t border-border py-3 ${expanded ? 'px-3' : 'px-2'}`}>
        <UserMenu expanded={expanded} />
      </div>
    </aside>
  )
}
