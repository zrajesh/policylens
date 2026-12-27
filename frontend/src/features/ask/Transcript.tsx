import { useEffect, useMemo, useRef } from 'react'
import { collectCitations, ConversationCitationsContext } from './conversationCitations'
import TurnView from './TurnView'
import type { Turn } from './turns'

type Props = {
  turns: Turn[]
  documentNames: Map<string, string>
  busy: boolean
  refreshing: boolean
  onFollowUp: (question: string) => void
  onRetry: (key: string) => void
  onStop: () => void
}

/** The conversation, oldest first. The log is not live (that would read out every word): the screen's
 * own live region announces each answer once, when it is complete. */
export default function Transcript({ turns, refreshing, ...rest }: Props) {
  const list = useRef<HTMLOListElement>(null)
  const count = turns.length
  const { documentNames } = rest
  const citations = useMemo(() => collectCitations(turns.map((turn) => (turn.state === 'done' ? turn.answer : null)), documentNames), [turns, documentNames])

  // A new question scrolls into view.
  useEffect(() => {
    const last = list.current?.lastElementChild
    if (count === 0 || !last || typeof last.scrollIntoView !== 'function') return
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    last.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'nearest' })
  }, [count])

  return (
    <ConversationCitationsContext.Provider value={citations}>
    <div role="log" aria-label="Conversation" aria-live="off" aria-busy={refreshing}>
      <ol ref={list} className="flex flex-col gap-6">
        {turns.map((turn) => (
          <TurnView key={turn.key} turn={turn} {...rest} />
        ))}
      </ol>
    </div>
    </ConversationCitationsContext.Provider>
  )
}
