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

export const samplePolicy = {
  id: 'policy-1',
  name: 'sample-policy',
  status: 'processing',
  insurer: null,
  plan_name: null,
  created_at: '2026-12-26T10:00:00+00:00',
  updated_at: '2026-12-26T10:00:00+00:00',
}

export const sampleTicket = {
  document_id: 'document-1',
  policy_id: 'policy-1',
  status: 'awaiting_upload',
  upload: {
    url: '/_sim/storage/documents/abc.pdf?method=PUT&expires=1798000000&sig=test',
    method: 'PUT',
    headers: { 'Content-Type': 'application/pdf' },
    expires_at: '2099-01-01T00:10:00+00:00',
  },
}

export const handlers = [
  http.post('/api/v1/session', () => HttpResponse.json(sampleSession, { status: 201 })),
  http.get('/api/v1/session', () => HttpResponse.json(sampleSession)),
  http.delete('/api/v1/session', () => new HttpResponse(null, { status: 204 })),
  // Direct upload (1.9): add a policy, declare the file, PUT it to storage, complete.
  http.post('/api/v1/policies', () => HttpResponse.json(samplePolicy, { status: 201 })),
  http.patch('/api/v1/policies/:id', ({ params }) => HttpResponse.json({ ...samplePolicy, id: String(params.id) })),
  http.delete('/api/v1/policies/:id', () => new HttpResponse(null, { status: 204 })),
  http.post('/api/v1/policies/:id/documents', () => HttpResponse.json(sampleTicket, { status: 201 })),
  http.put('/_sim/storage/*', () => new HttpResponse(null, { status: 200 })),
  http.post('/api/v1/documents/:id/complete', () =>
    HttpResponse.json({ event_id: EVENT_ID, policy_id: 'policy-1', document_id: 'document-1' }, { status: 202 }),
  ),
  http.post('/api/v1/query', () => HttpResponse.json({ event_id: EVENT_ID }, { status: 202 })),
  http.get('/api/v1/runs/:id', () => HttpResponse.json({ status: 'Completed', output: sampleAnswer })),
]

export function errorEnvelope(status: number, code: string, message: string) {
  return HttpResponse.json({ error: { code, message, request_id: 'req-test-1' } }, { status })
}
