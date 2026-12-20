import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { isDone, runQuery, type RunRequest } from '@/lib/runs'
import { uploadPdf, type IngestOutput } from './api'

export type IngestState =
  | { kind: 'idle' }
  | { kind: 'working' }
  | { kind: 'done'; ingested: number }
  | { kind: 'error'; error: unknown }

export default function useIngest() {
  const [run, setRun] = useState<RunRequest | null>(null)
  const {
    mutate,
    isPending: uploading,
    error: uploadError,
  } = useMutation({
    mutationFn: uploadPdf,
    onSuccess: ({ event_id: eventId }) => setRun({ eventId, startedAt: Date.now() }),
  })
  const { data: status, error: runError } = useQuery(runQuery(run))

  function start(file: File) {
    if (uploading) return
    setRun(null)
    mutate(file)
  }

  let state: IngestState = { kind: 'idle' }
  if (uploadError) state = { kind: 'error', error: uploadError }
  else if (runError) state = { kind: 'error', error: runError }
  else if (uploading || (run !== null && !(status && isDone(status)))) state = { kind: 'working' }
  else if (status) {
    const { output = null } = status
    const { ingested = 0 } = (output ?? {}) as IngestOutput
    state = { kind: 'done', ingested }
  }

  return { state, start }
}
