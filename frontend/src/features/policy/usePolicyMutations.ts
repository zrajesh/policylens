import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from '@tanstack/react-router'
import { useRef } from 'react'
import { DOCUMENTS_KEY } from '@/features/library/api'
import { SESSION_KEY } from '@/features/session/api'
import { deletePolicy, policyQuery, POLICIES_KEY, renamePolicy, summaryQuery } from './api'

// One request at a time: a second press while one is under way sends nothing.
function useOnce() {
  const inFlight = useRef(false)
  return {
    take: () => {
      if (inFlight.current) return false
      inFlight.current = true
      return true
    },
    release: () => {
      inFlight.current = false
    },
  }
}

export function useRenamePolicy(id: string, onRenamed: () => void) {
  const queryClient = useQueryClient()
  const once = useOnce()
  const mutation = useMutation({
    mutationFn: renamePolicy,
    onSuccess: (policy) => {
      queryClient.setQueryData(policyQuery(id).queryKey, policy)
      void queryClient.invalidateQueries({ queryKey: POLICIES_KEY })
      // The library lists documents under their policy's name.
      void queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEY })
      onRenamed()
    },
    onSettled: once.release,
  })
  const rename = (name: string) => {
    if (once.take()) mutation.mutate({ id, name })
  }
  return { rename, isPending: mutation.isPending, error: mutation.error, reset: mutation.reset }
}

export function useDeletePolicy(id: string) {
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const once = useOnce()
  const mutation = useMutation({
    mutationFn: () => deletePolicy(id),
    onSuccess: async () => {
      await navigate({ to: '/policies' })
      queryClient.removeQueries({ queryKey: policyQuery(id).queryKey })
      queryClient.removeQueries({ queryKey: summaryQuery(id).queryKey })
      await Promise.all([POLICIES_KEY, DOCUMENTS_KEY, SESSION_KEY].map((queryKey) => queryClient.invalidateQueries({ queryKey })))
    },
    onSettled: once.release,
  })
  const confirm = () => {
    if (once.take()) mutation.mutate()
  }
  return { confirm, isPending: mutation.isPending, error: mutation.error, reset: mutation.reset }
}
