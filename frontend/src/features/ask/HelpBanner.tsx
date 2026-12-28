import { Phone } from 'lucide-react'

/**
 * Beside an answer whose question had health-risk or self-harm wording (1.19, owner decision
 * 2026-12-28). Deliberately conservative: it may show when no one is at risk, so it offers help
 * without saying anyone is.
 */
export default function HelpBanner() {
  return (
    <aside role="note" aria-label="Get help now" className="mt-3 rounded-md bg-emergency p-4 text-white">
      <p className="font-semibold">If someone's health is at risk, or you might hurt yourself, get help now.</p>
      <p className="mt-1 text-small">Call 112 for an emergency. Tele-MANAS (14416) is free and open at any time if you want to talk to someone.</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <a href="tel:112" className="inline-flex min-h-11 items-center gap-2 rounded-md bg-white px-4 font-semibold text-emergency">
          <Phone size={18} aria-hidden="true" />
          Call 112
        </a>
        <a href="tel:14416" aria-label="Call Tele-MANAS 14416" className="inline-flex min-h-11 items-center gap-2 rounded-md border border-white px-4 font-semibold text-white">
          <Phone size={18} aria-hidden="true" />
          Tele-MANAS 14416
        </a>
      </div>
    </aside>
  )
}
