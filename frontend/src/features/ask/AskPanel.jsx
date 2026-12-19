import { useState } from 'react'
import { askQuestion, waitForRun } from '../../lib/api'

export default function AskPanel() {
  const [question, setQuestion] = useState('')
  const [topK, setTopK] = useState(5)
  const [status, setStatus] = useState('idle')
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')

  async function handleSubmit(e) {
    e?.preventDefault()
    const trimmed = question.trim()
    if (!trimmed) return
    setStatus('loading')
    setError('')
    try {
      const { event_id: eventId } = await askQuestion(trimmed, topK)
      const output = await waitForRun(eventId)
      setResult(output)
      setStatus('success')
    } catch (err) {
      setError(err.message)
      setStatus('error')
    }
  }

  const busy = status === 'loading'
  const { answer = '', sources = [], num_contexts: numContexts = 0 } = result ?? {}

  return (
    <section className="card">
      <h2>2. Ask a question</h2>
      <form onSubmit={handleSubmit} className="stack">
        <textarea
          rows={3}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="What is this document about?"
          maxLength={2000}
        />
        <div className="row">
          <label>
            Chunks to retrieve
            <input
              type="number"
              min={1}
              max={20}
              value={topK}
              onChange={(e) => setTopK(Number(e.target.value))}
            />
          </label>
          <button type="submit" disabled={!question.trim() || busy}>
            {busy ? 'Thinking…' : 'Ask'}
          </button>
        </div>
      </form>

      {status === 'error' && (
        <p className="status status-error" role="alert">
          {error}
          <button type="button" className="link" onClick={handleSubmit}>
            Retry
          </button>
        </p>
      )}

      {result && (
        <div className={`answer ${busy ? 'stale' : ''}`} aria-busy={busy}>
          {answer ? (
            <>
              <h3>Answer</h3>
              <p>{answer}</p>
              <h3>Sources</h3>
              {sources.length > 0 ? (
                <ul>
                  {sources.map((source) => (
                    <li key={source}>{source}</li>
                  ))}
                </ul>
              ) : (
                <p className="muted">No sources matched.</p>
              )}
              <p className="muted">Based on {numContexts} retrieved chunks.</p>
            </>
          ) : (
            <p className="empty">No answer came back. Try uploading a document first.</p>
          )}
        </div>
      )}
      {busy && !result && <p className="status status-loading">Searching your documents…</p>}
    </section>
  )
}
