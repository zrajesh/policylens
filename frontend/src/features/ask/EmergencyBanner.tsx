import { Phone, Siren } from 'lucide-react'

/** Pinned above the conversation (UI_DESIGN.md 5.6): nothing else shows until it is dismissed. */
export default function EmergencyBanner({ summary, onDismiss }: { summary: string; onDismiss: () => void }) {
  return (
    <div role="alert" className="rounded-lg bg-emergency p-5 text-white shadow-elev-2">
      <p className="flex items-start gap-3 text-h3 font-semibold">
        <Siren size={24} aria-hidden="true" className="mt-0.5 shrink-0" />
        <span className="whitespace-pre-line">{summary}</span>
      </p>
      <div className="mt-4 flex flex-wrap gap-3">
        <a href="tel:112" className="inline-flex min-h-11 items-center gap-2 rounded-md bg-white px-4 font-semibold text-emergency">
          <Phone size={18} aria-hidden="true" />
          Call 112
        </a>
        {summary.includes('14416') ? (
          <a href="tel:14416" aria-label="Call Tele-MANAS 14416" className="inline-flex min-h-11 items-center gap-2 rounded-md border border-white px-4 font-semibold text-white">
            <Phone size={18} aria-hidden="true" />
            Tele-MANAS 14416
          </a>
        ) : null}
        <button type="button" onClick={onDismiss} className="inline-flex min-h-11 items-center rounded-md border border-white px-4 font-medium text-white">
          Dismiss
        </button>
      </div>
    </div>
  )
}
