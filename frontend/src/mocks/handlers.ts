// Network-level fakes of /api/v1, shared by tests. Synthetic data only.
import { http, HttpResponse } from 'msw'

export const EVENT_ID = '01JTESTEVENT0001'

export const sampleAnswer = {
  answer: 'Cataract surgery is covered up to ₹40,000 per eye after a 2-year waiting period.',
  sources: ['sample-policy.pdf'],
  num_contexts: 3,
}

export const sampleSession = {
  expires_at: '2027-01-02T10:00:00+00:00',
  retention_days: 7,
  policy_count: 0,
  policy_limit: 3,
}

export const handlers = [
  http.post('/api/v1/session', () => HttpResponse.json(sampleSession, { status: 201 })),
  http.get('/api/v1/session', () => HttpResponse.json(sampleSession)),
  http.delete('/api/v1/session', () => new HttpResponse(null, { status: 204 })),
  http.post('/api/v1/upload', () =>
    HttpResponse.json({ event_id: EVENT_ID, policy_id: 'policy-1', document_id: 'document-1' }, { status: 202 }),
  ),
  http.post('/api/v1/query', () => HttpResponse.json({ event_id: EVENT_ID }, { status: 202 })),
  http.get('/api/v1/runs/:id', () => HttpResponse.json({ status: 'Completed', output: sampleAnswer })),
]

export function errorEnvelope(status: number, code: string, message: string) {
  return HttpResponse.json({ error: { code, message, request_id: 'req-test-1' } }, { status })
}
