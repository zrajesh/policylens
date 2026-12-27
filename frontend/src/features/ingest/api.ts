import { ApiError, deadline, request } from '@/lib/api'
import type { UploadAccepted } from '@/lib/runs'

export type IngestOutput = { ingested?: number }

type Policy = { id: string }
type UploadTicket = {
  document_id: string
  policy_id: string
  upload: { url: string; method: string; headers: Record<string, string>; expires_at: string }
  // When this browser received the ticket (performance.now()). The link's time left is measured from
  // here, not from `expires_at`, so a device clock that is wrong never shortens or kills an upload.
  receivedAt: number
}

// What an attempt that did not finish left behind, so the next attempt picks up where it stopped
// instead of starting over: the policy it added (when it couldn't remove it) and, for the same file,
// the declared upload whose outcome is unknown (a lost PUT or complete response).
export type Leftover = { policyId: string | null; ticket: UploadTicket | null; sha256: string | null }

export function noLeftover(): Leftover {
  return { policyId: null, ticket: null, sha256: null }
}

const NAME_MAX = 120
const PUT_FAILED = "We couldn't upload the file. Check your connection and try again."
const PUT_TIMED_OUT = 'The upload took too long. Check your connection and try again.'
export const CANCELLED = 'Upload cancelled. Choose Retry to carry on, or pick another file.'

// The PUT may take as long as the file needs at a slow upload speed (about 400 kbps, below Fast 3G), and
// never less than `minPutMs`, but never longer than its signed link is valid. Tests shorten it.
export const uploadTimeouts = { minPutMs: 180_000, slowBytesPerSecond: 48 * 1024 }
// The API signs upload links for 10 minutes (ADR 0008); a little is kept back for the request's way out.
export const LINK_LIFETIME_MS = 10 * 60_000 - 15_000

// How long the ticket's link has left, by this browser's monotonic clock (never the wall clock).
export function linkLeftMs(ticket: Pick<UploadTicket, 'receivedAt'>, now = performance.now()): number {
  return LINK_LIFETIME_MS - (now - ticket.receivedAt)
}

export function putTimeoutMs(sizeBytes: number, linkLeft: number): number {
  const { minPutMs, slowBytesPerSecond } = uploadTimeouts
  const needed = Math.max(minPutMs, Math.ceil((sizeBytes / slowBytesPerSecond) * 1000))
  // A link about to expire still gets a moment, so the attempt ends in a clear error rather than at once.
  return Math.min(needed, Math.max(1_000, linkLeft))
}
const json = { 'Content-Type': 'application/json' }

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

// A definite refusal from the API (4xx). Anything else (offline, a lost response, a 5xx) leaves the
// outcome unknown, so nothing is undone and the next attempt resumes.
function refused(err: unknown): err is ApiError {
  return err instanceof ApiError && err.status >= 400 && err.status < 500
}

// The file goes straight to storage on the signed link: no cookie, no API headers, only the signed ones.
async function putToStorage(ticket: UploadTicket, file: File, signal?: AbortSignal): Promise<void> {
  const { url, method, headers } = ticket.upload
  const limit = deadline(putTimeoutMs(file.size, linkLeftMs(ticket)), signal)
  let res: Response
  try {
    res = await fetch(url, { method, headers, body: file, credentials: 'omit', signal: limit.signal })
  } catch {
    if (limit.timedOut()) throw new ApiError(PUT_TIMED_OUT, 0, 'timeout', null)
    if (signal?.aborted) throw new ApiError(CANCELLED, 0, 'cancelled', null)
    throw new ApiError(PUT_FAILED, 0, 'network_error', null)
  } finally {
    limit.clear()
  }
  if (!res.ok) throw new ApiError(PUT_FAILED, 0, 'upload_failed', null)
}

// An API call that Cancel can stop at once. A cancelled call's outcome is unknown, so it is resumed
// like a dropped connection (status 0, never treated as a refusal).
async function call<T>(path: string, init: RequestInit, signal?: AbortSignal): Promise<T> {
  if (signal?.aborted) throw new ApiError(CANCELLED, 0, 'cancelled', null)
  try {
    return await request<T>(path, { ...init, signal })
  } catch (err) {
    if (signal?.aborted) throw new ApiError(CANCELLED, 0, 'cancelled', null)
    throw err
  }
}

