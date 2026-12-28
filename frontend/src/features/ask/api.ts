import { queryOptions } from '@tanstack/react-query'
import { retryUnlessClientError } from '@/features/policy/api'
import { request } from '@/lib/api'

// The answer contract (PRD 7.3) as POST /conversations/{id}/messages streams it and the history returns it.
export type Verdict = 'covered' | 'partially_covered' | 'not_covered' | 'unclear' | 'not_applicable'
export type ConditionType = 'waiting_period' | 'sub_limit' | 'co_pay' | 'pre_auth' | 'other'
export type Condition = { type: ConditionType; text: string }
export type AnswerCitation = { document_id: string; page: number; section: string | null; clause_id: string | null; quote: string }
export type AnswerContract = {
  verdict: Verdict
  summary: string
  conditions: Condition[]
  citations: AnswerCitation[]
  follow_ups: string[]
  confidence: number
  disclaimer: string
  // Set when a guard shaped the answer (1.19).
  safety?: 'emergency' | 'medical_advice' | null
  // Show the 112 and Tele-MANAS banner beside the answer (1.19).
  alert?: boolean
}

export type Conversation = { id: string; policy_id: string | null; title: string | null; created_at: string }
export type ConversationSummary = Conversation & { verdicts: string[]; updated_at: string }
export type HistoryMessage = {
  id: string
  role: 'user' | 'assistant'
  content: string
  // null for a question, and for answers from before the answer contract.
  answer: AnswerContract | null
  reply_to: string | null
  created_at: string
}
type MessagePage = { items: HistoryMessage[]; next_cursor: string | null }

export const MAX_QUESTION_LENGTH = 2000
// A conversation holds at most this many pages of history on screen (100 messages a page).
const MAX_HISTORY_PAGES = 10

export const conversationPath = (id: string) => `/api/v1/conversations/${encodeURIComponent(id)}`

export function startConversation(policyId: string | null): Promise<Conversation> {
  return request<Conversation>('/api/v1/conversations', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(policyId ? { policy_id: policyId } : {}),
  })
}

export const conversationKey = (id: string) => ['conversations', id] as const
export const messagesKey = (id: string) => [...conversationKey(id), 'messages'] as const

export const conversationQuery = (id: string) =>
  queryOptions({
    queryKey: [...conversationKey(id), 'summary'] as const,
    queryFn: ({ signal }) => request<ConversationSummary>(conversationPath(id), { signal }),
    retry: retryUnlessClientError,
  })

/** The whole history, oldest first. Answers on screen are added to it as they complete, so it is only
 * read again when asked to (Retry, an invalidation, a reload). */
export const messagesQuery = (id: string) =>
  queryOptions({
    queryKey: messagesKey(id),
    queryFn: async ({ signal }) => {
      const items: HistoryMessage[] = []
      let cursor: string | null = null
      for (let page = 0; page < MAX_HISTORY_PAGES; page += 1) {
        const query: string = cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''
        // oxlint-disable-next-line no-await-in-loop -- each page needs the previous page's cursor
        const { items: found = [], next_cursor: next = null }: MessagePage = await request<MessagePage>(`${conversationPath(id)}/messages?limit=100${query}`, { signal })
        items.push(...found)
        cursor = next
        if (!cursor) break
      }
      return items
    },
    staleTime: Infinity,
    retry: retryUnlessClientError,
  })
