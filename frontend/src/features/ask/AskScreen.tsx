import { useQuery } from '@tanstack/react-query'
import { useNavigate, useParams, useSearch } from '@tanstack/react-router'
import { useEffect, useMemo, useRef, useState } from 'react'
import { documentsQuery, type LibraryDocument } from '@/features/library/api'
import Page from '@/features/shell/Page'
import { ApiError } from '@/lib/api'
import { conversationQuery, type AnswerContract } from './api'
import Composer from './Composer'
import { ConversationEmpty, ConversationError, ConversationMissing, ConversationSkeleton } from './ConversationStates'
import Disclaimer from './Disclaimer'
import EmergencyBanner from './EmergencyBanner'
import PolicyChip from './PolicyChip'
import Transcript from './Transcript'
import useConversation from './useConversation'
import { verdictLabel } from './VerdictBadge'

const NO_DOCUMENTS: LibraryDocument[] = []

function announce(answer: AnswerContract): string {
  const { verdict, summary, safety = null } = answer
  if (safety === 'emergency' || verdict === 'not_applicable') return summary
  return `${verdictLabel(verdict)}. ${summary}`
}

function useDocumentNames(): Map<string, string> {
  const { data } = useQuery(documentsQuery)
  const { items = NO_DOCUMENTS } = data ?? {}
  return useMemo(() => new Map(items.map(({ id, filename, policy_name: name }) => [id, filename ?? name])), [items])
}

function Conversation({ conversationId, onAnnounce }: { conversationId: string | null; onAnnounce: (text: string) => void }) {
  const navigate = useNavigate()
  const { q = '', policy = '' } = useSearch({ strict: false }) as { q?: string; policy?: string }
  const [chosenPolicy, setChosenPolicy] = useState<string | null>(policy || null)
  const [emergency, setEmergency] = useState<string | null>(null)
  const emergencyRef = useRef(false)
  const pendingOpen = useRef<string | null>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const documentNames = useDocumentNames()
  const summary = useQuery({ ...conversationQuery(conversationId ?? ''), enabled: conversationId !== null })
  const { data: about } = summary
  const { policy_id: savedPolicy = null } = about ?? {}

  function open(id: string) {
    void navigate({ to: '/ask/$conversationId', params: { conversationId: id }, replace: true })
  }

  const { turns, busy, ask, retry, stop, history } = useConversation({
    conversationId,
    policyId: conversationId ? savedPolicy : chosenPolicy,
    onStarted: (id) => {
      // An emergency stays on screen: the conversation opens at its address once the banner is dismissed.
      if (emergencyRef.current) pendingOpen.current = id
      else open(id)
    },
    onAnswer: (answer) => {
      onAnnounce(announce(answer))
      const { safety = null, summary: text } = answer
      if (safety === 'emergency') {
        emergencyRef.current = true
        setEmergency(text)
      }
    },
  })

  // A question from the Home Ask bar is asked once, straight away, and leaves the address.
  const askedFromHome = useRef(false)
  useEffect(() => {
    if (askedFromHome.current || conversationId !== null || !q) return
    askedFromHome.current = true
    ask(q)
    void navigate({ to: '/ask', search: { policy: policy || undefined }, replace: true })
  }, [ask, conversationId, navigate, policy, q])

  function dismiss() {
    emergencyRef.current = false
    setEmergency(null)
    const id = pendingOpen.current
    pendingOpen.current = null
    if (id) open(id)
  }

  function sendNow(question: string): boolean {
    onAnnounce('')
    return ask(question)
  }

  const { isPending, isFetching, error, refetch } = history
  const loading = conversationId !== null && isPending
  const failed = conversationId !== null && error !== null && !loading
  const missing = failed && error instanceof ApiError && error.status === 404

  function body() {
    if (loading) return <ConversationSkeleton />
    if (missing) return <ConversationMissing />
    if (failed) return <ConversationError error={error} onRetry={() => void refetch()} />
    if (turns.length === 0) return <ConversationEmpty onAsk={sendNow} busy={busy} />
    return (
      <Transcript
        turns={turns}
        documentNames={documentNames}
        busy={busy}
        refreshing={isFetching && !isPending}
        onFollowUp={sendNow}
        onRetry={retry}
        onStop={stop}
      />
    )
  }

  return (
    <>
      {emergency !== null ? (
        <EmergencyBanner summary={emergency} onDismiss={dismiss} />
      ) : (
        <>
          {body()}
          {missing || failed ? null : (
            <Composer
              busy={busy}
              onAsk={sendNow}
              inputRef={inputRef}
              policyChip={<PolicyChip policyId={conversationId ? savedPolicy : chosenPolicy} onChange={conversationId || turns.length > 0 ? null : setChosenPolicy} />}
            />
          )}
        </>
      )}
    </>
  )
}

/** /ask (a new conversation) and /ask/$conversationId (a saved one), loaded on demand. */
export default function AskScreen() {
  const { conversationId } = useParams({ strict: false }) as { conversationId?: string }
  // Outside the conversation, so an answer is still announced when the conversation opens at its address.
  const [announcement, setAnnouncement] = useState('')
  return (
    <>
      <Disclaimer />
      <div className="mt-4">
        <Page title="Ask about your policy">
          <Conversation key={conversationId ?? 'new'} conversationId={conversationId ?? null} onAnnounce={setAnnouncement} />
          <div data-testid="answer-announcer" aria-live="polite" className="sr-only">
            {announcement}
          </div>
        </Page>
      </div>
    </>
  )
}
