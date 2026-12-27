import { CircleAlert } from 'lucide-react'
import type { SummaryField } from './api'
import SourceButton from './SourceButton'

type Props = { field: SummaryField; text: string }

/** One fact under the policy's name (insurer, plan, period), read from the summary card: marked like a
 * key-number tile when it needs review, with its Source. */
export default function HeaderFact({ field, text }: Props) {
  const { label, needs_review: needsReview, citation } = field
  return (
    <span className="inline-flex flex-wrap items-center gap-x-1">
      <span className="sr-only">{label}: </span>
      <span
        data-value
        title={needsReview ? 'Needs review: we weren’t sure we read this right. Check the source.' : undefined}
        className={needsReview ? 'underline decoration-partial decoration-dotted decoration-2 underline-offset-4' : ''}
      >
        {text}
      </span>
      {needsReview ? (
        <span className="inline-flex items-center gap-1 rounded-full bg-primary-soft px-2 py-0.5 text-caption font-medium text-text">
          <CircleAlert size={14} aria-hidden="true" className="text-partial" />
          Needs review
        </span>
      ) : null}
      {citation ? <SourceButton label={label} citation={citation} /> : null}
    </span>
  )
}
