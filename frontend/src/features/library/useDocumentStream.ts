import { useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { SESSION_KEY } from '@/features/session/api'
import { DOCUMENTS_KEY } from './api'
import { followDocuments } from './stream'

/** While `enabled`, keeps the library's list live: every event from the status stream replaces it, so
 * statuses change on screen without a refetch or a reload. */
export default function useDocumentStream(enabled: boolean) {
  const queryClient = useQueryClient()

  useEffect(() => {
    if (!enabled) return undefined
    const controller = new AbortController()
    void followDocuments(
      {
        onList: (list) => queryClient.setQueryData(DOCUMENTS_KEY, list),
        onUnauthorized: () => void queryClient.invalidateQueries({ queryKey: SESSION_KEY }),
      },
      controller.signal,
    )
    return () => controller.abort()
  }, [enabled, queryClient])
}
