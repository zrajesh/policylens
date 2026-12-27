import DocumentRow from './DocumentRow'
import type { PolicyGroup } from './status'

function initials(name: string): string {
  const letters = name
    .split(/[\s_-]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((word) => word[0]?.toUpperCase() ?? '')
  return letters.join('') || 'P'
}

export default function PolicyCard({ group }: { group: PolicyGroup }) {
  const { policyId, name, documents } = group
  const headingId = `policy-${policyId}`
  return (
    <li aria-labelledby={headingId} className="flex gap-4 rounded-lg border border-border bg-surface p-4 shadow-elev-1">
      <span aria-hidden="true" className="flex size-10 shrink-0 items-center justify-center rounded-md bg-primary text-small font-semibold text-on-primary">
        {initials(name)}
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-3">
        <h3 id={headingId} className="break-words text-body font-semibold">
          {name}
        </h3>
        {documents.map((document) => (
          <DocumentRow key={document.id} document={document} />
        ))}
      </div>
    </li>
  )
}
