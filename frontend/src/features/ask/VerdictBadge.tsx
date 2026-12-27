import { CircleCheck, CircleHelp, CircleMinus, CircleX, Contrast, type LucideIcon } from 'lucide-react'
import type { Verdict } from './api'

type Look = { label: string; Icon: LucideIcon; tone: string }

// UI_DESIGN.md 3.1: every verdict is a colour, an icon and a label together, never colour alone.
export const VERDICTS: Record<Verdict, Look> = {
  covered: { label: 'Covered', Icon: CircleCheck, tone: 'text-covered border-covered' },
  partially_covered: { label: 'Partially covered', Icon: Contrast, tone: 'text-partial border-partial' },
  not_covered: { label: 'Not covered', Icon: CircleX, tone: 'text-not-covered border-not-covered' },
  unclear: { label: 'Unclear: check with insurer', Icon: CircleHelp, tone: 'text-unclear border-unclear' },
  not_applicable: { label: 'No verdict', Icon: CircleMinus, tone: 'text-unclear border-unclear' },
}

export function verdictLabel(verdict: Verdict): string {
  const { label } = VERDICTS[verdict] ?? VERDICTS.unclear
  return label
}

export default function VerdictBadge({ verdict }: { verdict: Verdict }) {
  const { label, Icon, tone } = VERDICTS[verdict] ?? VERDICTS.unclear
  return (
    <p data-verdict={verdict} className={`verdict-reveal inline-flex items-center gap-2 rounded-full border bg-surface px-3 py-1 font-semibold ${tone}`}>
      <Icon size={20} aria-hidden="true" className="shrink-0" />
      <span>{label}</span>
    </p>
  )
}
