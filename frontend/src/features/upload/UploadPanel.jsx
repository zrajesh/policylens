import { useState } from 'react'
import { uploadPdf, waitForRun } from '../../lib/api'

export default function UploadPanel() {
  const [file, setFile] = useState(null)
  const [status, setStatus] = useState('idle')
  const [message, setMessage] = useState('')

  async function handleSubmit(e) {
    e.preventDefault()
    if (!file) return
    setStatus('loading')
    setMessage('Uploading and ingesting…')
    try {
      const { event_id: eventId } = await uploadPdf(file)
      const output = await waitForRun(eventId)
      const { ingested = 0 } = output ?? {}
      setStatus('success')
      setMessage(`Ingested ${ingested} chunks from ${file.name}`)
    } catch (err) {
      setStatus('error')
      setMessage(err.message)
    }
  }

  const busy = status === 'loading'

  return (
    <section className="card">
      <h2>1. Upload a PDF</h2>
      <form onSubmit={handleSubmit} className="row">
        <input
          type="file"
          accept="application/pdf"
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          disabled={busy}
        />
        <button type="submit" disabled={!file || busy}>
          {busy ? 'Ingesting…' : 'Ingest'}
        </button>
      </form>
      {status !== 'idle' && (
        <p className={`status status-${status}`} role="status">
          {message}
          {status === 'error' && (
            <button type="button" className="link" onClick={handleSubmit}>
              Retry
            </button>
          )}
        </p>
      )}
    </section>
  )
}
