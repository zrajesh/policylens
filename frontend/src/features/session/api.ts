import { queryOptions } from '@tanstack/react-query'
import { request } from '@/lib/api'

// The visitor's anonymous session (feature 1.0). The token is only in an httpOnly cookie; these
// responses describe the session and never contain it.
export type SessionInfo = {
  expires_at: string
  retention_days: number
  policy_count: number
  policy_limit: number
}

export const SESSION_KEY = ['session'] as const

/** Keeps the current session, or starts one when there is none (201 sets the cookie). */
export function startSession(signal?: AbortSignal): Promise<SessionInfo> {
  return request<SessionInfo>('/api/v1/session', { method: 'POST', signal })
}

/** "Delete my data": the server purges everything for this session and clears the cookie. */
export function deleteMyData(): Promise<void> {
  return request<void>('/api/v1/session', { method: 'DELETE' })
}

export const sessionQuery = queryOptions({
  queryKey: SESSION_KEY,
  queryFn: ({ signal }) => startSession(signal),
  staleTime: 5 * 60_000,
})
