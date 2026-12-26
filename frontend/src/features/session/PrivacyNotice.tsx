import { useId } from 'react'

/** The plain promise about anonymous data (feature 1.0), shown on Home, Privacy and Settings. */
export default function PrivacyNotice() {
  const headingId = useId()
  return (
    <section aria-labelledby={headingId} className="rounded-lg border border-border bg-surface p-5 shadow-elev-1">
      <h2 id={headingId} className="text-h3 font-semibold">
        Your privacy
      </h2>
      <ul className="mt-2 flex list-disc flex-col gap-1 pl-5">
        <li>No account needed.</li>
        <li>Your files are deleted after 7 days.</li>
        <li>Your data is private to this browser. Clearing cookies or using another browser starts fresh.</li>
      </ul>
    </section>
  )
}
