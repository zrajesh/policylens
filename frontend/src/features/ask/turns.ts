import type { AnswerContract, HistoryMessage } from './api'
import type { Stage } from './answerStream'

// One question and its answer on screen. A saved turn comes from the history; a live one is being
// answered now (or was, and broke).
// unanswered: a saved question whose answer never arrived.
export type TurnState = 'streaming' | 'done' | 'lost' | 'failed' | 'stopped' | 'unanswered'

export type Turn = {
  key: string
  question: string
  state: TurnState
  stage: Stage | null
  sections: string[]
  // The summary as it streams in; replaced by the answer's summary once that arrives.
  text: string
  answer: AnswerContract | null
  // Why it failed, in plain words (state failed).
  error: string
  // The 112 / helpline banner applies (1.19): shown as soon as the server says so, even if the answer fails.
  help: boolean
}

const NO_SECTIONS: string[] = []

export function liveTurn(key: string, question: string): Turn {
  return { key, question, state: 'streaming', stage: null, sections: NO_SECTIONS, text: '', answer: null, error: '', help: false }
}

/** Pairs each question with the answer after it. A question left without one (its answer broke) shows
 * on its own; an answer from before the answer contract keeps its text. */
export function historyTurns(messages: HistoryMessage[]): Turn[] {
  const turns: Turn[] = []
  for (const { id, role, content, answer } of messages) {
    const last = turns.at(-1)
    if (role === 'assistant' && last && last.state === 'unanswered') {
      turns[turns.length - 1] = { ...last, state: 'done', answer, text: answer ? answer.summary : content }
    } else if (role === 'assistant') {
      turns.push({ ...liveTurn(id, ''), state: 'done', answer, text: answer ? answer.summary : content })
    } else {
      // Unanswered until an answer follows: shown as a question alone.
      turns.push({ ...liveTurn(id, content), state: 'unanswered' })
    }
  }
  return turns
}

/** The two messages a completed live turn adds to the history. */
export function turnMessages(turn: Turn, answerId: string): HistoryMessage[] {
  const { key, question, answer, text } = turn
  const at = new Date().toISOString()
  return [
    { id: `${key}-q`, role: 'user', content: question, answer: null, reply_to: null, created_at: at },
    { id: answerId, role: 'assistant', content: answer ? answer.summary : text, answer, reply_to: `${key}-q`, created_at: at },
  ]
}
