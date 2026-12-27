import { FileText } from 'lucide-react'
import type { AnswerCitation } from './api'

type Props = { citation: AnswerCitation; marker: number; documentName: string }

/** Document, page, section and clause, and a two-line quote (UI_DESIGN.md 6). Opening it in the
 * viewer joins with the document viewer (1.18). */
export default function CitationCard({ citation, marker, documentName }: Props) {
  const { page, section, clause_id: clause, quote } = citation
  return (
    <li className="rounded-md border border-border bg-surface p-3">
      <p className="flex items-center gap-2 text-small font-medium">
        <span aria-hidden="true" className="inline-flex size-6 shrink-0 items-center justify-center rounded-full bg-primary-soft text-caption font-semibold text-primary">
          {marker}
        </span>
        <FileText size={16} aria-hidden="true" className="shrink-0 text-muted" />
        <span className="min-w-0 truncate">{documentName}</span>
      </p>
      <p className="mt-1 text-caption text-muted">
        <span className="tabular">Page {page}</span>
        {section ? <span> · {section}</span> : null}
        {clause ? <span> · Clause {clause}</span> : null}
      </p>
      <blockquote className="mt-2 line-clamp-2 border-l-2 border-primary pl-3 text-small">{quote}</blockquote>
    </li>
  )
}
