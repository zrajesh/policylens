import { FileText } from 'lucide-react'
import type { AnswerCitation } from './api'

type Props = {
  citation: AnswerCitation
  marker: number
  documentName: string
  // Opens the citation in the document viewer (1.18); without it the card is plain text.
  onOpen?: (opener: HTMLElement) => void
}

/** Document, page, section and clause, and a two-line quote (UI_DESIGN.md 6). Choosing it opens the
 * document viewer at the quote. */
export default function CitationCard({ citation, marker, documentName, onOpen }: Props) {
  const { page, section, clause_id: clause, quote } = citation
  const body = (
    <>
      <span className="flex items-center gap-2 text-small font-medium">
        <span aria-hidden="true" className="inline-flex size-6 shrink-0 items-center justify-center rounded-full bg-primary-soft text-caption font-semibold text-primary">
          {marker}
        </span>
        <FileText size={16} aria-hidden="true" className="shrink-0 text-muted" />
        <span className="min-w-0 truncate">{documentName}</span>
      </span>{' '}
      <span className="mt-1 block text-caption text-muted">
        <span className="tabular">Page {page}</span>
        {section ? <span> · {section}</span> : null}
        {clause ? <span> · Clause {clause}</span> : null}
      </span>{' '}
      <span className="mt-2 line-clamp-2 block border-l-2 border-primary pl-3 text-small">{quote}</span>
    </>
  )
  if (!onOpen) return <li className="rounded-md border border-border bg-surface p-3">{body}</li>
  return (
    <li>
      <button
        type="button"
        onClick={(event) => onOpen(event.currentTarget)}
        className="block w-full rounded-md border border-border bg-surface p-3 text-left transition-colors duration-(--motion-quick) hover:border-primary hover:bg-primary-soft/40"
      >
        <span className="sr-only">Open citation {marker} in the document: </span>
        {body}
      </button>
    </li>
  )
}
