import { useNavigate } from '@tanstack/react-router'
import { Search } from 'lucide-react'
import { useState, type ChangeEvent, type FormEvent } from 'react'
import { MAX_QUESTION_LENGTH } from '@/features/ask/api'
import type { Policy } from '@/features/policy/api'
import { policyTitle } from '@/features/policy/PolicyHeader'

const SUGGESTED = ['Is cataract surgery covered?', "What's my room-rent limit?", 'When does my pre-existing disease waiting period end?']

/** The Home Ask bar (UI_DESIGN.md 5.4): a question and the policy it's about, sent to Ask. Suggested
 * questions show while the bar has focus. Recent questions join them with conversations (1.16). */
export default function AskBar({ policies }: { policies: Policy[] }) {
  const navigate = useNavigate()
  const [question, setQuestion] = useState('')
  const [policy, setPolicy] = useState('')
  const [invalid, setInvalid] = useState(false)
  const ready = policies.filter(({ status }) => status === 'ready')

  function ask(text: string) {
    const trimmed = text.trim()
    setInvalid(!trimmed)
    if (trimmed) void navigate({ to: '/ask', search: { q: trimmed, policy: policy || undefined } })
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    ask(question)
  }

  function handleQuestion(event: ChangeEvent<HTMLInputElement>) {
    const { value } = event.currentTarget
    setQuestion(value)
    if (invalid && value.trim()) setInvalid(false)
  }

  function handlePolicy(event: ChangeEvent<HTMLSelectElement>) {
    const { value } = event.currentTarget
    setPolicy(value)
  }

  return (
    // A form with role=search: the <search> element isn't in every supported browser yet.
    // oxlint-disable-next-line jsx-a11y/prefer-tag-over-role
    <form role="search" aria-label="Ask about your policy" onSubmit={handleSubmit} noValidate className="group flex flex-col gap-3 rounded-lg border border-border bg-surface p-4 shadow-elev-1">
      <div className="flex flex-col gap-3 md:flex-row md:items-center">
        <label className="relative min-w-0 flex-1">
          <span className="sr-only">Your question</span>
          <Search size={20} aria-hidden="true" className="absolute top-1/2 left-3 -translate-y-1/2 text-muted" />
          <input
            type="text"
            value={question}
            onChange={handleQuestion}
            maxLength={MAX_QUESTION_LENGTH}
            aria-invalid={invalid}
            aria-describedby={invalid ? 'ask-bar-error' : undefined}
            placeholder="Ask anything about your policy"
            className="min-h-12 w-full rounded-md border border-border bg-surface py-2 pr-3 pl-10 text-body text-text placeholder:text-muted"
          />
        </label>
        <div className="flex gap-3">
          <label className="min-w-0 flex-1 md:flex-none">
            <span className="sr-only">Policy</span>
            <select
              value={policy}
              onChange={handlePolicy}
              className="min-h-12 w-full max-w-full truncate rounded-full border border-border bg-primary-soft px-4 text-small font-medium text-text md:w-48"
            >
              <option value="">All policies</option>
              {ready.map((item) => {
                const { id } = item
                return (
                  <option key={id} value={id}>
                    {policyTitle(item)}
                  </option>
                )
              })}
            </select>
          </label>
          <button
            type="submit"
            className="min-h-12 shrink-0 rounded-md bg-primary px-5 font-medium text-on-primary transition-transform duration-(--motion-instant) active:scale-[0.98]"
          >
            Ask
          </button>
        </div>
      </div>
      {invalid ? (
        <p id="ask-bar-error" className="text-small text-not-covered">
          Type a question first.
        </p>
      ) : null}
      <div className="hidden flex-col gap-2 group-focus-within:flex">
        <p className="text-caption text-muted">Try asking</p>
        <ul className="flex flex-wrap gap-2">
          {SUGGESTED.map((text) => (
            <li key={text}>
              <button
                type="button"
                // Keeps focus in the bar while pressing (some browsers don't focus a pressed button),
                // so the suggestions stay open until the click lands.
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => ask(text)}
                className="min-h-11 rounded-full border border-border bg-surface px-3 text-small text-text hover:bg-primary-soft"
              >
                {text}
              </button>
            </li>
          ))}
        </ul>
      </div>
    </form>
  )
}
