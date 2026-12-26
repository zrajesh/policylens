import { ApiError, request } from '@/lib/api'
import type { UploadAccepted } from '@/lib/runs'

export type IngestOutput = { ingested?: number }

type Policy = { id: string }
type UploadTicket = {
  document_id: string
  policy_id: string
  upload: { url: string; method: string; headers: Record<string, string>; expires_at: string }
}

const NAME_MAX = 120
const PUT_FAILED = "We couldn't upload the file. Check your connection and try again."

export async function sha256Hex(file: Blob): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', await file.arrayBuffer())
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
}

function policyName(file: File): string {
  const name = file.name.replace(/\.pdf$/i, '').trim()
  return (name || 'Untitled policy').slice(0, NAME_MAX)
}

function contentType(file: File): string {
  if (file.type) return file.type
  return /\.pdf$/i.test(file.name) ? 'application/pdf' : 'application/octet-stream'
}

// The file goes straight to storage on the signed link: no cookie, no API headers, only the signed ones.
async function putToStorage(ticket: UploadTicket, file: File): Promise<void> {
  const { url, method, headers } = ticket.upload
  let res: Response
  try {
    res = await fetch(url, { method, headers, body: file, credentials: 'omit' })
  } catch {
    throw new ApiError(PUT_FAILED, 0, 'network_error', null)
  }
  if (!res.ok) throw new ApiError(PUT_FAILED, res.status, 'upload_failed', null)
}

// Direct upload (1.9): add a policy, declare the file, PUT it to storage, then ask the API to check it.
// A refused upload removes the policy it was added to, so it never uses one of the session's slots.
export async function uploadPdf(file: File): Promise<UploadAccepted> {
  const sha256 = await sha256Hex(file)
  const policy = await request<Policy>('/api/v1/policies', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: policyName(file) }),
  })
  try {
    const ticket = await request<UploadTicket>(`/api/v1/policies/${policy.id}/documents`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filename: file.name, size_bytes: file.size, sha256, content_type: contentType(file) }),
    })
    await putToStorage(ticket, file)
    return await request<UploadAccepted>(`/api/v1/documents/${ticket.document_id}/complete`, { method: 'POST' })
  } catch (err) {
    await request(`/api/v1/policies/${policy.id}`, { method: 'DELETE' }).catch(() => undefined)
    throw err
  }
}
