import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { documentsQuery } from '@/features/library/api'
import useDocumentStream from '@/features/library/useDocumentStream'
import { POLICIES_KEY } from './api'

/** Keeps policy screens current while documents are read: follows the status stream (1.11) and, when
 * any document's status changes, refetches the policies and their summaries (the old data stays on
 * screen meanwhile). Returns the documents query for screens that list them. */
export default function useReadingUpdates() {
  const queryClient = useQueryClient()
  const documents = useQuery(documentsQuery)
  const { data } = documents
  useDocumentStream(data !== undefined)
  const previous = useRef<string | null>(null)

  useEffect(() => {
    if (!data) return
    const { items = [] } = data
    const signature = items.map(({ id, status }) => `${id}:${status}`).join(',')
    if (previous.current !== null && previous.current !== signature) void queryClient.invalidateQueries({ queryKey: POLICIES_KEY })
    previous.current = signature
  }, [data, queryClient])

  return documents
}
