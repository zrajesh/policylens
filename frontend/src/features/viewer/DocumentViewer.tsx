import * as Dialog from '@radix-ui/react-dialog'
import { useQuery } from '@tanstack/react-query'
import { ChevronDown, ChevronLeft, ChevronRight, ChevronUp, ExternalLink, X, ZoomIn, ZoomOut } from 'lucide-react'
import { flushSync } from 'react-dom'
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { retryUnlessClientError } from '@/features/policy/api'
import { ApiError } from '@/lib/api'
import { fetchDocumentFile } from './api'
import { loadPdf, pageItems, type PDFDocumentProxy } from './pdf'
import PdfPage, { NO_HIGHLIGHTS, type PageHighlights } from './PdfPage'
import { findAll, findQuote, type ItemRange, type PageText } from './textMatch'
import type { ViewerRequest } from './ViewerProvider'
import { PageSkeleton } from './ViewerSkeleton'
import './viewer.css'

type Props = {
  request: ViewerRequest
  onIndexChange: (index: number) => void
  onClose: () => void
  layout: 'docked' | 'slide-over' | 'sheet'
}

const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3]
const PAGE_GAP = 16
// Pages this far outside the visible part (in viewport heights) are drawn ahead of time.
const DRAW_AHEAD = '150% 0px'

type Loaded = { pdf: PDFDocumentProxy; sizes: { width: number; height: number }[]; filename: string }

function useDocument(documentId: string) {
  return useQuery({
    queryKey: ['documents', documentId, 'viewer'] as const,
    queryFn: async ({ signal }): Promise<Loaded> => {
      const link = await fetchDocumentFile(documentId, signal)
      const pdf = await loadPdf(link.url, signal)
      const pages = await Promise.all(Array.from({ length: pdf.numPages }, (_, i) => pdf.getPage(i + 1)))
      const sizes = pages.map((page) => {
        const { width, height } = page.getViewport({ scale: 1 })
        return { width, height }
      })
      return { pdf, sizes, filename: link.filename }
    },
    retry: retryUnlessClientError,
    // The parsed document stays usable after its link expires; it is dropped a minute after closing.
    staleTime: Infinity,
    gcTime: 60_000,
  })
}

/** Where `element` starts inside the scrolling `container`, whatever sits above the container. */
function topIn(container: HTMLElement, element: HTMLElement): number {
  return element.getBoundingClientRect().top - container.getBoundingClientRect().top + container.scrollTop
}

const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches

/** Scrolls `container` so `target` sits a third of the way down, smoothly unless motion is reduced. */
function scrollToElement(container: HTMLElement, target: HTMLElement) {
  const box = container.getBoundingClientRect()
  const rect = target.getBoundingClientRect()
  const top = container.scrollTop + rect.top - box.top - container.clientHeight / 3
  const left = container.scrollLeft + rect.left - box.left - container.clientWidth / 2 + rect.width / 2
  container.scrollTo({ top: Math.max(0, top), left: Math.max(0, left), behavior: reducedMotion() ? 'auto' : 'smooth' })
}

/**
 * The document viewer (UI_DESIGN.md 5.7): pdf.js pages, drawn only near the visible part; the cited
 * quote highlighted on its page; a toolbar with page n of N, zoom, search, previous and next citation,
 * and the original file. Its data has loading, error with Retry, and data states.
 */
export default function DocumentViewer({ request, onIndexChange, onClose, layout }: Props) {
  const { citations, index } = request
  const citation = citations[index] ?? citations[0]
  const documentId = citation?.documentId ?? ''
  const loaded = useDocument(documentId)
  const Title = layout === 'docked' ? 'h2' : Dialog.Title
  const name = loaded.data?.filename ?? citation?.documentName ?? 'Policy document'

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex shrink-0 items-center gap-2 border-b border-border px-4 py-2">
        <Title className="min-w-0 flex-1 truncate text-body font-semibold">{name}</Title>
        <button type="button" onClick={onClose} aria-label="Close document" className="inline-flex size-11 shrink-0 items-center justify-center rounded-md hover:bg-primary-soft">
          <X size={20} aria-hidden="true" />
        </button>
      </div>
      {loaded.isPending ? <PageSkeleton /> : null}
      {loaded.isError ? <LoadError error={loaded.error} onRetry={() => void loaded.refetch()} retrying={loaded.isFetching} /> : null}
      {loaded.data && citation ? (
        <Pages key={documentId} loaded={loaded.data} documentId={documentId} citations={citations} index={index} onIndexChange={onIndexChange} />
      ) : null}
    </div>
  )
}

