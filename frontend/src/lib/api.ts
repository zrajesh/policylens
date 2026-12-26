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
  const { headers: given, ...rest } = init
  const headers = new Headers(given)
  headers.set('X-Requested-With', REQUESTED_WITH)
  let res: Response
  try {
    res = await fetch(path, { ...rest, headers, credentials: 'same-origin' })
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    throw new ApiError(NETWORK_MESSAGE, 0, 'network_error', null)
  }
  if (!res.ok) throw await readError(res)
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

export function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message
  return 'Something went wrong.'
}
