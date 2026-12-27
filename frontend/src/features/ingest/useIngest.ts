import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { DOCUMENTS_KEY, retryDocument } from '@/features/library/api'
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
  // The document the last upload added: when reading it fails, Retry reads that same document again
  // instead of uploading the file as a new policy (1.11).
  const [accepted, setAccepted] = useState<string | null>(null)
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
    onSuccess: ({ event_id: eventId, document_id: documentId }) => {
      setAccepted(documentId)
      if (eventId === null) setAdded(true)
      else setRun({ eventId, startedAt: Date.now() })
      // The session's policy count changed.
      void queryClient.invalidateQueries({ queryKey: SESSION_KEY })
      // The library shows it at once, even before the status stream reports it.
      void queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEY })
    },
  })
  const {
    mutate: reread,
    isPending: rereading,
    error: rereadError,
    reset: resetReread,
  } = useMutation({
    mutationFn: (documentId: string) => retryDocument(documentId),
    onSuccess: ({ event_id: eventId }) => {
      if (eventId === null) setAdded(true)
      else setRun({ eventId, startedAt: Date.now() })
      void queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEY })
    },
  })
  const { data: status, error: runError } = useQuery(runQuery(run))

  function start(file: File) {
    if (uploading || rereading) return
    setRun(null)
    setAdded(false)
    setAccepted(null)
    resetReread()
    mutate(file)
  }

  // Retry after an error: a file whose upload went through but whose reading failed is read again;
  // anything else (the upload itself failed) carries on with the upload.
  function retry(file: File | null) {
    if (uploading || rereading) return
    if (accepted !== null && !uploadError && (runError || rereadError)) {
      setRun(null)
      setAdded(false)
      reread(accepted)
      return
    }
    if (file) start(file)
  }

  function cancel() {
    controller.current?.abort()
  }

  let state: IngestState = { kind: 'idle' }
  if (uploadError) state = { kind: 'error', error: uploadError }
  else if (rereadError) state = { kind: 'error', error: rereadError }
  else if (runError && !rereading) state = { kind: 'error', error: runError }
  else if (uploading || rereading || (run !== null && !(status && isDone(status)))) state = { kind: 'working' }
  else if (added) state = { kind: 'added' }
  else if (status) {
    const { output = null } = status
    const { ingested = 0 } = (output ?? {}) as IngestOutput
    state = { kind: 'done', ingested }
  }

  return { state, start, retry, cancel, cancellable: uploading }
}