function LoadError({ error, onRetry, retrying }: { error: unknown; onRetry: () => void; retrying: boolean }) {
  const gone = error instanceof ApiError && error.status === 404
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-4 p-6 text-center">
      <p role="alert" className="max-w-sm text-body">
        {gone ? "This document isn't available. It may have been deleted." : "We couldn't open this document. Check your connection and try again."}
      </p>
      {gone ? null : (
        <button type="button" onClick={onRetry} disabled={retrying} className="min-h-11 rounded-md bg-primary px-4 font-medium text-on-primary disabled:opacity-60">
          Retry
        </button>
      )}
    </div>
  )
}

type PagesProps = {
  loaded: Loaded
  documentId: string
  citations: ViewerRequest['citations']
  index: number
  onIndexChange: (index: number) => void
}

function useTexts(pdf: PDFDocumentProxy) {
  const cache = useRef(new Map<number, Promise<string[]>>())
  return useCallback(
    (pages: number[]): Promise<PageText[]> =>
      Promise.all(
        pages.map(async (page) => {
          let items = cache.current.get(page)
          if (!items) {
            items = pageItems(pdf, page)
            cache.current.set(page, items)
          }
          return { page, items: await items }
        }),
      ),
    [pdf],
  )
}

type Target = { token: string; page: number; ranges: ItemRange[] | null }

/** Where the citation's quote is: on its page (running on to the next), else the nearest page that has it. */
async function locate(texts: (pages: number[]) => Promise<PageText[]>, total: number, page: number, quote: string): Promise<{ page: number; ranges: ItemRange[] | null }> {
  const cited = Math.min(Math.max(page, 1), total)
  const pairs = (p: number) => (p < total ? [p, p + 1] : [p])
  const found = findQuote(await texts(pairs(cited)), quote)
  if (found) return { page: cited, ranges: found }
  const all = await texts(Array.from({ length: total }, (_, i) => i + 1))
  const order = all.map(({ page: p }) => p).filter((p) => p !== cited).toSorted((a, b) => Math.abs(a - cited) - Math.abs(b - cited) || a - b)
  for (const p of order) {
    const ranges = findQuote(all.slice(p - 1, p + 1), quote)
    if (ranges) return { page: p, ranges }
  }
  return { page: cited, ranges: null }
}

