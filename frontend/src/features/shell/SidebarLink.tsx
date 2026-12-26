import { Link } from '@tanstack/react-router'
import type { NavItem } from './navigation'

type SidebarLinkProps = { item: NavItem; expanded: boolean; exact?: boolean }

const BASE =
  'group relative flex min-h-11 items-center gap-3 rounded-md px-3 text-small font-medium text-muted transition-colors duration-(--motion-instant) ease-standard hover:bg-primary-soft hover:text-text'

/** A sidebar destination. Collapsed to the rail it shows only its icon; the label stays in the
 * accessible name and appears as a tooltip on hover and focus. */
export default function SidebarLink({ item, expanded, exact = false }: SidebarLinkProps) {
  const { label, to, icon: Icon } = item
  return (
    <Link
      to={to}
      activeOptions={{ exact }}
      className={BASE}
      activeProps={{ className: 'bg-primary-soft text-text', 'aria-current': 'page' }}
    >
      <Icon size={20} aria-hidden="true" className="shrink-0" />
      {expanded ? (
        <span className="truncate">{label}</span>
      ) : (
        <>
          <span className="sr-only">{label}</span>
          <span
            aria-hidden="true"
            className="pointer-events-none absolute top-1/2 left-full z-40 ml-2 -translate-y-1/2 rounded-sm bg-text px-2 py-1 text-caption whitespace-nowrap text-bg opacity-0 shadow-elev-2 transition-opacity duration-(--motion-quick) group-hover:opacity-100 group-focus-visible:opacity-100"
          >
            {label}
          </span>
        </>
      )}
    </Link>
  )
}
