import { FileSignature, Hourglass, IndianRupee, Info, Percent, type LucideIcon } from 'lucide-react'
import type { Condition, ConditionType } from './api'

// UI_DESIGN.md 5.6: waiting period ⏳, sub-limit ₹, co-pay %, pre-auth 📝.
const ICONS: Record<ConditionType, { Icon: LucideIcon; name: string }> = {
  waiting_period: { Icon: Hourglass, name: 'Waiting period' },
  sub_limit: { Icon: IndianRupee, name: 'Sub-limit' },
  co_pay: { Icon: Percent, name: 'Co-pay' },
  pre_auth: { Icon: FileSignature, name: 'Pre-authorisation' },
  other: { Icon: Info, name: 'Condition' },
}

export default function Conditions({ conditions }: { conditions: Condition[] }) {
  if (conditions.length === 0) return null
  return (
    <div className="mt-4">
      <h3 className="text-small font-semibold text-muted">Conditions and limits</h3>
      <ul aria-label="Conditions and limits" className="mt-2 flex flex-col gap-2">
        {conditions.map(({ type, text }, index) => {
          const { Icon, name } = ICONS[type] ?? ICONS.other
          return (
            // oxlint-disable-next-line react/no-array-index-key -- conditions have no id and never reorder
            <li key={index} className="flex items-start gap-2 text-small">
              <Icon size={18} aria-hidden="true" className="mt-0.5 shrink-0 text-muted" />
              <span>
                <span className="sr-only">{name}: </span>
                {text}
              </span>
            </li>
          )
        })}
      </ul>
    </div>
  )
}
