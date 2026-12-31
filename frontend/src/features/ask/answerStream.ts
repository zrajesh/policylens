/* oxlint-disable no-await-in-loop -- a stream is read one chunk after another */
import { ApiError, deadline, REQUESTED_WITH, timeouts } from '@/lib/api'
import { parseFrame } from '@/features/library/stream'
import { conversationPath, type AnswerContract } from './api'

// Reads one answer from POST /conversations/{id}/messages (server-sent events, ADR 0012). Refusals come
// before the stream as ordinary API errors. After that the stream sends status, token, answer and done
// events, or error. A help event (1.19) means the 112 / helpline banner applies; it can come at any point,
// and an error that carries `alert` means the same. A stream that ends or goes silent before its answer is a lost connection.

export type Stage = 'checking' | 'rewriting' | 'searching' | 'writing' | 'verifying'

export type StreamHandlers = {
  onStatus: (stage: Stage, sections: string[]) => void
  onToken: (text: string) => void
  onAnswer: (answer: AnswerContract) => void
  onHelp: () => void
}

export const answerTimings = { silenceMs: 45_000 }

/** The stream ended before its answer, or went silent. */
export class ConnectionLost extends Error {
  constructor() {
    super('Connection lost.')
    this.name = 'ConnectionLost'
  }
}

/** The server ended the answer with an error event. */
export class AnswerFailed extends Error {
  readonly code: string
  readonly alert: boolean
  constructor(code: string, message: string, alert = false) {
    super(message)
    this.name = 'AnswerFailed'
    this.code = code
    this.alert = alert
  }
}

const NO_SECTIONS: string[] = []

function read(data: string): Record<string, unknown> {
  try {
    const parsed: unknown = JSON.parse(data)
    return typeof parsed === 'object' && parsed !== null ? (parsed as Record<string, unknown>) : {}
  } catch {
    return {}
  }
}

// Returns true once the answer and done have arrived.
function handle(event: string, data: string, handlers: StreamHandlers): boolean {
  const body = read(data)
  if (event === 'status') {
    const { stage = 'checking', sections = NO_SECTIONS } = body as { stage?: Stage; sections?: string[] }
    handlers.onStatus(stage, sections)
  } else if (event === 'token') {
    const { text = '' } = body as { text?: string }
    if (text) handlers.onToken(text)
  } else if (event === 'answer') {
    const { answer } = body as { answer?: AnswerContract }
    if (answer) handlers.onAnswer(answer)
  } else if (event === 'help') {
    handlers.onHelp()
  } else if (event === 'error') {
    const {
      code = 'error',
      message = "We couldn't write an answer just now. Try again in a moment.",
      alert = false,
    } = body as { code?: string; message?: string; alert?: boolean }
    throw new AnswerFailed(code, message, alert === true)
  } else if (event === 'done') {
    return true
  }
  return false
}

async function open(conversationId: string, question: string, signal: AbortSignal): Promise<Response> {
  // The deadline covers getting the stream started; once it is open, silence is what ends it.
  const limit = deadline(timeouts.requestMs, signal)
  try {
    const res = await fetch(`${conversationPath(conversationId)}/messages`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream', 'X-Requested-With': REQUESTED_WITH },
      body: JSON.stringify({ question }),
      credentials: 'same-origin',
      cache: 'no-store',
      signal: limit.signal,
    })
    if (!res.ok) {
      const { status, headers } = res
      const { error = {} } = (await res.json().catch(() => ({}))) as { error?: { code?: string; message?: string; request_id?: string | null } }
      const { code = 'error', message = 'Something went wrong on our side. Try again in a moment.', request_id: requestId = null } = error
      throw new ApiError(message, status, code, requestId ?? headers.get('X-Request-ID'))
    }
    return res
  } catch (err) {
    if (err instanceof ApiError) throw err
    if (limit.timedOut()) throw new ApiError('PolicyLens took too long to answer. Check your connection and try again.', 0, 'timeout', null)
    if (signal.aborted) throw err
    throw new ApiError("We couldn't reach PolicyLens. Check your connection and try again.", 0, 'network_error', null)
  } finally {
    limit.clear()
  }
}

export async function streamAnswer(conversationId: string, question: string, handlers: StreamHandlers, signal: AbortSignal): Promise<void> {
  let answered = false
  const tracked: StreamHandlers = { ...handlers, onAnswer: (answer) => ((answered = true), handlers.onAnswer(answer)) }
  const res = await open(conversationId, question, signal)
  const { body } = res
  if (!body) throw new ConnectionLost()
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let silent = false
  let timer = setTimeout(() => ((silent = true), void reader.cancel().catch(() => {})), answerTimings.silenceMs)
  const stop = () => void reader.cancel().catch(() => {})
  signal.addEventListener('abort', stop, { once: true })
  try {
    for (;;) {
      let chunk: ReadableStreamReadResult<Uint8Array>
      try {
        chunk = await reader.read()
      } catch {
        if (signal.aborted) return
        throw new ConnectionLost()
      }
      const { done, value } = chunk
      if (signal.aborted) return
      if (done || silent) {
        // The answer is the truth (ADR 0012): once it is in, a missing done changes nothing.
        if (answered) return
        throw new ConnectionLost()
      }
      clearTimeout(timer)
      timer = setTimeout(() => ((silent = true), void reader.cancel().catch(() => {})), answerTimings.silenceMs)
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n?/g, '\n')
      let end = buffer.indexOf('\n\n')
      while (end !== -1) {
        const { event, data } = parseFrame(buffer.slice(0, end))
        buffer = buffer.slice(end + 2)
        if (handle(event, data, tracked) && answered) return
        end = buffer.indexOf('\n\n')
      }
    }
  } finally {
    clearTimeout(timer)
    signal.removeEventListener('abort', stop)
  }
}
