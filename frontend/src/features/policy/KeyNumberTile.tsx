import { CircleAlert } from 'lucide-react'
import { useId } from 'react'
import type { SummaryField } from './api'
import { formatValue } from './fields'
import SourceButton from './SourceButton'

type Props = { field: SummaryField; detail?: string }

/** One key number of the summary card: label, value (tabular numbers), source link and, when the
 * extraction wasn't sure, a dotted underline and a "Needs review" label (never colour alone). */
export default function KeyNumberTile({ field, detail = '' }: Props) {
  const { label, value, unit, needs_review: needsReview, citation } = field
  const labelId = useId()
  const hintId = useId()
  return (
    // A labelled group (not a fieldset: there is no form control in it), so the label names the tile.
    // oxlint-disable-next-line jsx-a11y/prefer-tag-over-role
    <div role="group" aria-labelledby={labelId} aria-describedby={needsReview ? hintId : undefined} className="flex min-w-0 flex-col gap-1 rounded-md border border-border bg-surface p-4">
      <span id={labelId} className="text-small text-muted">
        {label}
      </span>
      <span
        data-value
        title={needsReview ? 'Needs review: we weren’t sure we read this right. Check the source.' : undefined}
        className={`break-words text-h3 font-semibold tabular-nums ${needsReview ? 'underline decoration-partial decoration-dotted decoration-2 underline-offset-4' : ''}`}
      >
        {formatValue(value, unit)}
      </span>
      {detail ? <span className="text-small text-muted">{detail}</span> : null}
      <span className="mt-auto flex flex-wrap items-center gap-x-2">
        {needsReview ? (
          <span id={hintId} className="inline-flex items-center gap-1 rounded-full bg-primary-soft px-2 py-0.5 text-caption font-medium text-text">
            <CircleAlert size={14} aria-hidden="true" className="text-partial" />
            Needs review
          </span>
        ) : null}
        {citation ? <SourceButton label={label} citation={citation} /> : null}
      </span>
    </div>
  )
}
