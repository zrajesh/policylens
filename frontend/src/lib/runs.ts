import { queryOptions } from '@tanstack/react-query'
import { request } from './api'

export type RunStatus = { status: string; output?: unknown }
export type EventAccepted = { event_id: string }

const DONE = new Set(['Completed', 'Succeeded'])
const FAILED = new Set(['Failed', 'Cancelled'])
export const POLL_INTERVAL_MS = 1000

export class RunFailedError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'RunFailedError'
  }
}

export function isFinished({ status = '' }: RunStatus): boolean {
  return DONE.has(status) || FAILED.has(status)
}

function failureMessage(status: string, output: unknown): string {
  if (output && typeof output === 'object' && 'message' in output) {
    const { message } = output as { message: unknown }
    if (typeof message === 'string' && message) return message
  }
  return `Run ${status.toLowerCase()}`
}

export async function fetchRun(eventId: string, signal?: AbortSignal): Promise<RunStatus> {
  const run = await request<RunStatus>(`/api/v1/runs/${encodeURIComponent(eventId)}`, { signal })
  const { status = 'Unknown', output = null } = run
  if (FAILED.has(status)) throw new RunFailedError(failureMessage(status, output))
  return { status, output }
}

export function runQuery(eventId: string | null) {
  return queryOptions({
    queryKey: ['runs', eventId],
    queryFn: ({ signal }) => fetchRun(eventId ?? '', signal),
    enabled: eventId !== null,
    refetchInterval: (query) => {
      const { data } = query.state
      return data && isFinished(data) ? false : POLL_INTERVAL_MS
    },
    retry: (failureCount, error) => !(error instanceof RunFailedError) && failureCount < 2,
    staleTime: Number.POSITIVE_INFINITY,
  })
}
