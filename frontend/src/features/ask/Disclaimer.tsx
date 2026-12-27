import { Info } from 'lucide-react'

export const DISCLAIMER = 'Informational only. Confirm with your insurer before treatment.'

/** The persistent, unobtrusive notice of PRD F6: it sticks under the top bar, so it stays in view
 * however far the conversation scrolls. */
export default function Disclaimer() {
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
