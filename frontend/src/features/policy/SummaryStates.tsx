import type { PolicyStatus } from './api'

export function TilesSkeleton({ count = 6 }: { count?: number }) {
  return (
    <div>
      <p className="text-small text-muted">Loading the summary…</p>
      <div aria-hidden="true" className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {Array.from({ length: count }, (_, key) => (
          <span key={key} className="flex h-30 flex-col gap-2 rounded-md border border-border bg-surface p-4">
            <span className="skeleton h-4 w-1/2 rounded-sm" />
            <span className="skeleton h-6 w-2/3 rounded-sm" />
          </span>
        ))}
      </div>
    </div>
  )
}

/** No key numbers yet: the policy is still being read, or its reading failed. */
export function SummaryEmpty({ status }: { status: PolicyStatus }) {
  const failed = status === 'failed'
  return (
    <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-border bg-surface px-4 py-8 text-center">
      <svg aria-hidden="true" width="56" height="56" viewBox="0 0 64 64" fill="none" className="text-primary">
        <rect x="12" y="6" width="32" height="42" rx="4" stroke="currentColor" strokeWidth="2.5" />
        <path d="M19 17h18M19 24h18M19 31h10" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" />
        <circle cx="42" cy="42" r="10" fill="var(--surface)" stroke="currentColor" strokeWidth="2.5" />
        <path d="M49 49l7 7" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
      </svg>
      {failed ? (
        <p>We couldn't read this policy, so it has no summary yet. The Documents tab says why and lets you try again.</p>
      ) : status === 'ready' ? (
        <p>We read this policy but couldn't find its key numbers. Ask a question to see what it says.</p>
      ) : (
        <p>We're still reading this policy. Its key numbers will appear here when it's ready.</p>
      )}
    </div>
  )
}
