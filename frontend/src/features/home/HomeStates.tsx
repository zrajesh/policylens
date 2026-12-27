import { Link } from '@tanstack/react-router'

export function PoliciesSkeleton() {
  return (
    <div>
      <p className="text-small text-muted">Loading your policies…</p>
      <ul aria-hidden="true" className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
        {[0, 1].map((key) => (
          <li key={key} className="flex gap-4 rounded-lg border border-border bg-surface p-4">
            <span className="skeleton size-11 shrink-0 rounded-md" />
            <span className="flex flex-1 flex-col gap-2">
              <span className="skeleton h-5 w-2/3 rounded-sm" />
              <span className="skeleton h-4 w-1/2 rounded-sm" />
              <span className="skeleton h-4 w-3/4 rounded-sm" />
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** No policies yet: a document with a lens, and the way to add the first one. */
export function HomeEmpty() {
  return (
    <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed border-border bg-surface px-4 py-10 text-center">
      <svg aria-hidden="true" width="72" height="72" viewBox="0 0 64 64" fill="none" className="text-primary">
        <rect x="12" y="6" width="32" height="42" rx="4" stroke="currentColor" strokeWidth="2.5" />
        <path d="M19 17h18M19 24h18M19 31h10" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" />
        <circle cx="42" cy="42" r="10" fill="var(--surface)" stroke="currentColor" strokeWidth="2.5" />
        <path d="M49 49l7 7" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
      </svg>
      <p className="max-w-sm">No policies yet. Add your policy PDF and ask anything about it.</p>
      <Link to="/policies" className="inline-flex min-h-11 items-center rounded-md bg-primary px-4 font-medium text-on-primary transition-transform duration-(--motion-instant) active:scale-[0.98]">
        Add your first policy
      </Link>
    </div>
  )
}
