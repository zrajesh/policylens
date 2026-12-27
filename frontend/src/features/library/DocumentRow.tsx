import { errorMessage } from '@/lib/api'
import type { LibraryDocument } from './api'
import { STAGES, statusLabel, step, tone } from './status'
import useRetryDocument from './useRetryDocument'

const TONE_CLASS = {
  ready: 'border-covered text-covered',
  failed: 'border-not-covered text-not-covered',
  working: 'border-primary text-primary',
} as const

function StageMeter({ current }: { current: number }) {
  return (
    <span aria-hidden="true" className="flex gap-1">
      {STAGES.map((stage, index) => (
        <span
          key={stage}
          className={`h-1.5 w-6 rounded-full transition-colors duration-(--motion-standard) ${index < current ? 'bg-primary' : 'bg-border'}`}
        />
      ))}
    </span>
  )
}

export default function DocumentRow({ document }: { document: LibraryDocument }) {
  const { id, filename, status, error, retryable, pages } = document
  const name = filename ?? 'Policy document'
  const { retry, isPending, error: retryError } = useRetryDocument(id)
  const current = step(status)
  const label = statusLabel(status)

  return (
    <div className="flex flex-col gap-2 border-t border-border pt-3 first:border-t-0 first:pt-0">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="min-w-0 break-all text-small">{name}</span>
        <span className={`inline-flex items-center gap-1 rounded-full border bg-surface px-2 text-caption font-medium ${TONE_CLASS[tone(status)]}`}>
          {status === 'failed' ? <span aria-hidden="true">⚠</span> : null}
          {label}
        </span>
        {current !== null ? (
          <span className="flex items-center gap-2 text-caption text-muted">
            <StageMeter current={current} />
            <span className="tabular">
              Step {current} of {STAGES.length}
            </span>
          </span>
        ) : null}
        {status === 'ready' && pages ? (
          <span className="text-caption text-muted tabular">
            {pages} {pages === 1 ? 'page' : 'pages'}
          </span>
        ) : null}
      </div>
      {status === 'failed' && error ? <p className="text-small text-muted">{error}</p> : null}
      {status === 'failed' && retryable ? (
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={retry}
            disabled={isPending}
            aria-label={`Retry reading ${name}`}
            className="min-h-11 rounded-md border border-border px-4 font-medium text-text transition-transform duration-(--motion-instant) active:scale-[0.98] disabled:opacity-60"
          >
            {isPending ? 'Retrying…' : 'Retry'}
          </button>
          {retryError ? (
            <p role="alert" className="text-small text-not-covered">
              {errorMessage(retryError)}
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}
