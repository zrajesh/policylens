const POLL_INTERVAL_MS = 1000
const POLL_TIMEOUT_MS = 180_000
const DONE = new Set(['Completed', 'Succeeded'])
const FAILED = new Set(['Failed', 'Cancelled'])

async function request(path, options) {
  const res = await fetch(path, options)
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    const { detail = `Request failed (${res.status})` } = body
    throw new Error(typeof detail === 'string' ? detail : 'Request failed')
  }
  return res.json()
}

export function uploadPdf(file) {
  const form = new FormData()
  form.append('file', file)
  return request('/api/v1/upload', { method: 'POST', body: form })
}

export function askQuestion(question, topK) {
  return request('/api/v1/query', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, top_k: topK }),
  })
}

export async function waitForRun(eventId, { signal } = {}) {
  const started = Date.now()
  while (Date.now() - started < POLL_TIMEOUT_MS) {
    if (signal?.aborted) throw new Error('Cancelled')
    const { status = 'Unknown', output = null } = await request(`/api/v1/runs/${eventId}`, { signal })
    if (DONE.has(status)) return output
    if (FAILED.has(status)) {
      const { message = `Run ${status.toLowerCase()}` } = output ?? {}
      throw new Error(message)
    }
    await new Promise((resolve) => setTimeout(resolve, POLL_INTERVAL_MS))
  }
  throw new Error('Timed out waiting for the result')
}