function Pages({ loaded, documentId, citations, index, onIndexChange }: PagesProps) {
  const { pdf, sizes } = loaded
  const total = pdf.numPages
  const texts = useTexts(pdf)
  const scroller = useRef<HTMLElement>(null)
  const pageRefs = useRef(new Map<number, HTMLDivElement>())
  const citation = citations[index]
  const token = `${index}:${citation?.page}:${citation?.quote}`

  // Fit to width, then zoom.
  const [width, setWidth] = useState(0)
  const [zoom, setZoomLevel] = useState(2)
  // Zooming keeps the reading position: the page a third of the way down, and how far into it.
  useEffect(() => {
    const element = scroller.current
    if (!element) return undefined
    const observer = new ResizeObserver(([entry]) => setWidth(entry?.contentRect.width ?? 0))
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  const widest = Math.max(...sizes.map((size) => size.width), 1)
  const scale = (Math.max(width - PAGE_GAP * 2, 120) / widest) * (ZOOMS[zoom] ?? 1)


  // Which pages are near the visible part.
  const [near, setNear] = useState<Set<number>>(() => new Set())
  useEffect(() => {
    const root = scroller.current
    if (!root) return undefined
    const observer = new IntersectionObserver(
      (entries) =>
        setNear((was) => {
          const next = new Set(was)
          for (const entry of entries) {
            const number = Number((entry.target as HTMLElement).dataset.pageSlot)
            if (entry.isIntersecting) next.add(number)
            else next.delete(number)
          }
          return next
        }),
      { root, rootMargin: DRAW_AHEAD },
    )
    // The page slots are fixed for a document (this component is keyed by it), so this runs once.
    pageRefs.current.forEach((element) => observer.observe(element))
    return () => observer.disconnect()
  }, [])

  // The page in view, for "Page n of N".
  const [current, setCurrent] = useState(citation?.page ?? 1)
  const setZoom = (level: number) => {
    const root = scroller.current
    if (!root) {
      setZoomLevel(level)
      return
    }
    // The point to keep still: the highlighted quote when it is on screen, else a third of the way down.
    const box = root.getBoundingClientRect()
    const mark = root.querySelector<HTMLElement>('mark[data-citation-highlight]')
    const rect = mark?.getBoundingClientRect()
    const markShown = rect && rect.height > 0 && rect.top >= box.top && rect.bottom <= box.bottom
    const offset = markShown ? rect.top - box.top : root.clientHeight / 3
    const line = root.scrollTop + offset
    let page = 1
    pageRefs.current.forEach((element, number) => {
      if (topIn(root, element) <= line) page = Math.max(page, number)
    })
    const before = pageRefs.current.get(page)
    const fraction = before ? (line - topIn(root, before)) / Math.max(before.offsetHeight, 1) : 0
    // Lay the pages out at the new size now, then scroll back to the same place in the same page.
    flushSync(() => setZoomLevel(level))
    const after = pageRefs.current.get(page)
    if (after) root.scrollTo({ top: Math.max(0, topIn(root, after) + fraction * after.offsetHeight - offset) })
    setCurrent(page)
  }
  const frame = useRef(0)
  const updateCurrent = useCallback(() => {
    cancelAnimationFrame(frame.current)
    frame.current = requestAnimationFrame(() => {
      const root = scroller.current
      if (!root) return
      // The page a third of the way down; at the end of the document, where the last page can't scroll
      // up that far, two thirds of the way down.
      const atEnd = root.scrollTop + root.clientHeight >= root.scrollHeight - 2
      const line = root.scrollTop + (root.clientHeight * (atEnd ? 2 : 1)) / 3
      let seen = 1
      pageRefs.current.forEach((element, number) => {
        if (topIn(root, element) <= line) seen = Math.max(seen, number)
      })
      setCurrent(seen)
    })
  }, [])
  // After a jump (to a citation or a search match) the label names that page; it follows the scroll
  // position again once the person scrolls themselves.
  const userScrolling = useRef(false)
  const onScroll = () => {
    if (userScrolling.current) updateCurrent()
  }
  useEffect(() => {
    const root = scroller.current
    if (!root) return undefined
    const mine = () => {
      userScrolling.current = true
    }
    const kinds = ['wheel', 'touchmove', 'pointerdown', 'keydown'] as const
    kinds.forEach((kind) => root.addEventListener(kind, mine, { passive: true }))
    return () => kinds.forEach((kind) => root.removeEventListener(kind, mine))
  }, [])

  // The cited quote: find it, go to its page, and highlight it there.
  const [target, setTarget] = useState<Target | null>(null)
  const citedPage = citation?.page
  const quote = citation?.quote
  useEffect(() => {
    if (citedPage === undefined || quote === undefined) return undefined
    let live = true
    void locate(texts, total, citedPage, quote).then(({ page, ranges }) => {
      if (!live) return
      userScrolling.current = false
      setTarget({ token, page, ranges })
      setCurrent(page)
    })
    return () => {
      live = false
    }
  }, [citedPage, quote, texts, total, token])

  // Go to the cited page, and again whenever the layout changes (the first fit to width, a zoom) until
  // its highlight is on screen: a jump made before the pages had their real size would miss the page.
  const shown = useRef('')

  const scrollToPage = useCallback((page: number) => {
    userScrolling.current = false
    const element = pageRefs.current.get(page)
    const root = scroller.current
    if (element && root) root.scrollTo({ top: Math.max(0, topIn(root, element) - PAGE_GAP) })
  }, [])
  const goToPage = (page: number) => {
    scrollToPage(page)
    setCurrent(page)
  }
  // Scrolls to the start of the quote once its mark is on the cited page (a quote running on to the next
  // page has marks there too; only its start counts). True once done for this citation.
  const settle = useCallback((): boolean => {
    const root = scroller.current
    if (!root || !target || target.token !== token) return false
    if (shown.current === token) return true
    const mark = root.querySelector<HTMLElement>(`[data-page-number="${target.page}"] mark[data-citation-highlight]`)
    if (!mark || mark.getBoundingClientRect().height === 0) return false
    shown.current = token
    scrollToElement(root, mark)
    return true
  }, [target, token])

  useEffect(() => {
    if (!target || target.token !== token || width === 0 || shown.current === target.token) return undefined
    // Without a highlight to wait for, one jump at the final size is all there is to do.
    if (target.ranges === null) {
      scrollToPage(target.page)
      shown.current = target.token
      return undefined
    }
    if (settle()) return undefined
    scrollToPage(target.page)
    // Until the highlight is on screen, keep the view at the cited page: a layout change or focus moving
    // while the viewer opens can leave it elsewhere, and the page would never be drawn.
    const started = Date.now()
    const check = window.setInterval(() => {
      const root = scroller.current
      const element = pageRefs.current.get(target.page)
      if (settle() || userScrolling.current || Date.now() - started > 5000 || !root || !element) {
        window.clearInterval(check)
        return
      }
      const wanted = Math.max(0, Math.min(topIn(root, element) - PAGE_GAP, root.scrollHeight - root.clientHeight))
      if (Math.abs(root.scrollTop - wanted) > root.clientHeight) scrollToPage(target.page)
    }, 150)
    return () => window.clearInterval(check)
  }, [target, token, width, scrollToPage, settle])

  // A page reports its highlight as soon as it is painted, so the viewer needn't wait for the next check.
  const onCitationShown = useCallback((_mark: HTMLElement, shownToken: string): boolean => shownToken === token && settle(), [token, settle])

  // Search within the document.
  const [term, setTerm] = useState('')
  const [matches, setMatches] = useState<ItemRange[][] | null>(null)
  const [activeMatch, setActiveMatch] = useState(0)
  const runSearch = async (event: FormEvent) => {
    event.preventDefault()
    if (matches && matches.length > 0) {
      setActiveMatch((activeMatch + 1) % matches.length)
      return
    }
    const all = await texts(Array.from({ length: total }, (_, i) => i + 1))
    const found = findAll(all, term)
    setMatches(term.trim() ? found : null)
    setActiveMatch(0)
    const first = found[0]?.[0]
    if (first) goToPage(first.page)
  }
  const stepMatch = (by: number) => {
    if (!matches || matches.length === 0) return
    const next = (activeMatch + by + matches.length) % matches.length
    setActiveMatch(next)
    const page = matches[next]?.[0]?.page
    if (page) goToPage(page)
  }
  const onSearchShown = useCallback((mark: HTMLElement) => {
    if (scroller.current) scrollToElement(scroller.current, mark)
  }, [])

  // Highlights, page by page (stable objects, so a page repaints only when its own change).
  const highlights = useMemo(() => {
    const byPage = new Map<number, PageHighlights>()
    const get = (page: number) => {
      let found = byPage.get(page)
      if (!found) {
        found = { citation: [], search: [], activeSearch: -1 }
        byPage.set(page, found)
      }
      return found
    }
    if (target?.token === token) target.ranges?.forEach((range) => get(range.page).citation.push(range))
    matches?.forEach((ranges, i) => {
      const page = ranges[0]?.page
      if (page === undefined) return
      const entry = get(page)
      if (i === activeMatch) entry.activeSearch = entry.search.length
      entry.search.push(ranges)
    })
    return byPage
  }, [target, token, matches, activeMatch])

  const [openError, setOpenError] = useState(false)
  const openOriginal = async () => {
    setOpenError(false)
    try {
      // A fresh link each time: the one the viewer loaded from may have expired.
      const link = await fetchDocumentFile(documentId)
      const tab = window.open(new URL(link.url, window.location.href).href, '_blank')
      if (!tab) throw new Error('blocked')
      tab.opener = null
    } catch {
      setOpenError(true)
    }
  }

  const button = 'inline-flex size-11 shrink-0 items-center justify-center rounded-md hover:bg-primary-soft disabled:opacity-40 disabled:hover:bg-transparent'
  const notFound = target?.token === token && target.ranges === null

  return (
    <>
      <div className="flex shrink-0 flex-wrap items-center gap-x-1 gap-y-1 border-b border-border px-2 py-1">
        {citations.length > 1 ? (
          <div className="flex items-center">
            <button type="button" className={button} aria-label="Previous citation" disabled={index === 0} onClick={() => onIndexChange(index - 1)}>
              <ChevronLeft size={20} aria-hidden="true" />
            </button>
            <span className="tabular px-1 text-caption text-muted">
              Citation {index + 1} of {citations.length}
            </span>
            <button type="button" className={button} aria-label="Next citation" disabled={index >= citations.length - 1} onClick={() => onIndexChange(index + 1)}>
              <ChevronRight size={20} aria-hidden="true" />
            </button>
          </div>
        ) : null}
        <p className="tabular px-2 text-small">
          Page {current} of {total}
        </p>
        <div className="ml-auto flex items-center">
          <button type="button" className={button} aria-label="Zoom out" disabled={zoom === 0} onClick={() => setZoom(zoom - 1)}>
            <ZoomOut size={20} aria-hidden="true" />
          </button>
          <span className="tabular w-12 text-center text-caption text-muted">{Math.round((ZOOMS[zoom] ?? 1) * 100)}%</span>
          <button type="button" className={button} aria-label="Zoom in" disabled={zoom === ZOOMS.length - 1} onClick={() => setZoom(zoom + 1)}>
            <ZoomIn size={20} aria-hidden="true" />
          </button>
          <button type="button" className={button} aria-label="Open original" onClick={() => void openOriginal()}>
            <ExternalLink size={20} aria-hidden="true" />
          </button>
        </div>
        <search className="w-full">
        <form onSubmit={(event) => void runSearch(event)} className="flex w-full items-center gap-1 pb-1">
          <input
            type="search"
            aria-label="Search in document"
            placeholder="Search in document"
            value={term}
            onChange={(event) => {
              setTerm(event.target.value)
              setMatches(null)
            }}
            className="min-h-11 min-w-0 flex-1 rounded-md border border-border bg-bg px-3 text-small"
          />
          {matches ? (
            <>
              <output className="tabular px-1 text-caption text-muted">
                {matches.length === 0 ? 'No matches' : `${activeMatch + 1} of ${matches.length} matches`}
              </output>
              <button type="button" className={button} aria-label="Previous match" disabled={matches.length === 0} onClick={() => stepMatch(-1)}>
                <ChevronUp size={20} aria-hidden="true" />
              </button>
              <button type="button" className={button} aria-label="Next match" disabled={matches.length === 0} onClick={() => stepMatch(1)}>
                <ChevronDown size={20} aria-hidden="true" />
              </button>
            </>
          ) : null}
        </form>
        </search>
      </div>
      {notFound ? (
        <output className="block shrink-0 bg-primary-soft px-4 py-2 text-small">
          We couldn't find the quoted words on page {target.page}. They may be laid out differently in the file.
        </output>
      ) : null}
      {openError ? (
        <p role="alert" className="shrink-0 px-4 py-2 text-small text-not-covered">
          We couldn't open the original file. Allow pop-ups for this site, or try again.
        </p>
      ) : null}
      <section
        ref={scroller}
        onScroll={onScroll}
        aria-label="Document pages"
        // Focusable, so the pages scroll with the keyboard too (axe: scrollable-region-focusable).
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- a scrolling region needs keyboard access
        tabIndex={0}
        className="viewer-scroll min-h-0 flex-1 overflow-auto bg-bg [scrollbar-gutter:stable] focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-primary"
        style={{ padding: PAGE_GAP }}
      >
        <div className="flex w-max min-w-full flex-col items-center" style={{ gap: PAGE_GAP }}>
          {sizes.map((size, i) => {
            const number = i + 1
            return (
              <div
                key={number}
                data-page-slot={number}
                ref={(element) => {
                  if (element) pageRefs.current.set(number, element)
                  else pageRefs.current.delete(number)
                }}
              >
                <PdfPage
                  pdf={pdf}
                  number={number}
                  total={total}
                  size={size}
                  scale={scale}
                  near={width > 0 && near.has(number)}
                  highlights={highlights.get(number) ?? NO_HIGHLIGHTS}
                  citationToken={token}
                  onCitationShown={onCitationShown}
                  onSearchShown={onSearchShown}
                />
              </div>
            )
          })}
        </div>
      </section>
    </>
  )
}
