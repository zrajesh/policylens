import { queryOptions } from '@tanstack/react-query'
import { request } from './api'

export type RunStatus = { status: string; output?: unknown }
export type EventAccepted = { event_id: string }
// event_id is null when the upload had already been completed: nothing new was queued.
export type UploadAccepted = { event_id: string | null; policy_id: string; document_id: string }
export type RunRequest = { eventId: string; startedAt: number }

const DONE = new Set(['Completed', 'Succeeded'])
const FAILED = new Set(['Failed', 'Cancelled'])
export const POLL_INTERVAL_MS = 1000
export const POLL_TIMEOUT_MS = 120_000
const STATUS_RETRIES = 2
const STATUS_RETRY_DELAY_MS = 500

export class RunFailedError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'RunFailedError'
  }
}

export function isDone({ status = '' }: RunStatus): boolean {
  return DONE.has(status)
}

function failureMessage(status: string, output: unknown): string {
  if (output && typeof output === 'object' && 'message' in output) {
    const { message } = output as { message: unknown }
    if (typeof message === 'string' && message) return message
  }
  return `Run ${status.toLowerCase()}`
}

export async function fetchRun({ eventId, startedAt }: RunRequest, signal?: AbortSignal): Promise<RunStatus> {
  const run = await request<RunStatus>(`/api/v1/runs/${encodeURIComponent(eventId)}`, { signal })
  const { status = 'Unknown', output = null } = run
  if (FAILED.has(status)) throw new RunFailedError(failureMessage(status, output))
  if (!DONE.has(status) && Date.now() - startedAt > POLL_TIMEOUT_MS) {
    throw new RunFailedError('This is taking longer than expected. Try again in a moment.')
  }
  return { status, output }
}

// Polls a queued run until it is done, failed, timed out, or the status endpoint keeps failing.
// Any error ends polling for good; the caller's Retry starts a new run.
export function runQuery(run: RunRequest | null) {
  const { eventId = null } = run ?? {}
  return queryOptions({
    queryKey: ['runs', eventId],
    queryFn: ({ signal }) => fetchRun(run ?? { eventId: '', startedAt: 0 }, signal),
    enabled: run !== null,
    refetchInterval: (query) => {
      const { data, status } = query.state
      if (status === 'error') return false
      return data && isDone(data) ? false : POLL_INTERVAL_MS
    },
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    retry: (failureCount, error) => !(error instanceof RunFailedError) && failureCount < STATUS_RETRIES,
    retryDelay: STATUS_RETRY_DELAY_MS,
    staleTime: Number.POSITIVE_INFINITY,
  })
}
