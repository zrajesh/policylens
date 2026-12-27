import type { Citation, FieldValue, SummaryField } from './api'

// Pure helpers for the summary card: how a value reads, and the time-based heads-ups (UI_DESIGN.md 5.4).

const RUPEES = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 })
const DATE = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })
const DAY_MS = 86_400_000

export function rupees(amount: number): string {
  return `₹${RUPEES.format(amount)}`
}

const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? '' : 's'}`

/** The value as the card shows it. Lists are shown item by item, so they read as their count here. */
export function formatValue(value: FieldValue, unit: string | null): string {
  if (value === null || value === '') return 'Not found'
  if (Array.isArray(value)) return value.length === 0 ? 'None' : value.join(', ')
  if (typeof value === 'string') return value
  if (unit === 'INR') return value === 0 ? 'None' : rupees(value)
  if (unit === 'percent') return value === 0 ? 'None' : `${value}%`
  if (unit === 'days') return plural(value, 'day')
  if (unit === 'months') return plural(value, 'month')
  return String(value)
}

/** A calendar date (YYYY-MM-DD) as a local date at midnight; null when it isn't one. */
export function parseDate(text: string): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text)
  if (!match) return null
  const [, year = '', month = '', day = ''] = match
  const date = new Date(Number(year), Number(month) - 1, Number(day))
  return date.getMonth() === Number(month) - 1 ? date : null
}

export type Period = { start: Date; end: Date }

/** The policy period, `YYYY-MM-DD/YYYY-MM-DD` (ADR 0010). */
export function parsePeriod(value: FieldValue): Period | null {
  if (typeof value !== 'string') return null
  const [from = '', to = ''] = value.split('/')
  const start = parseDate(from)
  const end = parseDate(to)
  return start && end ? { start, end } : null
}

export function formatDate(date: Date): string {
  return DATE.format(date)
}

export function formatPeriod(value: FieldValue): string {
  const period = parsePeriod(value)
  if (!period) return formatValue(value, null)
  const { start, end } = period
  return `${formatDate(start)} to ${formatDate(end)}`
}

const midnight = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate())

/** Whole calendar days from today to `date` (negative once it has passed). */
export function daysUntil(date: Date, today: Date): number {
  return Math.round((midnight(date).getTime() - midnight(today).getTime()) / DAY_MS)
}

export function addMonths(date: Date, months: number): Date {
  const result = new Date(date.getFullYear(), date.getMonth() + months, date.getDate())
  // 31 January + 1 month is the last day of February, not 3 March.
  if (result.getDate() !== date.getDate()) result.setDate(0)
  return result
}

export function addDays(date: Date, days: number): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + days)
}

export function fieldByKey(fields: SummaryField[], key: string): SummaryField | null {
  return fields.find((field) => field.key === key) ?? null
}

// Only confident values give a heads-up: a guessed date would be false comfort (or false alarm).
function confident(fields: SummaryField[], key: string): SummaryField | null {
  const field = fieldByKey(fields, key)
  return field && !field.needs_review ? field : null
}

/** Days until the policy renews (its period ends), or null when the period isn't known for sure. */
export function renewalDays(fields: SummaryField[], today: Date): number | null {
  const field = confident(fields, 'policy_period')
  const period = field ? parsePeriod(field.value) : null
  return period ? daysUntil(period.end, today) : null
}

export function renewalText(days: number): string {
  if (days < 0) return 'Ended'
  if (days === 0) return 'Renews today'
  return `Renews in ${plural(days, 'day')}`
}

export type HeadsUp = { key: string; days: number; text: string; citation: Citation | null }

// How far ahead a heads-up shows.
export const RENEWAL_NOTICE_DAYS = 60
export const WAITING_NOTICE_DAYS = 90

const WAITING = [
  { key: 'initial_waiting_period', name: 'initial waiting period', unit: 'days' },
  { key: 'ped_waiting_period', name: 'pre-existing disease waiting period', unit: 'months' },
  { key: 'specific_disease_waiting_period', name: 'specific disease waiting period', unit: 'months' },
] as const

const inDays = (days: number) => (days === 0 ? 'today' : `in ${plural(days, 'day')}`)

/** Time-based insights for one policy, soonest first. Each cites the clause it comes from. */
export function headsUps(fields: SummaryField[], today: Date): HeadsUp[] {
  const periodField = confident(fields, 'policy_period')
  const period = periodField ? parsePeriod(periodField.value) : null
  if (!periodField || !period) return []
  const { start, end } = period
  const found: HeadsUp[] = []
  const renewal = daysUntil(end, today)
  if (renewal < 0) found.push({ key: 'renewal', days: renewal, text: `This policy ended on ${formatDate(end)}. Renew it to stay covered.`, citation: periodField.citation })
  else if (renewal <= RENEWAL_NOTICE_DAYS) found.push({ key: 'renewal', days: renewal, text: `Renewal ${inDays(renewal)}`, citation: periodField.citation })
  for (const { key, name, unit } of WAITING) {
    const field = confident(fields, key)
    if (!field || typeof field.value !== 'number' || field.value <= 0) continue
    const { value, citation } = field
    const ends = unit === 'days' ? addDays(start, value) : addMonths(start, value)
    const days = daysUntil(ends, today)
    if (days >= 0 && days <= WAITING_NOTICE_DAYS) found.push({ key, days, text: `Your ${name} ends ${inDays(days)}`, citation })
  }
  return found.toSorted((a, b) => a.days - b.days)
}

/** When a waiting period ends, counted from the start of the policy period; null when unknown. */
export function waitingEnds(fields: SummaryField[], key: string): Date | null {
  const period = parsePeriod(fieldByKey(fields, 'policy_period')?.value ?? null)
  const field = fieldByKey(fields, key)
  if (!period || !field || typeof field.value !== 'number') return null
  const { value, unit } = field
  return unit === 'days' ? addDays(period.start, value) : addMonths(period.start, value)
}
