import { Search } from 'lucide-react'
import { useState, type ChangeEvent } from 'react'
import type { SummaryField } from './api'
import { daysUntil, fieldByKey, formatDate, rupees, waitingEnds } from './fields'
import SourceButton from './SourceButton'
import TileGrid from './TileGrid'

// The content of each policy detail tab, given the summary card's fields (UI_DESIGN.md 5.5).

export const OVERVIEW_KEYS = [
  'sum_insured',
  'co_pay',
  'room_rent_limit',
  'deductible',
  'initial_waiting_period',
  'ped_waiting_period',
  'specific_disease_waiting_period',
  'restoration_benefit',
  'no_claim_bonus',
] as const
const COVERAGE_KEYS = ['sum_insured', 'room_rent_limit', 'co_pay', 'deductible', 'restoration_benefit', 'no_claim_bonus'] as const
const WAITING_KEYS = ['initial_waiting_period', 'ped_waiting_period', 'specific_disease_waiting_period'] as const

export function Overview({ fields }: { fields: SummaryField[] }) {
  return <TileGrid fields={fields} keys={OVERVIEW_KEYS} />
}

// "Cataract: 40000" reads "Cataract: ₹40,000".
function subLimit(item: string): string {
  const match = /^(.*):\s*(\d+)$/.exec(item)
  if (!match) return item
  const [, name = '', amount = '0'] = match
  return `${name}: ${rupees(Number(amount))}`
}

function ListField({ field, empty }: { field: SummaryField | null; empty: string }) {
  if (!field) return null
  const { key, label, value, citation, needs_review: needsReview } = field
  const raw = Array.isArray(value) ? value : []
  const items = key === 'key_sub_limits' ? raw.map(subLimit) : raw
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-x-2">
        <h3 className="text-body font-semibold">{label}</h3>
        {needsReview ? <span className="rounded-full bg-primary-soft px-2 py-0.5 text-caption font-medium">Needs review</span> : null}
        {citation ? <SourceButton label={label} citation={citation} /> : null}
      </div>
      {items.length === 0 ? (
        <p className="text-muted">{empty}</p>
      ) : (
        <ul className="flex flex-col gap-1">
          {items.map((item) => (
            <li key={item} className="rounded-md border border-border bg-surface px-3 py-2 tabular-nums">
              {item}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

export function Coverage({ fields }: { fields: SummaryField[] }) {
  return (
    <div className="flex flex-col gap-5">
      <TileGrid fields={fields} keys={COVERAGE_KEYS} />
      <ListField field={fieldByKey(fields, 'key_sub_limits')} empty="We didn't find any sub-limits." />
    </div>
  )
}

export function WaitingPeriods({ fields, today }: { fields: SummaryField[]; today: Date }) {
  const details: Record<string, string> = {}
  const { needs_review: periodUnsure = true } = fieldByKey(fields, 'policy_period') ?? {}
  for (const key of WAITING_KEYS) {
    const ends = waitingEnds(fields, key)
    if (!ends) continue
    // A date counted from a policy period we weren't sure of would be false comfort.
    if (periodUnsure) details[key] = 'End date unknown until the policy period is checked'
    else details[key] = daysUntil(ends, today) < 0 ? `Ended on ${formatDate(ends)}` : `Ends on ${formatDate(ends)}`
  }
  return <TileGrid fields={fields} keys={WAITING_KEYS} details={details} />
}

export function Exclusions({ fields }: { fields: SummaryField[] }) {
  const [term, setTerm] = useState('')
  const field = fieldByKey(fields, 'top_exclusions')
  const { value = null, citation = null, label = 'Top exclusions' } = field ?? {}
  const all = Array.isArray(value) ? value : []
  const wanted = term.trim().toLowerCase()
  const shown = wanted ? all.filter((item) => item.toLowerCase().includes(wanted)) : all

  function handleChange(event: ChangeEvent<HTMLInputElement>) {
    const { value: typed } = event.currentTarget
    setTerm(typed)
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-x-2">
        <h3 className="text-body font-semibold">{label}</h3>
        {citation ? <SourceButton label={label} citation={citation} /> : null}
      </div>
      <label className="relative block max-w-md">
        <span className="sr-only">Search exclusions</span>
        <Search size={16} aria-hidden="true" className="absolute top-1/2 left-3 -translate-y-1/2 text-muted" />
        <input
          type="search"
          value={term}
          onChange={handleChange}
          placeholder="Search exclusions"
          className="min-h-11 w-full rounded-sm border border-border bg-surface py-2 pr-3 pl-9 text-text placeholder:text-muted"
        />
      </label>
      {all.length === 0 ? <p className="text-muted">We didn't find a list of exclusions in this policy.</p> : null}
      {all.length > 0 && shown.length === 0 ? <p className="text-muted">No exclusion matches “{term.trim()}”.</p> : null}
      {shown.length > 0 ? (
        <ul className="flex flex-col gap-2">
          {shown.map((item) => (
            <li key={item} className="rounded-md border border-border bg-surface px-4 py-3">
              <span className="font-medium">{item}</span>
              <span className="block text-small text-muted">Not covered under this policy.</span>
            </li>
          ))}
        </ul>
      ) : null}
      <output aria-live="polite" className="sr-only">
        {wanted ? `${shown.length} of ${all.length} exclusions shown` : ''}
      </output>
    </div>
  )
}
