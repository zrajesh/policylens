// HTTP client for /api/v1. Every failure becomes an ApiError carrying the server's message and request id.
// The session lives in an httpOnly cookie the browser sends by itself (same origin); script never sees it.
// Every request carries X-Requested-With, which the API requires on unsafe methods (CSRF defence).

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly requestId: string | null
  readonly details: Record<string, string> | null

  constructor(message: string, status: number, code: string, requestId: string | null, details: Record<string, string> | null = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.requestId = requestId
    this.details = details
  }
}

type ErrorEnvelope = {
  error?: { code?: string; message?: string; request_id?: string | null; details?: unknown }
}

const NETWORK_MESSAGE = "We couldn't reach PolicyLens. Check your connection and try again."
const TIMEOUT_MESSAGE = 'PolicyLens took too long to answer. Check your connection and try again.'

// How long one API call may take before it ends in an error the user can retry. Tests shorten it.
export const timeouts = { requestMs: 30_000 }

// A signal that aborts when `given` does or after `ms`, whichever is first; `timedOut` tells them apart.
// Built on setTimeout (not AbortSignal.timeout) so tests with fake timers control it too.
export function deadline(ms: number, given?: AbortSignal | null) {
  const controller = new AbortController()
  let timedOut = false
  const timer = setTimeout(() => {
    timedOut = true
    controller.abort()
  }, ms)
  const forward = () => controller.abort()
  if (given?.aborted) controller.abort()
  given?.addEventListener('abort', forward, { once: true })
  return {
    signal: controller.signal,
    timedOut: () => timedOut,
    clear: () => {
      clearTimeout(timer)
      given?.removeEventListener('abort', forward)
    },
  }
}

async function readError(res: Response): Promise<ApiError> {
  const { status, headers } = res
  const body = (await res.json().catch(() => ({}))) as ErrorEnvelope
  const { error = {} } = body
  const { code = 'error', message = `Request failed (${status})`, request_id: requestId = null, details } = error
  const plain = details && typeof details === 'object' && !Array.isArray(details) ? (details as Record<string, string>) : null
  return new ApiError(message, status, code, requestId ?? headers.get('X-Request-ID'), plain)
}

export const REQUESTED_WITH = 'policylens'

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const { headers: given, signal, ...rest } = init
  const headers = new Headers(given)
  headers.set('X-Requested-With', REQUESTED_WITH)
  const limit = deadline(timeouts.requestMs, signal)
  try {
    let res: Response
    try {
      res = await fetch(path, { ...rest, headers, credentials: 'same-origin', signal: limit.signal })
    } catch (err) {
      if (limit.timedOut()) throw new ApiError(TIMEOUT_MESSAGE, 0, 'timeout', null)
      if (err instanceof DOMException && err.name === 'AbortError') throw err
      throw new ApiError(NETWORK_MESSAGE, 0, 'network_error', null)
    }
    if (!res.ok) throw await readError(res)
    if (res.status === 204) return undefined as T
    return (await res.json()) as T
  } finally {
    limit.clear()
  }
}

export function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message
  return 'Something went wrong.'
}
