import { HeartHandshake, Siren } from 'lucide-react'
import { useContext } from 'react'
import { useOptionalDocumentViewer } from '@/features/viewer/ViewerProvider'
import type { AnswerContract } from './api'
import CitationCard from './CitationCard'
import { ConversationCitationsContext } from './conversationCitations'
import Conditions from './Conditions'
import HelpBanner from './HelpBanner'
import VerdictBadge from './VerdictBadge'

export const MEDICAL_REDIRECT = "I can't advise on treatment, but here's what your policy says about it."

type Props = {
  answer: AnswerContract
  documentNames: Map<string, string>
  onFollowUp: (question: string) => void
  // Follow-ups can't be asked while another answer is being written.
  busy: boolean
}

function FollowUps({ questions, onFollowUp, busy }: { questions: string[]; onFollowUp: Props['onFollowUp']; busy: boolean }) {
  if (questions.length === 0) return null
  return (
    <fieldset aria-label="Follow-up questions" className="m-0 mt-4 flex min-w-0 flex-wrap gap-2 border-0 p-0">
      {questions.map((question) => (
        <button
          key={question}
          type="button"
          disabled={busy}
          onClick={() => onFollowUp(question)}
          className="min-h-11 rounded-full border border-border bg-surface px-4 text-left text-small font-medium text-primary transition-[background-color,transform] duration-(--motion-instant) hover:bg-primary-soft active:scale-[0.98] disabled:opacity-60"
        >
          {question}
        </button>
      ))}
    </fieldset>
  )
}

function Summary({ answer }: { answer: AnswerContract }) {
  const { summary, safety = null } = answer
  if (safety === 'medical_advice' && summary.startsWith(MEDICAL_REDIRECT)) {
    // The gentle redirect card (UI_DESIGN.md 5.6): insurance information only.
    const rest = summary.slice(MEDICAL_REDIRECT.length).trim()
    return (
      <div className="mt-3 rounded-md border border-border bg-primary-soft p-4">
        <p className="flex items-start gap-2 font-medium">
          <HeartHandshake size={20} aria-hidden="true" className="mt-0.5 shrink-0 text-primary" />
          <span>{MEDICAL_REDIRECT}</span>
        </p>
        {rest ? <p className="mt-2">{rest}</p> : null}
      </div>
    )
  }
  return <p className="mt-3 whitespace-pre-line">{summary}</p>
}

/** A saved emergency answer: the 112 message, in the emergency colour (no verdict, no clauses). */
function EmergencyAnswer({ summary }: { summary: string }) {
  return (
    <article aria-label="Answer" className="rounded-lg bg-emergency p-4 text-white">
      <p className="flex items-start gap-2 font-semibold">
        <Siren size={20} aria-hidden="true" className="mt-0.5 shrink-0" />
        <span className="whitespace-pre-line">{summary}</span>
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        <a href="tel:112" className="inline-flex min-h-11 items-center rounded-md bg-white px-4 font-semibold text-emergency">
          Call 112
        </a>
        {summary.includes('14416') ? (
          <a href="tel:14416" aria-label="Call Tele-MANAS 14416" className="inline-flex min-h-11 items-center rounded-md border border-white px-4 font-semibold text-white">
            Tele-MANAS 14416
          </a>
        ) : null}
      </div>
    </article>
  )
}

/** Verdict, summary, conditions, citations and follow-ups (UI_DESIGN.md 5.6). */
export default function AnswerBlock({ answer, documentNames, onFollowUp, busy }: Props) {
  const { verdict, conditions, citations, follow_ups: followUps, safety = null, summary, alert = false } = answer
  const viewer = useOptionalDocumentViewer()
  const conversation = useContext(ConversationCitationsContext)
  if (safety === 'emergency') return <EmergencyAnswer summary={summary} />
  const closest = verdict === 'unclear'
  const label = closest ? 'Closest clauses' : 'Citations'
  const named = citations.map((citation) => ({
    documentId: citation.document_id,
    documentName: documentNames.get(citation.document_id) ?? 'Your policy',
    page: citation.page,
    quote: citation.quote,
  }))
  // Within the whole conversation when the answer is part of one, so previous and next walk all of it.
  const openAt = (index: number) => {
    const offset = conversation?.offsets.get(answer)
    return conversation && offset !== undefined ? { citations: conversation.all, index: offset + index } : { citations: named, index }
  }
  return (
    <article aria-label="Answer" className="rounded-lg border border-border bg-surface p-4 shadow-elev-1 sm:p-5">
      {verdict === 'not_applicable' && citations.length === 0 ? null : <VerdictBadge verdict={verdict} />}
      <Summary answer={answer} />
      {alert ? <HelpBanner /> : null}
      <Conditions conditions={conditions} />
      {citations.length > 0 ? (
        <div className="mt-4">
          <h3 className="text-small font-semibold text-muted">{label}</h3>
          <ul aria-label={label} className="mt-2 flex flex-col gap-2">
            {citations.map((citation, index) => (
              <CitationCard
                // oxlint-disable-next-line react/no-array-index-key -- citations have no id and never reorder
                key={index}
                citation={citation}
                marker={index + 1}
                documentName={named[index]?.documentName ?? 'Your policy'}
                onOpen={viewer ? (opener) => viewer.open(openAt(index), opener) : undefined}
              />
            ))}
          </ul>
        </div>
      ) : null}
      <FollowUps questions={followUps} onFollowUp={onFollowUp} busy={busy} />
    </article>
  )
}
