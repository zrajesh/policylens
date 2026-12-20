import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { runQuery } from '@/lib/runs'
import { askQuestion, type AnswerOutput, type AskInput } from './api'

export type Answer = { answer: string; sources: string[]; numContexts: number }

const NO_SOURCES: string[] = []

function toAnswer(output: AnswerOutput): Answer {
  const { answer = '', sources = NO_SOURCES, num_contexts: numContexts = 0 } = output
  return { answer, sources, numContexts }
}

export default function useAsk() {
  const [eventId, setEventId] = useState<string | null>(null)
  const [lastAnswer, setLastAnswer] = useState<Answer | null>(null)
  const [lastInput, setLastInput] = useState<AskInput | null>(null)
  const {
    mutate,
    isPending: sending,
    error: sendError,
    reset,
  } = useMutation({ mutationFn: askQuestion, onSuccess: ({ event_id: id }) => setEventId(id) })
  const { data: run, error: runError } = useQuery(runQuery(eventId))
  const { output = null } = run ?? {}

  const fresh = output === null ? null : toAnswer(output as AnswerOutput)
  if (fresh && fresh !== lastAnswer && eventId !== null) {
    // Keep the latest completed answer so it stays on screen while the next one loads.
    setLastAnswer(fresh)
    setEventId(null)
  }

  const waiting = eventId !== null && output === null && !runError
  const error = sendError ?? runError ?? null

  function ask(input: AskInput) {
    if (sending || waiting) return
    reset()
    setLastInput(input)
    setEventId(null)
    mutate(input)
  }

  function retry() {
    if (lastInput) ask(lastInput)
  }

  return { ask, retry, answer: lastAnswer, busy: sending || waiting, error }
}
