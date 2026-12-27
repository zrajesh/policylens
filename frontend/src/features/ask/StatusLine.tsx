import type { Stage } from './answerStream'

function list(sections: string[]): string {
  if (sections.length <= 1) return sections.join('')
  return `${sections.slice(0, -1).join(', ')} and ${sections.at(-1)}`
}

/** What the pipeline is doing now (UI_DESIGN.md 5.6), shown until the first words arrive. */
export function statusText(stage: Stage | null, sections: string[]): string {
  switch (stage) {
    case 'rewriting':
      return 'Understanding your follow-up…'
    case 'searching':
      return 'Searching your policy…'
    case 'writing':
      return sections.length > 0 ? `Reading your ${list(sections)}…` : 'Writing your answer…'
    case 'verifying':
      return 'Checking the clauses…'
    default:
      return 'Checking your question…'
  }
}

export default function StatusLine({ stage, sections }: { stage: Stage | null; sections: string[] }) {
  const text = statusText(stage, sections)
  return (
    <p key={text} className="status-fade flex items-center gap-2 text-small text-muted">
      <span aria-hidden="true" className="size-2 animate-pulse rounded-full bg-primary motion-reduce:animate-none" />
      {text}
    </p>
  )
}
