import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { isDone, runQuery, type RunRequest } from '@/lib/runs'
import { askQuestion, type AnswerOutput, type AskInput } from './api'

export type Answer = { answer: string; sources: string[]; numContexts: number }

const NO_SOURCES: string[] = []

function toAnswer(output: unknown): Answer {
  const { answer = '', sources = NO_SOURCES, num_contexts: numContexts = 0 } = (output ?? {}) as AnswerOutput
  return { answer, sources, numContexts }
}

export default function useAsk() {
  const [run, setRun] = useState<RunRequest | null>(null)
  const [lastAnswer, setLastAnswer] = useState<Answer | null>(null)
  const [lastInput, setLastInput] = useState<AskInput | null>(null)
  const {
    mutate,
    isPending: sending,
    error: sendError,
    reset,
  } = useMutation({
    mutationFn: askQuestion,
    onSuccess: ({ event_id: eventId }) => setRun({ eventId, startedAt: Date.now() }),
  })
  const { data: status, error: runError } = useQuery(runQuery(run))

  if (run !== null && status && isDone(status)) {
    // Keep the latest completed answer so it stays on screen while the next one loads.
    const { output = null } = status
    setLastAnswer(toAnswer(output))
    setRun(null)
  }

  const waiting = run !== null && !runError
  const error = sendError ?? runError ?? null

  function ask(input: AskInput) {
    if (sending || waiting) return
    reset()
    setLastInput(input)
    setRun(null)
    mutate(input)
  }

  function retry() {
    if (lastInput) ask(lastInput)
  }

  return { ask, retry, answer: lastAnswer, busy: sending || waiting, error }
}
