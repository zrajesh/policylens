import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { DOCUMENTS_KEY } from '@/features/library/api'
import { SESSION_KEY } from '@/features/session/api'
import { isDone, runQuery, type RunRequest } from '@/lib/runs'
import { noLeftover, uploadPdf, type IngestOutput, type Leftover } from './api'

export type IngestState =
  | { kind: 'idle' }
  | { kind: 'working' }
  | { kind: 'done'; ingested: number }
  | { kind: 'added' }
  | { kind: 'error'; error: unknown }

export default function useIngest() {
  const queryClient = useQueryClient()
  const [run, setRun] = useState<RunRequest | null>(null)
  // A resumed upload the server had already kept: it is being read, but there is no run to follow.
  const [added, setAdded] = useState(false)
  const leftover = useRef<Leftover>(noLeftover())
  const controller = useRef<AbortController | null>(null)
  const {
    mutate,
    isPending: uploading,
    error: uploadError,
  } = useMutation({
    mutationFn: (file: File) => {
      controller.current = new AbortController()
      return uploadPdf(file, leftover.current, controller.current.signal)
    },
    onSettled: () => {
      controller.current = null
    },
    onSuccess: ({ event_id: eventId }) => {
      if (eventId === null) setAdded(true)
      else setRun({ eventId, startedAt: Date.now() })
      // The session's policy count changed.
      void queryClient.invalidateQueries({ queryKey: SESSION_KEY })
      // The library shows it at once, even before the status stream reports it.
      void queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEY })
    },
  })
  const { data: status, error: runError } = useQuery(runQuery(run))

  function start(file: File) {
    if (uploading) return
    setRun(null)
    setAdded(false)
    mutate(file)
  }

  function cancel() {
    controller.current?.abort()
  }

  let state: IngestState = { kind: 'idle' }
  if (uploadError) state = { kind: 'error', error: uploadError }
  else if (runError) state = { kind: 'error', error: runError }
  else if (uploading || (run !== null && !(status && isDone(status)))) state = { kind: 'working' }
  else if (added) state = { kind: 'added' }
  else if (status) {
    const { output = null } = status
    const { ingested = 0 } = (output ?? {}) as IngestOutput
    state = { kind: 'done', ingested }
  }

  return { state, start, cancel, cancellable: uploading }
}
