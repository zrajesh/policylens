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

// A policy an earlier, failed attempt added but couldn't remove (for example while offline). The next
// attempt reuses it instead of adding another, so failed attempts never pile up in the session's slots.
export type Leftover = { current: string | null }

const json = { 'Content-Type': 'application/json' }

async function policyFor(file: File, leftover: Leftover): Promise<Policy> {
  const body = JSON.stringify({ name: policyName(file) })
  if (leftover.current) {
    try {
      return await request<Policy>(`/api/v1/policies/${leftover.current}`, { method: 'PATCH', headers: json, body })
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 404)) throw err
      leftover.current = null // removed meanwhile: add a new one
    }
  }
  const made = await request<Policy>('/api/v1/policies', { method: 'POST', headers: json, body })
  leftover.current = made.id
  return made
}

// Direct upload (1.9): add a policy, declare the file, PUT it to storage, then ask the API to check it.
// A refused upload removes the policy it was added to, so it never uses one of the session's slots.
// If even that fails, the policy is kept in `leftover` for the next attempt (and the server frees an
// abandoned upload's slot by itself once its link expires).
export async function uploadPdf(file: File, leftover: Leftover = { current: null }): Promise<UploadAccepted> {
  const sha256 = await sha256Hex(file)
  const policy = await policyFor(file, leftover)
  try {
    const ticket = await request<UploadTicket>(`/api/v1/policies/${policy.id}/documents`, {
      method: 'POST',
      headers: json,
      body: JSON.stringify({ filename: file.name, size_bytes: file.size, sha256, content_type: contentType(file) }),
    })
    await putToStorage(ticket, file)
    const accepted = await request<UploadAccepted>(`/api/v1/documents/${ticket.document_id}/complete`, { method: 'POST' })
    leftover.current = null
    return accepted
  } catch (err) {
    try {
      await request(`/api/v1/policies/${policy.id}`, { method: 'DELETE' })
      leftover.current = null
    } catch {
      leftover.current = policy.id
    }
    throw err
  }
}
