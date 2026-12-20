// Network-level fakes of /api/v1, shared by tests. Synthetic data only.
import { http, HttpResponse } from 'msw'

export const EVENT_ID = '01JTESTEVENT0001'

export const sampleAnswer = {
  answer: 'Cataract surgery is covered up to ₹40,000 per eye after a 2-year waiting period.',
  sources: ['sample-policy.pdf'],
  num_contexts: 3,
}

export const handlers = [
  http.post('/api/v1/upload', () => HttpResponse.json({ event_id: EVENT_ID }, { status: 202 })),
  http.post('/api/v1/query', () => HttpResponse.json({ event_id: EVENT_ID }, { status: 202 })),
  http.get('/api/v1/runs/:id', () => HttpResponse.json({ status: 'Completed', output: sampleAnswer })),
]

export function errorEnvelope(status: number, code: string, message: string) {
  return HttpResponse.json({ error: { code, message, request_id: 'req-test-1' } }, { status })
}
