import { Link } from '@tanstack/react-router'
import { MessageSquare } from 'lucide-react'
import { errorMessage } from '@/lib/api'

export const SUGGESTED = ['Is cataract surgery covered?', "What's my room-rent limit?", 'When does my pre-existing disease waiting period end?']

export function ConversationSkeleton() {
  return (
    <output aria-label="Loading conversation" className="flex flex-col gap-4">
      <span className="sr-only">Loading conversation…</span>
      <span aria-hidden="true" className="skeleton ml-auto h-10 w-2/3 rounded-lg" />
      <span aria-hidden="true" className="skeleton h-40 w-full rounded-lg" />
    </output>
  )
}

export function ConversationEmpty({ onAsk, busy }: { onAsk: (question: string) => void; busy: boolean }) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed border-border bg-surface px-4 py-8 text-center">
      <MessageSquare size={40} aria-hidden="true" className="text-primary" />
      <h2 className="text-h3 font-semibold">Ask anything about your policy</h2>
      <p className="text-small text-muted">Every answer shows the clause it comes from.</p>
      <fieldset aria-label="Suggested questions" className="m-0 mt-2 flex min-w-0 flex-wrap justify-center gap-2 border-0 p-0">
        {SUGGESTED.map((question) => (
          <button
            key={question}
            type="button"
            disabled={busy}
            onClick={() => onAsk(question)}
            className="min-h-11 rounded-full border border-border bg-surface px-4 text-small font-medium text-primary hover:bg-primary-soft disabled:opacity-60"
          >
            {question}
          </button>
        ))}
      </fieldset>
    </div>
  )
}

export function ConversationError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-surface p-4 text-small">
      <span className="text-not-covered">
        <span aria-hidden="true">⚠ </span>
        {errorMessage(error)}
      </span>
      <button type="button" onClick={onRetry} className="min-h-11 px-2 font-medium text-primary underline underline-offset-4">
        Retry
      </button>
    </div>
  )
}

export function ConversationMissing() {
  return (
    <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed border-border bg-surface px-4 py-8 text-center">
      <h2 className="text-h3 font-semibold">This conversation isn&apos;t here</h2>
      <p className="text-small text-muted">It may have been deleted, or it belongs to another session.</p>
      <Link to="/ask" className="min-h-11 content-center font-medium text-primary underline underline-offset-4">
        Start a new conversation
      </Link>
    </div>
  )
}