function complete(ticket: UploadTicket, signal?: AbortSignal): Promise<UploadAccepted> {
  return call<UploadAccepted>(`/api/v1/documents/${ticket.document_id}/complete`, { method: 'POST' }, signal)
}

// Complete an upload an earlier attempt declared. Complete is idempotent, so a kept file is simply
// confirmed; a file that never arrived is sent again. Null when that upload can't be finished.
async function resume(ticket: UploadTicket, file: File, signal?: AbortSignal): Promise<UploadAccepted | null> {
  try {
    return await complete(ticket, signal)
  } catch (err) {
    if (!refused(err)) throw err
    if (err.code !== 'upload_missing' || linkLeftMs(ticket) <= 0) return null
  }
  await putToStorage(ticket, file, signal)
  return complete(ticket, signal)
}

async function policyFor(file: File, leftover: Leftover, signal?: AbortSignal): Promise<Policy> {
  const body = JSON.stringify({ name: policyName(file) })
  if (leftover.policyId) {
    try {
      return await call<Policy>(`/api/v1/policies/${leftover.policyId}`, { method: 'PATCH', headers: json, body }, signal)
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 404)) throw err
      leftover.policyId = null // removed meanwhile: add a new one
    }
  }
  const made = await call<Policy>('/api/v1/policies', { method: 'POST', headers: json, body }, signal)
  leftover.policyId = made.id
  return made
}

async function undo(policy: Policy, err: unknown, leftover: Leftover): Promise<void> {
  // The file is already kept in this very policy: never delete it.
  if (err instanceof ApiError && err.code === 'duplicate_document' && err.details?.policy_id === policy.id) {
    Object.assign(leftover, noLeftover())
    return
  }
  try {
    await request(`/api/v1/policies/${policy.id}`, { method: 'DELETE' })
    Object.assign(leftover, noLeftover())
  } catch {
    leftover.ticket = null // the policy stays for the next attempt to reuse
  }
}

// Direct upload (1.9): add a policy, declare the file, PUT it to storage, then ask the API to check it.
// A refused upload removes the policy it was added to, so it never uses one of the session's slots. An
// attempt whose outcome is unknown undoes nothing: the next attempt resumes it (see Leftover).
// Cancelling (`signal`) stops the attempt at once, in any step (hashing, an API call or the PUT); the
// outcome is then unknown, so it is resumed like a dropped connection.
export async function uploadPdf(file: File, leftover: Leftover = noLeftover(), signal?: AbortSignal): Promise<UploadAccepted> {
  const sha256 = await sha256Hex(file)
  if (signal?.aborted) throw new ApiError(CANCELLED, 0, 'cancelled', null)
  if (leftover.ticket && leftover.sha256 === sha256) {
    const resumed = await resume(leftover.ticket, file, signal)
    if (resumed) {
      Object.assign(leftover, noLeftover())
      return resumed
    }
  }
  if (leftover.ticket && leftover.sha256 !== sha256) {
    // A different file, while the earlier one's outcome is unknown: its policy may already hold that
    // file, so it is left alone (never renamed, reused or deleted). The server stops counting it
    // against the cap after 10 minutes if it turns out to be empty.
    leftover.policyId = null
  }
  leftover.ticket = null
  const policy = await policyFor(file, leftover, signal)
  try {
    const declaration = { filename: file.name, size_bytes: file.size, sha256, content_type: contentType(file) }
    const init = { method: 'POST', headers: json, body: JSON.stringify(declaration) }
    const declared = await call<Omit<UploadTicket, 'receivedAt'>>(`/api/v1/policies/${policy.id}/documents`, init, signal)
    const ticket: UploadTicket = { ...declared, receivedAt: performance.now() }
    Object.assign(leftover, { ticket, sha256 })
    await putToStorage(ticket, file, signal)
    const accepted = await complete(ticket, signal)
    Object.assign(leftover, noLeftover())
    return accepted
  } catch (err) {
    if (refused(err)) await undo(policy, err, leftover)
    throw err
  }
}
