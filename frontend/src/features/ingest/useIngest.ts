import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { runQuery } from '@/lib/runs'
import { uploadPdf, type IngestOutput } from './api'

export type IngestState =
  | { kind: 'idle' }
  | { kind: 'working' }
  | { kind: 'done'; ingested: number }
  | { kind: 'error'; error: unknown }

export default function useIngest() {
  const [eventId, setEventId] = useState<string | null>(null)
  const {
    mutate,
    isPending: uploading,
    error: uploadError,
  } = useMutation({ mutationFn: uploadPdf, onSuccess: ({ event_id: id }) => setEventId(id) })
  const { data: run, error: runError } = useQuery(runQuery(eventId))
  const { output = null } = run ?? {}

  function start(file: File) {
    if (uploading) return
    setEventId(null)
    mutate(file)
  }

  let state: IngestState = { kind: 'idle' }
  if (uploadError) state = { kind: 'error', error: uploadError }
  else if (runError) state = { kind: 'error', error: runError }
  else if (uploading || (eventId !== null && output === null)) state = { kind: 'working' }
  else if (output !== null) {
    const { ingested = 0 } = output as IngestOutput
    state = { kind: 'done', ingested }
  }

  return { state, start }
}
