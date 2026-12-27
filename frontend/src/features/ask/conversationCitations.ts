import { createContext } from 'react'
import type { ViewerCitation } from '@/features/viewer/api'
import type { AnswerContract } from './api'

/** Every citation of the conversation in order, so the viewer's previous and next citation walk the
 * whole conversation; `offsets` gives where each answer's citations start. */
export type ConversationCitations = { all: ViewerCitation[]; offsets: Map<AnswerContract, number> }

export const ConversationCitationsContext = createContext<ConversationCitations | null>(null)

export function collectCitations(answers: (AnswerContract | null)[], documentNames: Map<string, string>): ConversationCitations {
  const all: ViewerCitation[] = []
  const offsets = new Map<AnswerContract, number>()
  for (const answer of answers) {
    if (!answer || answer.safety === 'emergency') continue
    offsets.set(answer, all.length)
    for (const citation of answer.citations) {
      all.push({
        documentId: citation.document_id,
        documentName: documentNames.get(citation.document_id) ?? 'Your policy',
        page: citation.page,
        quote: citation.quote,
      })
    }
  }
  return { all, offsets }
}
