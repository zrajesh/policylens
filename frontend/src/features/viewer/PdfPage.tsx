import { useEffect, useRef, useState } from 'react'
import { TextLayer, type PDFDocumentProxy } from './pdf'
import type { ItemRange } from './textMatch'

export type PageHighlights = {
  // The cited quote's characters on this page.
  citation: ItemRange[]
  // Search matches on this page, and which of them (by index into `search`) is the current one.
  search: ItemRange[][]
  activeSearch: number
}

export const NO_HIGHLIGHTS: PageHighlights = { citation: [], search: [], activeSearch: -1 }

type Props = {
  pdf: PDFDocumentProxy
  number: number
  total: number
  size: { width: number; height: number }
  scale: number
  // Drawn only while near the visible part of the document (virtualised).
  near: boolean
  highlights: PageHighlights
  // Changes each time a citation is opened: the first highlight is reported once per change.
  citationToken: string
  // True when the viewer took it (it went to the quote); otherwise the page reports again on its next paint.
  onCitationShown: (mark: HTMLElement, token: string) => boolean
  onSearchShown: (mark: HTMLElement) => void
}

type Layer = { divs: HTMLElement[]; strs: string[] }

const CITATION = 1
const SEARCH = 2
const ACTIVE = 4

/** Wraps the highlighted characters of each text span in <mark>, restoring spans that have none. */
function paint(layer: Layer, highlights: PageHighlights): { citation: HTMLElement | null; active: HTMLElement | null } {
  const flags = new Map<number, Uint8Array>()
  const flag = (range: ItemRange, bit: number) => {
    const text = layer.strs[range.item]
    if (text === undefined) return
    const bits = flags.get(range.item) ?? new Uint8Array(text.length)
    for (let i = range.start; i < Math.min(range.end, text.length); i += 1) bits[i] = (bits[i] ?? 0) | bit
    flags.set(range.item, bits)
  }
  highlights.citation.forEach((range) => flag(range, CITATION))
  highlights.search.forEach((ranges, index) => ranges.forEach((range) => flag(range, SEARCH | (index === highlights.activeSearch ? ACTIVE : 0))))

  let citation: HTMLElement | null = null
  let active: HTMLElement | null = null
  layer.divs.forEach((div, item) => {
    const text = layer.strs[item] ?? ''
    const bits = flags.get(item)
    if (!bits) {
      if (div.dataset.painted) {
        div.textContent = text
        delete div.dataset.painted
      }
      return
    }
    const parts: Node[] = []
    let start = 0
    for (let i = 1; i <= text.length; i += 1) {
      if (i < text.length && bits[i] === bits[start]) continue
      const piece = text.slice(start, i)
      const bit = bits[start] ?? 0
      if (!bit) {
        parts.push(document.createTextNode(piece))
      } else {
        const mark = document.createElement('mark')
        mark.textContent = piece
        if (bit & CITATION) {
          mark.dataset.citationHighlight = ''
          mark.classList.add('citation-mark')
          citation ??= mark
        }
        if (bit & SEARCH) {
          mark.dataset.searchHighlight = ''
          mark.classList.add('search-mark')
          if (bit & ACTIVE) {
            mark.classList.add('search-mark-active')
            active ??= mark
          }
        }
        parts.push(mark)
      }
      start = i
    }
    div.replaceChildren(...parts)
    div.dataset.painted = 'true'
  })
  return { citation, active }
}

/** One page: the canvas pdf.js draws, its text layer (selectable, read by screen readers) and highlights. */
export default function PdfPage({ pdf, number, total, size, scale, near, highlights, citationToken, onCitationShown, onSearchShown }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const textRef = useRef<HTMLDivElement>(null)
  const [layer, setLayer] = useState<Layer | null>(null)
  const reported = useRef('')
  const reportedSearch = useRef<{ search: PageHighlights['search']; index: number } | null>(null)

  useEffect(() => {
    const canvas = canvasRef.current
    const container = textRef.current
    if (!near || !canvas || !container) return undefined
    let live = true
    let cancel = () => {}
    const draw = async () => {
      const page = await pdf.getPage(number)
      if (!live) return
      const viewport = page.getViewport({ scale })
      const ratio = Math.min(window.devicePixelRatio || 1, 2)
      canvas.width = Math.floor(viewport.width * ratio)
      canvas.height = Math.floor(viewport.height * ratio)
      const task = page.render({ canvas, viewport, transform: ratio === 1 ? undefined : [ratio, 0, 0, ratio, 0, 0] })
      // A cancelled render rejects: expected when the page scrolls away or the zoom changes.
      const drawn = task.promise.catch(() => {})
      cancel = () => task.cancel()
      const content = await page.getTextContent()
      if (!live) return
      container.replaceChildren()
      container.style.setProperty('--total-scale-factor', String(scale))
      const text = new TextLayer({ textContentSource: content, container, viewport })
      cancel = () => {
        task.cancel()
        text.cancel()
      }
      await text.render()
      if (live) setLayer({ divs: text.textDivs, strs: text.textContentItemsStr })
      await drawn
    }
    // A cancelled render rejects; nothing to show for it.
    draw().catch(() => {})
    return () => {
      live = false
      cancel()
      setLayer(null)
      container.replaceChildren()
      canvas.width = 0
      canvas.height = 0
    }
  }, [pdf, number, scale, near])

  useEffect(() => {
    // A layer the page has just discarded (the zoom or the fit changed) is not painted: its marks would
    // be detached, with no position to scroll to.
    if (!layer || !textRef.current?.contains(layer.divs[0] ?? null)) return
    const { citation, active } = paint(layer, highlights)
    if (citation && reported.current !== citationToken && onCitationShown(citation, citationToken)) {
      reported.current = citationToken
    }
    const last = reportedSearch.current
    if (active && (last?.search !== highlights.search || last.index !== highlights.activeSearch)) {
      reportedSearch.current = { search: highlights.search, index: highlights.activeSearch }
      onSearchShown(active)
    }
  }, [layer, highlights, citationToken, onCitationShown, onSearchShown])

  return (
    <figure
      aria-label={`Page ${number} of ${total}`}
      data-page-number={number}
      style={{ width: size.width * scale, height: size.height * scale }}
      className="relative m-0 mx-auto shrink-0 overflow-hidden rounded-sm bg-white shadow-elev-1"
    >
      <canvas ref={canvasRef} aria-hidden="true" className="absolute inset-0 size-full" />
      <div ref={textRef} className="textLayer" />
    </figure>
  )
}
