import { describe, expect, it } from 'vitest'
import type { SummaryField } from './api'
import { addMonths, daysUntil, formatPeriod, formatValue, headsUps, parseDate, parsePeriod, renewalDays, renewalText, waitingEnds } from './fields'

const citation = { document_id: 'd', page: 1, section: 'Preamble', clause_id: null, quote: 'Policy period: …' }

function field(key: string, value: SummaryField['value'], extra: Partial<SummaryField> = {}): SummaryField {
  return { key, label: key, value, unit: null, confidence: 0.9, needs_review: false, citation, ...extra }
}

const TODAY = new Date(2026, 11, 27, 15, 30)

describe('formatValue', () => {
  it.each([
    [500000, 'INR', '₹5,00,000'],
    [25000, 'INR', '₹25,000'],
    [0, 'INR', 'None'],
    [10, 'percent', '10%'],
    [0, 'percent', 'None'],
    [1, 'days', '1 day'],
    [30, 'days', '30 days'],
    [1, 'months', '1 month'],
    [36, 'months', '36 months'],
    ['1% of sum insured per day', null, '1% of sum insured per day'],
    [null, 'INR', 'Not found'],
    ['', null, 'Not found'],
    [[], null, 'None'],
    [['Cataract: 40000', 'Knee: 100000'], null, 'Cataract: 40000, Knee: 100000'],
    [7, null, '7'],
  ] as const)('%j %s reads %s', (value, unit, expected) => {
    expect(formatValue(value as SummaryField['value'], unit)).toBe(expected)
  })
})

describe('dates', () => {
  it('reads calendar dates and refuses impossible ones', () => {
    expect(parseDate('2027-01-26')).toEqual(new Date(2027, 0, 26))
    expect(parseDate('2027-02-30')).toBeNull()
    expect(parseDate('26-01-2027')).toBeNull()
    expect(parsePeriod('2026-01-26/2027-01-26')).toEqual({ start: new Date(2026, 0, 26), end: new Date(2027, 0, 26) })
    expect(parsePeriod('2026-01-26')).toBeNull()
    expect(parsePeriod(5)).toBeNull()
    expect(formatPeriod('2026-01-26/2027-01-26')).toBe('26 Jan 2026 to 26 Jan 2027')
    expect(formatPeriod('soon')).toBe('soon')
  })

  it('counts whole days whatever the time of day', () => {
    expect(daysUntil(new Date(2027, 0, 26), TODAY)).toBe(30)
    expect(daysUntil(new Date(2026, 11, 27), TODAY)).toBe(0)
    expect(daysUntil(new Date(2026, 11, 26), TODAY)).toBe(-1)
  })

  it('adds months without spilling into the next month', () => {
    expect(addMonths(new Date(2026, 0, 31), 1)).toEqual(new Date(2026, 1, 28))
    expect(addMonths(new Date(2026, 0, 26), 36)).toEqual(new Date(2029, 0, 26))
  })
})

describe('renewal', () => {
  it('counts days to the end of a confident period only', () => {
    expect(renewalDays([field('policy_period', '2026-01-26/2027-01-26')], TODAY)).toBe(30)
    expect(renewalDays([field('policy_period', '2026-01-26/2027-01-26', { needs_review: true })], TODAY)).toBeNull()
    expect(renewalDays([], TODAY)).toBeNull()
    expect(renewalText(30)).toBe('Renews in 30 days')
    expect(renewalText(1)).toBe('Renews in 1 day')
    expect(renewalText(0)).toBe('Renews today')
    expect(renewalText(-3)).toBe('Ended')
  })
})

describe('headsUps', () => {
  const months = { unit: 'months' }
  it('shows a renewal within 60 days and a waiting period ending within 90, soonest first', () => {
    const fields = [
      field('policy_period', '2026-02-15/2027-02-15'), // renewal in 50 days
      field('specific_disease_waiting_period', 12, months), // ends 2027-02-15 too
      field('ped_waiting_period', 11, months), // ends 2027-01-15: in 19 days
      field('initial_waiting_period', 30, { unit: 'days' }), // long over
    ]
    expect(headsUps(fields, TODAY).map(({ key, days, text }) => [key, days, text])).toEqual([
      ['ped_waiting_period', 19, 'Your pre-existing disease waiting period ends in 19 days'],
      ['renewal', 50, 'Renewal in 50 days'],
      ['specific_disease_waiting_period', 50, 'Your specific disease waiting period ends in 50 days'],
    ])
    expect(headsUps(fields, TODAY)[0]?.citation).toEqual(citation)
  })

  it('says nothing about a renewal more than 60 days away or a waiting period more than 90', () => {
    const fields = [field('policy_period', '2026-02-26/2027-02-26'), field('ped_waiting_period', 15, months)]
    expect(daysUntil(new Date(2027, 1, 26), TODAY)).toBe(61)
    expect(headsUps(fields, TODAY)).toEqual([])
  })

  it('says when today is the day, and when the policy has ended', () => {
    expect(headsUps([field('policy_period', '2025-12-27/2026-12-27')], TODAY).map(({ text }) => text)).toEqual(['Renewal today'])
    expect(headsUps([field('policy_period', '2025-12-01/2026-12-01')], TODAY).map(({ text }) => text)).toEqual([
      'This policy ended on 1 Dec 2026. Renew it to stay covered.',
    ])
  })

  it('never warns from a value that needs review', () => {
    expect(headsUps([field('policy_period', '2026-01-26/2027-01-26', { needs_review: true })], TODAY)).toEqual([])
    const fields = [field('policy_period', '2026-02-26/2027-02-26'), field('ped_waiting_period', 11, { ...months, needs_review: true })]
    expect(headsUps(fields, TODAY)).toEqual([])
    expect(headsUps([field('policy_period', '2026-02-26/2027-02-26'), field('ped_waiting_period', 0, months)], TODAY)).toEqual([])
  })

  it('finds when a waiting period ends', () => {
    const fields = [field('policy_period', '2026-01-26/2027-01-26'), field('initial_waiting_period', 30, { unit: 'days' }), field('ped_waiting_period', 36, months)]
    expect(waitingEnds(fields, 'initial_waiting_period')).toEqual(new Date(2026, 1, 25))
    expect(waitingEnds(fields, 'ped_waiting_period')).toEqual(new Date(2029, 0, 26))
    expect(waitingEnds([], 'ped_waiting_period')).toBeNull()
  })
})
