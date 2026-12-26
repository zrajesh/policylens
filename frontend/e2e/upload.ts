// Direct upload (1.9) through the API, as the app does it: add a policy, declare the file, PUT it to the
// signed storage link, complete. Returns complete's response. Synthetic data only.
import { createHash } from 'node:crypto'
import type { APIRequestContext, APIResponse } from '@playwright/test'

const CSRF = { 'X-Requested-With': 'policylens' }

export async function uploadPolicy(request: APIRequestContext, name: string, content: Buffer): Promise<APIResponse> {
  const made = await request.post('/api/v1/policies', { headers: CSRF, data: { name: name.replace(/\.pdf$/, '') } })
  const { id } = (await made.json()) as { id: string }
  const started = await request.post(`/api/v1/policies/${id}/documents`, {
    headers: CSRF,
    data: {
      filename: name,
      size_bytes: content.length,
      sha256: createHash('sha256').update(content).digest('hex'),
      content_type: 'application/pdf',
    },
  })
  const ticket = (await started.json()) as { document_id: string; upload: { url: string; headers: Record<string, string> } }
  const stored = await request.put(ticket.upload.url, { headers: ticket.upload.headers, data: content })
  if (!stored.ok()) throw new Error(`storage refused the upload: ${stored.status()}`)
  return request.post(`/api/v1/documents/${ticket.document_id}/complete`, { headers: CSRF })
}
