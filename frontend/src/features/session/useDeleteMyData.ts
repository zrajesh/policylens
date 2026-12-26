import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useRef } from 'react'
import { deleteMyData, SESSION_KEY } from './api'

/** Deletes everything for this session, then drops every cached response of the old session and
 * starts a fresh one, so nothing of the deleted data stays on screen. One request at a time. */
export default function useDeleteMyData(onDeleted: () => void) {
  const queryClient = useQueryClient()
  const inFlight = useRef(false)
  const mutation = useMutation({
    mutationFn: deleteMyData,
    onSuccess: async () => {
      queryClient.removeQueries({ predicate: ({ queryKey }) => queryKey[0] !== SESSION_KEY[0] })
      queryClient
        .getMutationCache()
        .getAll()
        .filter(({ state }) => state.status !== 'pending')
        .forEach((done) => queryClient.getMutationCache().remove(done))
      await queryClient.refetchQueries({ queryKey: SESSION_KEY, exact: true })
      onDeleted()
    },
    onSettled: () => {
      inFlight.current = false
    },
  })

  function confirm() {
    if (inFlight.current) return
    inFlight.current = true
    mutation.mutate()
  }

  return { confirm, isPending: mutation.isPending, error: mutation.error, reset: mutation.reset }
}
