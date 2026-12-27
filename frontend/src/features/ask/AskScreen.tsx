import { useSearch } from '@tanstack/react-router'
import { Info } from 'lucide-react'
import Page from '@/features/shell/Page'
import AskPanel from './AskPanel'

export const DISCLAIMER = 'Informational only. Confirm with your insurer before treatment.'

/** The persistent, unobtrusive notice of PRD F6: it sticks under the top bar, so it stays in view
 * however far the conversation scrolls. */
function Disclaimer() {
  return (
    <aside
      role="note"
      aria-label="Disclaimer"
      className="sticky top-[calc(4rem+1px)] z-20 -mx-4 flex items-center gap-2 border-b border-border bg-bg/95 px-4 py-2 text-small text-muted backdrop-blur sm:-mx-6 sm:px-6 lg:-mx-8 lg:px-8"
    >
      <Info size={16} aria-hidden="true" className="shrink-0" />
      <span>{DISCLAIMER}</span>
    </aside>
  )
}

/** /ask (loaded on demand). A question from the Home Ask bar arrives as ?q= and is filled in. */
export default function AskScreen() {
  const { q = '' } = useSearch({ strict: false }) as { q?: string }
  return (
    <>
      <Disclaimer />
      <div className="mt-4">
        <Page title="Ask about your policy" description="Ask in plain words. Every answer shows the clause it comes from.">
          <AskPanel initialQuestion={q} />
        </Page>
      </div>
    </>
  )
}
