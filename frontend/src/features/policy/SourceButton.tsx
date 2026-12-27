import * as Popover from '@radix-ui/react-popover'
import { FileText } from 'lucide-react'
import { useRef } from 'react'
import { useOptionalDocumentViewer } from '@/features/viewer/ViewerProvider'
import type { Citation } from './api'

/** The small "source" link of a key number or heads-up: the clause it was read from, quoted word for
 * word with its page, section and clause, and a way to open the document viewer (1.18) at it. */
export default function SourceButton({ label, citation }: { label: string; citation: Citation }) {
  const { page, section, clause_id: clauseId, quote, document_id: documentId } = citation
  const viewer = useOptionalDocumentViewer()
  const trigger = useRef<HTMLButtonElement>(null)
  const name = `Source for ${label}`
  const where = [`Page ${page}`, section, clauseId ? `Clause ${clauseId}` : null].filter(Boolean).join(' · ')
  return (
    <Popover.Root>
      <Popover.Trigger
        ref={trigger}
        aria-label={name}
        className="inline-flex min-h-11 min-w-11 items-center gap-1 rounded-sm px-1 text-caption font-medium text-primary hover:underline"
      >
        <FileText size={14} aria-hidden="true" />
        <span aria-hidden="true">Source</span>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          aria-label={name}
          align="start"
          sideOffset={4}
          collisionPadding={16}
          className="z-50 w-[min(22rem,calc(100vw-2rem))] rounded-lg border border-border bg-surface-raised p-4 shadow-elev-2 data-[state=open]:animate-[fade-in_var(--motion-quick)_var(--ease-standard)]"
        >
          <p className="text-caption text-muted">{where}</p>
          <blockquote className="mt-2 border-l-2 border-primary pl-3 text-small">“{quote}”</blockquote>
          {viewer && documentId ? (
            <Popover.Close
              onClick={() => viewer.open({ citations: [{ documentId, page, quote }], index: 0 }, trigger.current)}
              className="mt-3 inline-flex min-h-11 items-center gap-2 rounded-md border border-border px-3 text-small font-medium text-primary hover:bg-primary-soft"
            >
              <FileText size={16} aria-hidden="true" />
              Open in document
            </Popover.Close>
          ) : null}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}
