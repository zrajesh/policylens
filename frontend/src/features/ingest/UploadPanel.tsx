import { useState, type FormEvent } from 'react'
import { ApiError, errorMessage } from '@/lib/api'
import useIngest from './useIngest'

// Refusals a retry can't fix: the server's message says what to do instead.
const FINAL_CODES = new Set(['policy_limit_reached', 'duplicate_document', 'not_a_pdf', 'file_too_large', 'not_retryable'])

function canRetry(error: unknown): boolean {
  return !(error instanceof ApiError && FINAL_CODES.has(error.code))
}

export default function UploadPanel() {
  const [file, setFile] = useState<File | null>(null)
  const { state, start, retry, cancel, cancellable } = useIngest()
  const busy = state.kind === 'working'

  function handleSubmit(event?: FormEvent) {
    event?.preventDefault()
    if (file) start(file)
  }

  function handleFile(event: React.ChangeEvent<HTMLInputElement>) {
    const { files } = event.currentTarget
    setFile(files?.[0] ?? null)
  }

  return (
    <section aria-labelledby="upload-heading" className="rounded-lg border border-border bg-surface p-5 shadow-elev-1">
      <h2 id="upload-heading" className="text-h3 font-semibold">
        1. Add your policy PDF
      </h2>
      <form onSubmit={handleSubmit} className="mt-3 flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1 text-small text-muted">
          Policy PDF
          <input
            type="file"
            accept="application/pdf"
            onChange={handleFile}
            disabled={busy}
            className="text-small text-text file:mr-3 file:min-h-11 file:rounded-sm file:border file:border-border file:bg-surface-raised file:px-3 file:text-text"
          />
        </label>
        <button
          type="submit"
          disabled={!file || busy}
          className="min-h-11 rounded-md bg-primary px-4 font-medium text-on-primary transition-transform duration-(--motion-instant) active:scale-[0.98] disabled:opacity-60"
        >
          {busy ? 'Reading…' : 'Read policy'}
        </button>
        {cancellable ? (
          <button type="button" onClick={cancel} className="min-h-11 rounded-md border border-border px-4 font-medium text-text">
            Cancel
          </button>
        ) : null}
      </form>
      <output aria-live="polite" className="mt-3 block text-small">
        {busy && <p className="text-muted">Uploading and reading your policy…</p>}
        {state.kind === 'added' && <p>Added {file?.name ?? 'your file'}. We're reading it now.</p>}
        {state.kind === 'done' && (
          <p>
            Read <span className="tabular">{state.ingested}</span> {state.ingested === 1 ? 'section' : 'sections'} from {file?.name ?? 'your file'}.
          </p>
        )}
      </output>
      {state.kind === 'error' && (
        <div role="alert" className="mt-3 flex flex-wrap items-center gap-2 text-small text-not-covered">
          <span aria-hidden="true">⚠</span>
          <span>{errorMessage(state.error)}</span>
          {canRetry(state.error) ? (
            <button type="button" onClick={() => retry(file)} className="min-h-11 px-2 font-medium text-primary underline">
              Retry
            </button>
          ) : null}
        </div>
      )}
    </section>
  )
}
