import { Link } from '@tanstack/react-router'
import { CLAIM_TOOLS } from './navigation'

/** Switches between the claim tools; on mobile this is how the Tools tab reaches all three. */
export default function ToolsNav() {
  return (
    <nav aria-label="Claim tools">
      <ul className="flex flex-wrap gap-2">
        {CLAIM_TOOLS.map(({ label, to }) => (
          <li key={to}>
            <Link
              to={to}
              className="inline-flex min-h-11 items-center rounded-full border border-border px-4 text-small font-medium text-muted hover:text-text"
              activeProps={{ className: 'border-primary bg-primary-soft text-text', 'aria-current': 'page' }}
            >
              {label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  )
}
