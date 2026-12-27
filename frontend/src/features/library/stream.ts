/* oxlint-disable no-await-in-loop -- a stream is read one chunk after another, and reconnects one at a time */
import { REQUESTED_WITH } from '@/lib/api'
import { DOCUMENT_EVENTS_PATH, type DocumentList } from './api'

// Follows GET /api/v1/documents/events (server-sent events) with fetch, so it shares the API's cookie
// and headers and can be tested by controlling the network. Every `documents` event is the whole list.
// A stream that ends or drops is opened again (after the server's `retry:` delay, longer after
// failures); a connection silent for longer than three heartbeats is treated as dropped.

export const streamTimings = { reconnectMs: 3000, maxBackoffMs: 30_000, silenceMs: 45_000 }

type Handlers = {
  onList: (list: DocumentList) => void
  // The session ended (401): the caller checks it again, which starts a fresh one.
  onUnauthorized?: () => void
}

function wait(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, ms)
    signal.addEventListener(
      'abort',
      () => {
        clearTimeout(timer)
        resolve()
      },
      { once: true },
    )
  })
}

type Frame = { event: string; data: string; retry: number | null }

export function parseFrame(block: string): Frame {
  const frame: Frame = { event: 'message', data: '', retry: null }
  const data: string[] = []
  for (const line of block.split('\n')) {
    if (line.startsWith(':')) continue
    const colon = line.indexOf(':')
    const field = colon === -1 ? line : line.slice(0, colon)
    const value = colon === -1 ? '' : line.slice(colon + 1).replace(/^ /, '')
    if (field === 'event') frame.event = value
    else if (field === 'data') data.push(value)
    else if (field === 'retry' && /^\d+$/.test(value)) frame.retry = Number(value)
  }
  frame.data = data.join('\n')
  return frame
}

function isList(value: unknown): value is DocumentList {
  return typeof value === 'object' && value !== null && Array.isArray((value as { items?: unknown }).items)
}

// Reads one connection until it ends. Returns the reconnect delay the server asked for, if any.
async function readStream(body: ReadableStream<Uint8Array>, handlers: Handlers, silence: AbortController): Promise<number | null> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let retry: number | null = null
  let timer = setTimeout(() => silence.abort(), streamTimings.silenceMs)
  const onAbort = () => void reader.cancel().catch(() => {})
  silence.signal.addEventListener('abort', onAbort, { once: true })
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) return retry
      clearTimeout(timer)
      timer = setTimeout(() => silence.abort(), streamTimings.silenceMs)
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n?/g, '\n')
      let end = buffer.indexOf('\n\n')
      while (end !== -1) {
        const frame = parseFrame(buffer.slice(0, end))
        buffer = buffer.slice(end + 2)
        if (frame.retry !== null) retry = frame.retry
        if (frame.event === 'documents' && frame.data) {
          const parsed: unknown = JSON.parse(frame.data)
          if (isList(parsed)) handlers.onList(parsed)
        }
        end = buffer.indexOf('\n\n')
      }
    }
  } finally {
    clearTimeout(timer)
    silence.signal.removeEventListener('abort', onAbort)
  }
}

// Runs until `signal` aborts.
export async function followDocuments(handlers: Handlers, signal: AbortSignal): Promise<void> {
  const { reconnectMs, maxBackoffMs } = streamTimings
  let delay = reconnectMs
  let failures = 0
  while (!signal.aborted) {
    const silence = new AbortController()
    const stop = () => silence.abort()
    signal.addEventListener('abort', stop, { once: true })
    try {
      const res = await fetch(DOCUMENT_EVENTS_PATH, {
        headers: { Accept: 'text/event-stream', 'X-Requested-With': REQUESTED_WITH },
        credentials: 'same-origin',
        cache: 'no-store',
        signal: silence.signal,
      })
      if (res.status === 401) handlers.onUnauthorized?.()
      if (res.ok && res.body) {
        failures = 0
        delay = (await readStream(res.body, handlers, silence)) ?? delay
      } else {
        failures += 1
      }
    } catch {
      if (signal.aborted) return
      failures += 1
    } finally {
      signal.removeEventListener('abort', stop)
    }
    await wait(failures ? Math.min(maxBackoffMs, delay * 2 ** (failures - 1)) : delay, signal)
  }
}
