import { Link } from '@tanstack/react-router'
import { CircleAlert, CircleCheck, Loader, TriangleAlert } from 'lucide-react'
import { errorMessage } from '@/lib/api'
import type { Policy } from '@/features/policy/api'
import { fieldByKey, formatValue, renewalDays, renewalText } from '@/features/policy/fields'
import { policyTitle } from '@/features/policy/PolicyHeader'
import { CARD_STATUS_LABEL, cardStatus, type CardStatus, type SummaryResult } from './status'

const STATUS_STYLE: Record<CardStatus, { className: string; Icon: typeof CircleCheck }> = {
  ready: { className: 'border-covered text-covered', Icon: CircleCheck },
  processing: { className: 'border-primary text-primary', Icon: Loader },
  review: { className: 'border-partial text-partial', Icon: CircleAlert },
  failed: { className: 'border-not-covered text-not-covered', Icon: TriangleAlert },
}

export function initials(name: string): string {
  const letters = name
    .split(/[\s_-]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((word) => word[0]?.toUpperCase() ?? '')
  return letters.join('') || 'P'
}

type Props = { policy: Policy; summary: SummaryResult | null; today: Date }

/** One policy on Home (UI_DESIGN.md 5.4): initials, plan name, sum insured, days until renewal, status. */
export default function HomePolicyCard({ policy, summary, today }: Props) {
  const { id, insurer } = policy
  const title = policyTitle(policy)
  const { data, error, isPending = false, refetch } = summary ?? {}
  const { fields = [] } = data ?? {}
  const status = cardStatus(policy, data)
  const { className, Icon } = STATUS_STYLE[status]
  const { value: sumInsured = null, unit = null } = fieldByKey(fields, 'sum_insured') ?? {}
  const renewal = renewalDays(fields, today)

  return (
    <li className="flex flex-col rounded-lg border border-border bg-surface shadow-elev-1 transition-transform duration-(--motion-instant) hover:-translate-y-px">
      <Link to="/policies/$policyId" params={{ policyId: id }} className="flex flex-1 gap-4 rounded-lg p-4">
        <span aria-hidden="true" className="flex size-11 shrink-0 items-center justify-center rounded-md bg-primary text-small font-semibold text-on-primary">
          {initials(insurer ?? title)}
        </span>
        <span className="flex min-w-0 flex-1 flex-col gap-1">
          <span className="break-words font-semibold">{title}</span>
          {insurer ? <span className="text-small text-muted">{insurer}</span> : null}
          {summary && isPending ? (
            <span aria-hidden="true" className="skeleton mt-1 h-5 w-2/3 rounded-sm" />
          ) : (
            <span className="flex flex-wrap gap-x-4 text-small">
              {sumInsured !== null ? (
                <span>
                  <span className="text-muted">Sum insured </span>
                  <span className="font-semibold tabular-nums">{formatValue(sumInsured, unit)}</span>
                </span>
              ) : null}
              {renewal !== null ? <span className="tabular-nums">{renewalText(renewal)}</span> : null}
            </span>
          )}
          <span className={`mt-1 inline-flex w-fit items-center gap-1 rounded-full border bg-surface px-2 text-caption font-medium ${className}`}>
            <Icon size={14} aria-hidden="true" />
            {CARD_STATUS_LABEL[status]}
          </span>
        </span>
      </Link>
      {summary && error && data === undefined ? (
        <div role="alert" className="flex flex-wrap items-center gap-2 border-t border-border px-4 py-2 text-small text-not-covered">
          <span>{errorMessage(error)}</span>
          <button type="button" onClick={() => void refetch?.()} className="min-h-11 px-2 font-medium text-primary underline">
            Retry
          </button>
        </div>
      ) : null}
    </li>
  )
}
