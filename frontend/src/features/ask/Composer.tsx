import { ArrowUp } from 'lucide-react'
import { useState, type ChangeEvent, type FormEvent, type KeyboardEvent, type ReactNode, type RefObject } from 'react'
import { MAX_QUESTION_LENGTH } from './api'

type Props = {
  busy: boolean
  // Sends the question; false when it wasn't sent (another answer is being written).
  onAsk: (question: string) => boolean
  policyChip: ReactNode
  inputRef: RefObject<HTMLTextAreaElement | null>
}

/** Auto-growing question box (UI_DESIGN.md 5.6): Enter sends, Shift+Enter adds a line. Sending
 * clears it and keeps the focus there. */
export default function Composer({ busy, onAsk, policyChip, inputRef }: Props) {
  const [question, setQuestion] = useState('')
  const [invalid, setInvalid] = useState(false)

  function send() {
    if (busy) return
    const trimmed = question.trim()
    setInvalid(!trimmed)
    if (!trimmed) return
    if (onAsk(trimmed)) setQuestion('')
    inputRef.current?.focus()
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    send()
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    const { key, shiftKey, nativeEvent } = event
    if (key !== 'Enter' || shiftKey || nativeEvent.isComposing) return
    event.preventDefault()
    send()
  }

  function handleChange(event: ChangeEvent<HTMLTextAreaElement>) {
    const { value } = event.currentTarget
    setQuestion(value)
    if (invalid && value.trim()) setInvalid(false)
  }

  return (
    <form onSubmit={handleSubmit} noValidate className="rounded-lg border border-border bg-surface p-3 shadow-elev-1 focus-within:border-primary">
      <label htmlFor="question" className="sr-only">
        Your question
      </label>
      <textarea
        id="question"
        ref={inputRef}
        rows={2}
        value={question}
        onChange={handleChange}
        onKeyDown={handleKeyDown}
        maxLength={MAX_QUESTION_LENGTH}
        aria-invalid={invalid}
        aria-describedby={invalid ? 'question-error' : 'question-hint'}
        placeholder="Ask about your policy, e.g. Is cataract surgery covered?"
        className="field-sizing-content max-h-60 min-h-12 w-full resize-none bg-transparent px-1 text-text placeholder:text-muted focus:outline-none"
      />
      {invalid ? (
        <p id="question-error" className="px-1 text-small text-not-covered">
          Type a question first.
        </p>
      ) : (
        <p id="question-hint" className="sr-only">
          Enter sends. Shift and Enter adds a new line.
        </p>
      )}
      <div className="mt-2 flex items-center justify-between gap-2">
        <div className="min-w-0">{policyChip}</div>
        <button
          type="submit"
          disabled={busy}
          className="inline-flex min-h-11 shrink-0 items-center gap-2 rounded-md bg-primary px-4 font-medium text-on-primary transition-transform duration-(--motion-instant) active:scale-[0.98] disabled:opacity-60"
        >
          <ArrowUp size={18} aria-hidden="true" />
          Ask
        </button>
      </div>
    </form>
  )
}
