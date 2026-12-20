// HTTP client for /api/v1. Every failure becomes an ApiError carrying the server's message and request id.

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly requestId: string | null

  constructor(message: string, status: number, code: string, requestId: string | null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.requestId = requestId
  }
}

type ErrorEnvelope = { error?: { code?: string; message?: string; request_id?: string | null } }

const NETWORK_MESSAGE = "We couldn't reach PolicyLens. Check your connection and try again."

async function readError(res: Response): Promise<ApiError> {
  const { status, headers } = res
  const body = (await res.json().catch(() => ({}))) as ErrorEnvelope
  const { error = {} } = body
  const { code = 'error', message = `Request failed (${status})`, request_id: requestId = null } = error
  return new ApiError(message, status, code, requestId ?? headers.get('X-Request-ID'))
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, init)
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    throw new ApiError(NETWORK_MESSAGE, 0, 'network_error', null)
  }
  if (!res.ok) throw await readError(res)
  return (await res.json()) as T
}

export function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message
  return 'Something went wrong.'
}
