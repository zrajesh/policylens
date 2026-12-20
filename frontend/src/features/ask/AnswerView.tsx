import type { Answer } from './useAsk'

type Props = { answer: Answer; stale: boolean }

export default function AnswerView({ answer, stale }: Props) {
  const { answer: text, sources, numContexts } = answer
  if (!text) {
    return (
      <p className="rounded-md border border-dashed border-border p-4 text-center text-muted">
        I couldn&apos;t find an answer. Add your policy PDF first, then ask again.
      </p>
    )
  }
  return (
    <div aria-busy={stale} className={stale ? 'opacity-60 transition-opacity duration-(--motion-quick)' : undefined}>
      <h3 className="text-h3 font-semibold">Answer</h3>
      <p className="mt-1 whitespace-pre-line">{text}</p>
      <h3 className="mt-4 text-h3 font-semibold">Sources</h3>
      {sources.length > 0 ? (
        <ul className="mt-1 list-disc pl-5">
          {sources.map((source) => (
            <li key={source}>{source}</li>
          ))}
        </ul>
      ) : (
        <p className="mt-1 text-muted">No matching clauses.</p>
      )}
      <p className="mt-3 text-small text-muted">
        Based on <span className="tabular">{numContexts}</span> passages from your policy.
      </p>
    </div>
  )
}
