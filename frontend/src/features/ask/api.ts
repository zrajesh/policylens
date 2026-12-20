import { request } from '@/lib/api'
import type { EventAccepted } from '@/lib/runs'

export type AskInput = { question: string; topK: number }
export type AnswerOutput = { answer?: string; sources?: string[]; num_contexts?: number }

export const MAX_QUESTION_LENGTH = 2000

export function askQuestion({ question, topK }: AskInput): Promise<EventAccepted> {
  return request<EventAccepted>('/api/v1/query', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, top_k: topK }),
  })
}
