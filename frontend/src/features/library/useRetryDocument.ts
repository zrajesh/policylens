import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useRef } from 'react'
import { DOCUMENTS_KEY, retryDocument, type DocumentList } from './api'

/** Retry for one failed document. A second press while one is on its way sends nothing. Once accepted,
 * the document shows as waiting to be read until the stream reports its next stage. */
export default function useRetryDocument(documentId: string) {
  const queryClient = useQueryClient()
  const sending = useRef(false)
  const mutation = useMutation({
    mutationFn: () => retryDocument(documentId),
    onSuccess: ({ event_id: eventId }) => {
      if (eventId === null) return void queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEY })
      queryClient.setQueryData<DocumentList>(DOCUMENTS_KEY, (list) => {
        if (!list) return list
        const { items = [] } = list
        return {
          items: items.map((item) => (item.id === documentId ? { ...item, status: 'uploaded', error: null, retryable: false } : item)),
        }
      })
      return undefined
    },
    onSettled: () => {
      sending.current = false
    },
  })
  const { mutate, isPending, error, reset } = mutation

  function retry() {
    if (sending.current) return
    sending.current = true
    reset()
    mutate()
  }

  return { retry, isPending, error }
}
