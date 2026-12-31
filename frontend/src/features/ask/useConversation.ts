import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { errorMessage } from '@/lib/api'
import { messagesKey, messagesQuery, startConversation, type AnswerContract, type HistoryMessage } from './api'
import { AnswerFailed, ConnectionLost, streamAnswer } from './answerStream'
import { historyTurns, liveTurn, turnMessages, type Turn } from './turns'

type Options = {
  // The conversation in the address, if any; otherwise one is started with the first question.
  conversationId: string | null
  policyId: string | null
  // A conversation started here has had its first answer: it can be opened at its own address.
  onStarted: (conversationId: string) => void
  // An answer arrived (for the live region and the emergency banner).
  onAnswer: (answer: AnswerContract) => void
}

const NO_MESSAGES: HistoryMessage[] = []
let nextKey = 0

/** The turns of one conversation: its saved history plus the questions asked on this screen, each
 * streamed (stop, retry). A completed answer joins the history, so there is one list to show. */
export default function useConversation({ conversationId, policyId, onStarted, onAnswer }: Options) {
  const client = useQueryClient()
  const [live, setLive] = useState<Turn[]>([])
  const created = useRef<string | null>(null)
  const running = useRef<AbortController | null>(null)
  const history = useQuery({ ...messagesQuery(conversationId ?? ''), enabled: conversationId !== null })
  const { data: messages = NO_MESSAGES } = history

  // Leaving the screen stops the answer being written.
  useEffect(() => () => running.current?.abort(), [])

  function update(key: string, change: (turn: Turn) => Turn) {
    setLive((turns) => turns.map((turn) => (turn.key === key ? change(turn) : turn)))
  }

  async function ensureConversation(): Promise<string> {
    const known = conversationId ?? created.current
    if (known) return known
    const { id: made } = await startConversation(policyId)
    created.current = made
    client.setQueryData(messagesKey(made), [])
    return made
  }

  async function run(key: string, question: string) {
    const controller = new AbortController()
    running.current = controller
    const got: { answer: AnswerContract | null } = { answer: null }
    try {
      const target = await ensureConversation()
      await streamAnswer(
        target,
        question,
        {
          onStatus: (stage, sections) => update(key, (turn) => ({ ...turn, stage, sections })),
          onToken: (text) => update(key, (turn) => ({ ...turn, text: turn.text + text })),
          onHelp: () => update(key, (turn) => ({ ...turn, help: true })),
          onAnswer: (answer) => {
            got.answer = answer
            update(key, (turn) => ({ ...turn, answer, text: answer.summary }))
          },
        },
        controller.signal,
      )
      if (controller.signal.aborted) return
      const { answer: finished } = got
      if (!finished) throw new ConnectionLost()
      onAnswer(finished)
      const done = { ...liveTurn(key, question), state: 'done' as const, answer: finished, text: finished.summary }
      client.setQueryData<HistoryMessage[]>(messagesKey(target), (saved = NO_MESSAGES) => [...saved, ...turnMessages(done, `${key}-a`)])
      if (conversationId === null) {
        // Shown from the history from now on, at the conversation's own address.
        update(key, () => done)
        onStarted(target)
      } else {
        setLive((turns) => turns.filter((turn) => turn.key !== key))
      }
    } catch (err) {
      if (controller.signal.aborted) return
      if (err instanceof ConnectionLost) update(key, (turn) => ({ ...turn, state: 'lost' }))
      else if (err instanceof AnswerFailed) update(key, (turn) => ({ ...turn, state: 'failed', error: err.message, help: turn.help || err.alert }))
      else update(key, (turn) => ({ ...turn, state: 'failed', error: errorMessage(err) }))
    } finally {
      if (running.current === controller) running.current = null
    }
  }

  const busy = live.some(({ state }) => state === 'streaming')

  function ask(question: string): boolean {
    if (busy || running.current) return false
    nextKey += 1
    const key = `turn-${nextKey}`
    // Optimistic: the question shows at once.
    setLive((turns) => [...turns, liveTurn(key, question)])
    void run(key, question)
    return true
  }

  function retry(key: string) {
    const turn = live.find((each) => each.key === key)
    if (!turn || busy || running.current) return
    update(key, () => liveTurn(key, turn.question))
    void run(key, turn.question)
  }

  function stop() {
    const controller = running.current
    if (!controller) return
    controller.abort()
    running.current = null
    setLive((turns) => turns.map((turn) => (turn.state === 'streaming' ? { ...turn, state: 'stopped' } : turn)))
  }

  // Started here: the live turns are the whole conversation until it opens at its address.
  const saved = conversationId === null ? [] : historyTurns(messages)
  return { turns: [...saved, ...live], busy, ask, retry, stop, history }
}
