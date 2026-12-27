// Finds a quote (or a search term) in a page's text as pdf.js lays it out: a list of text items, each
// drawn as one span. The backend reads text with another extractor, so spacing, line breaks, case,
// ligatures and curly quotes can differ: both sides are compared without whitespace, case-folded and
// NFKC-normalised. A match is returned as character ranges of the items it covers, so the viewer can
// wrap exactly those characters in a highlight.

export type PageText = { page: number; items: readonly string[] }
export type ItemRange = { page: number; item: number; start: number; end: number }

const PUNCTUATION: Record<string, string> = {
  '\u2018': "'",
  '\u2019': "'",
  '\u201C': '"',
  '\u201D': '"',
  '\u2013': '-',
  '\u2014': '-',
  '\u2212': '-',
  '\u00AD': '',
}

function fold(char: string): string {
  const mapped = PUNCTUATION[char] ?? char
  return mapped.normalize('NFKC').toLowerCase().replace(/\s+/g, '')
}

/** The comparable form of a string: what the matcher sees. */
export function comparable(text: string): string {
  return Array.from(text, fold).join('')
}

type Folded = { text: string; source: { page: number; item: number; offset: number; size: number }[] }

function foldPages(pages: readonly PageText[]): Folded {
  let text = ''
  const source: Folded['source'] = []
  for (const { page, items } of pages) {
    items.forEach((value, item) => {
      let offset = 0
      for (const char of value) {
        const folded = fold(char)
        for (let i = 0; i < folded.length; i += 1) source.push({ page, item, offset, size: char.length })
        text += folded
        offset += char.length
      }
    })
  }
  return { text, source }
}

function toRanges(folded: Folded, start: number, length: number): ItemRange[] {
  const ranges: ItemRange[] = []
  for (let i = start; i < start + length; i += 1) {
    const at = folded.source[i]
    if (!at) continue
    const last = ranges.at(-1)
    if (last && last.page === at.page && last.item === at.item) {
      last.end = Math.max(last.end, at.offset + at.size)
    } else {
      ranges.push({ page: at.page, item: at.item, start: at.offset, end: at.offset + at.size })
    }
  }
  return ranges
}

/** The first place the quote starts on `pages[0]` (it may run on to the pages after), or null. */
export function findQuote(pages: readonly PageText[], quote: string): ItemRange[] | null {
  const needle = comparable(quote)
  const first = pages[0]
  if (!needle || !first) return null
  const folded = foldPages(pages)
  const at = folded.text.indexOf(needle)
  if (at < 0 || folded.source[at]?.page !== first.page) return null
  return toRanges(folded, at, needle.length)
}

/** Every place the term occurs, in page order. Matches never span pages. */
export function findAll(pages: readonly PageText[], term: string, limit = 500): ItemRange[][] {
  const needle = comparable(term)
  if (!needle) return []
  const found: ItemRange[][] = []
  for (const page of pages) {
    const folded = foldPages([page])
    let at = folded.text.indexOf(needle)
    while (at >= 0 && found.length < limit) {
      found.push(toRanges(folded, at, needle.length))
      at = folded.text.indexOf(needle, at + needle.length)
    }
  }
  return found
}
