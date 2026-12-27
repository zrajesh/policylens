import { useState, type ChangeEvent, type FormEvent } from 'react'
import { errorMessage } from '@/lib/api'
import AnswerView from './AnswerView'
import { MAX_QUESTION_LENGTH } from './api'
import useAsk from './useAsk'

export default function AskPanel({ initialQuestion = '' }: { initialQuestion?: string }) {
  const [question, setQuestion] = useState(initialQuestion)
  const [touched, setTouched] = useState(false)
  const { ask, retry, answer, busy, error } = useAsk()
  const trimmed = question.trim()
  const invalid = touched && trimmed.length === 0

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    setTouched(true)
    if (trimmed) ask({ question: trimmed, topK: 5 })
  }

  function handleChange(event: ChangeEvent<HTMLTextAreaElement>) {
    const { value } = event.currentTarget
    setQuestion(value)
  }

  return (
    <section aria-labelledby="ask-heading" className="rounded-lg border border-border bg-surface p-5 shadow-elev-1">
      <h2 id="ask-heading" className="text-h3 font-semibold">
        2. Ask a question
      </h2>
      <form onSubmit={handleSubmit} noValidate className="mt-3 flex flex-col gap-3">
        <label htmlFor="question" className="text-small font-medium">
          Your question
        </label>
        <textarea
          id="question"
          rows={3}
          value={question}
          onChange={handleChange}
          onBlur={() => setTouched(true)}
          maxLength={MAX_QUESTION_LENGTH}
          required
          aria-invalid={invalid}
          aria-describedby={invalid ? 'question-error' : undefined}
          placeholder="Is cataract surgery covered?"
          className="w-full resize-y rounded-sm border border-border bg-surface p-3 text-text placeholder:text-muted"
        />
        {invalid && (
          <p id="question-error" className="text-small text-not-covered">
            Type a question first.
          </p>
        )}
        <div>
          <button
            type="submit"
            disabled={busy}
            className="min-h-11 rounded-md bg-primary px-4 font-medium text-on-primary transition-transform duration-(--motion-instant) active:scale-[0.98] disabled:opacity-60"
          >
            {busy ? 'Checking your policy…' : 'Ask'}
          </button>
        </div>
      </form>

      {error !== null && (
        <div role="alert" className="mt-3 flex flex-wrap items-center gap-2 text-small text-not-covered">
          <span aria-hidden="true">⚠</span>
          <span>{errorMessage(error)}</span>
          <button type="button" onClick={retry} className="min-h-11 px-2 font-medium text-primary underline">
            Retry
          </button>
        </div>
      )}

      <div aria-live="polite" className="mt-4">
        {busy && answer === null && <p className="text-muted">Searching your policy…</p>}
        {answer !== null && <AnswerView answer={answer} stale={busy} />}
      </div>
    </section>
  )
}
