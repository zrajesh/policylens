import { RotateCw, Square } from 'lucide-react'
import AnswerBlock from './AnswerBlock'
import HelpBanner from './HelpBanner'
import StatusLine from './StatusLine'
import type { Turn } from './turns'

type Props = {
  turn: Turn
  documentNames: Map<string, string>
  busy: boolean
  onFollowUp: (question: string) => void
  onRetry: (key: string) => void
  onStop: () => void
}

function RetryLine({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <output className="mt-2 flex flex-wrap items-center gap-2 text-small">
      <span className="text-not-covered">
        <span aria-hidden="true">⚠ </span>
        {message}
      </span>
      <button type="button" onClick={onRetry} className="inline-flex min-h-11 items-center gap-1 px-2 font-medium text-primary underline underline-offset-4">
        <RotateCw size={16} aria-hidden="true" />
        Retry
      </button>
    </output>
  )
}

function Partial({ text }: { text: string }) {
  if (!text) return null
  return <p className="whitespace-pre-line rounded-lg border border-border bg-surface p-4">{text}</p>
}

function Reply({ turn, documentNames, busy, onFollowUp, onRetry, onStop }: Props) {
  const { key, state, stage, sections, text, answer, error, help } = turn
  // Until an answer arrives (or when none does), the help banner stands on its own (1.19).
  const banner = help ? <HelpBanner /> : null
  switch (state) {
    case 'streaming':
      return (
        <div className="flex flex-col gap-2">
          {banner}
          <div aria-busy="true" className="flex flex-col gap-2">
            {text ? <Partial text={text} /> : <StatusLine stage={stage} sections={sections} />}
          </div>
          <div>
            <button
              type="button"
              onClick={onStop}
              className="inline-flex min-h-11 items-center gap-2 rounded-md border border-border bg-surface px-3 text-small font-medium hover:bg-primary-soft"
            >
              <Square size={14} aria-hidden="true" />
              Stop generating
            </button>
          </div>
        </div>
      )
    case 'done':
      if (answer) return <AnswerBlock answer={answer} documentNames={documentNames} onFollowUp={onFollowUp} busy={busy} />
      return (
        <div>
          {banner}
          <Partial text={text} />
        </div>
      )
    case 'lost':
      return (
        <div>
          {banner}
          <Partial text={text} />
          <RetryLine message="Connection lost." onRetry={() => onRetry(key)} />
        </div>
      )
    case 'failed':
      return (
        <div>
          {banner}
          <Partial text={text} />
          <RetryLine message={error} onRetry={() => onRetry(key)} />
        </div>
      )
    case 'stopped':
      return (
        <div>
          {banner}
          <Partial text={text} />
          <RetryLine message="You stopped this answer." onRetry={() => onRetry(key)} />
        </div>
      )
    default:
      return <p className="text-small text-muted">No answer was saved for this question.</p>
  }
}

/** One question and its answer. */
export default function TurnView(props: Props) {
  const { turn } = props
  const { question } = turn
  return (
    <li className="flex flex-col gap-3">
      {question ? (
        <div className="flex justify-end">
          <p className="max-w-[85%] whitespace-pre-line rounded-lg bg-primary-soft px-4 py-2">{question}</p>
        </div>
      ) : null}
      <Reply {...props} />
    </li>
  )
}
