import { describe, expect, it } from 'vitest'
import { comparable, findAll, findQuote, type PageText } from './textMatch'

const page = (number: number, items: string[]): PageText => ({ page: number, items })
// The text each range covers, joined.
const covered = (pages: PageText[], ranges: { page: number; item: number; start: number; end: number }[]) =>
  ranges.map(({ page: p, item, start, end }) => pages.find((x) => x.page === p)!.items[item]!.slice(start, end)).join('|')

describe('findQuote', () => {
  it('finds a quote inside one item', () => {
    const pages = [page(3, ['4.1 Cosmetic treatment. Cosmetic treatment is not covered under this policy.'])]
    const found = findQuote(pages, 'Cosmetic treatment is not covered under this policy.')
    expect(found).toEqual([{ page: 3, item: 0, start: 24, end: 76 }])
  })

  it('spans items and line breaks, whatever the spacing and case', () => {
    const pages = [page(2, ['4.2 Dental care. Dental care is not ', 'covered', ' under this', 'policy unless caused by an accident.'])]
    const found = findQuote(pages, 'dental care is NOT covered under   this policy\nunless caused')!
    expect(covered(pages, found)).toBe('Dental care is not|covered|under this|policy unless caused')
    expect(found.map((r) => r.item)).toEqual([0, 1, 2, 3])
  })

  it('reads ligatures, curly quotes, dashes and soft hyphens as the backend does', () => {
    const pages = [page(1, ['\u201CHospital\u201D means a regis\u00ADtered ', 'insti\uFB01ed place \u2013 for in-patient care.'])]
    expect(findQuote(pages, '"Hospital" means a registered instified place - for in-patient care.')).not.toBeNull()
  })

  it('carries a quote on to the next page, starting on the first', () => {
    const pages = [page(4, ['Claims are paid within thirty']), page(5, ['days of the last document.'])]
    const found = findQuote(pages, 'paid within thirty days of the last')!
    expect(found.map((r) => r.page)).toEqual([4, 5])
    expect(covered(pages, found)).toBe('paid within thirty|days of the last')
  })

  it('refuses a quote that starts on a later page, or is missing or empty', () => {
    const pages = [page(4, ['Nothing here.']), page(5, ['Cataract is covered after 12 months.'])]
    expect(findQuote(pages, 'Cataract is covered')).toBeNull()
    expect(findQuote(pages, 'Not in the document at all')).toBeNull()
    expect(findQuote(pages, '   ')).toBeNull()
    expect(findQuote([], 'anything')).toBeNull()
  })

  it('takes the first occurrence on the page', () => {
    const pages = [page(1, ['Room rent is covered.', 'Room rent is covered.'])]
    expect(findQuote(pages, 'Room rent is covered.')).toEqual([{ page: 1, item: 0, start: 0, end: 21 }])
  })

  it('keeps characters outside the basic plane whole', () => {
    const pages = [page(1, ['Ward \u{1D400} is covered'])]
    const found = findQuote(pages, '\u{1D400} is')!
    // NFKC folds the bold A to "a"; the range still covers the whole surrogate pair.
    expect(covered(pages, found)).toBe('\u{1D400} is')
  })
})

describe('findAll', () => {
  it('finds every occurrence on every page, never across pages', () => {
    const pages = [page(1, ['Ambulance cover. ambulance', ' limit']), page(2, ['No AMBU', 'LANCE here? ambulance.'])]
    const found = findAll(pages, 'ambulance')
    expect(found).toHaveLength(4)
    expect(found.map((ranges) => ranges[0]!.page)).toEqual([1, 1, 2, 2])
    expect(covered(pages, found[2]!)).toBe('AMBU|LANCE')
  })

  it('finds nothing for an empty term and stops at the limit', () => {
    expect(findAll([page(1, ['a a a'])], ' ')).toEqual([])
    expect(findAll([page(1, ['a a a'])], 'a', 2)).toHaveLength(2)
  })
})

describe('comparable', () => {
  it('drops whitespace and folds case', () => {
    expect(comparable(' Co-Payment\n of 10% ')).toBe('co-paymentof10%')
  })
})
