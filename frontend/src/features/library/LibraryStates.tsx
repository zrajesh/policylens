import { errorMessage } from '@/lib/api'

export function LibrarySkeleton() {
  return (
    <div>
      <p className="text-small text-muted">Loading your policies…</p>
      <ul aria-hidden="true" className="mt-3 flex flex-col gap-3">
        {[0, 1].map((key) => (
          <li key={key} className="flex gap-4 rounded-lg border border-border bg-surface p-4">
            <span className="skeleton size-10 shrink-0 rounded-md" />
            <span className="flex flex-1 flex-col gap-2">
              <span className="skeleton h-5 w-1/2 rounded-sm" />
              <span className="skeleton h-4 w-3/4 rounded-sm" />
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

export function LibraryEmpty() {
  return (
    <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed border-border bg-surface px-4 py-8 text-center">
      <svg aria-hidden="true" width="64" height="64" viewBox="0 0 64 64" fill="none" className="text-primary">
        <rect x="12" y="6" width="32" height="42" rx="4" stroke="currentColor" strokeWidth="2.5" />
        <path d="M19 17h18M19 24h18M19 31h10" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" />
        <circle cx="42" cy="42" r="10" fill="var(--surface)" stroke="currentColor" strokeWidth="2.5" />
        <path d="M49 49l7 7" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
      </svg>
      <p>No policies yet. Add your policy PDF and ask anything about it.</p>
      <a href="#upload-heading" className="min-h-11 content-center font-medium text-primary underline underline-offset-4">
        Add your first policy
      </a>
    </div>
  )
}

export function LibraryError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-2 text-small text-not-covered">
      <span aria-hidden="true">⚠</span>
      <span>{errorMessage(error)}</span>
      <button type="button" onClick={onRetry} className="min-h-11 px-2 font-medium text-primary underline">
        Retry
      </button>
    </div>
  )
}

// A div, not <progress>: an indeterminate native bar can't be given this slim sliding look in every browser.
export function Refreshing({ label = 'Updating your policies' }: { label?: string }) {
  return (
    // oxlint-disable-next-line jsx-a11y/prefer-tag-over-role
    <div role="progressbar" aria-label={label} className="refreshing h-0.5 w-full overflow-hidden rounded-full bg-primary-soft">
      <span className="block h-full w-1/3 rounded-full bg-primary" />
    </div>
  )
}
