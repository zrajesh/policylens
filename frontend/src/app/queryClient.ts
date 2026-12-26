import { MutationCache, QueryCache, QueryClient } from '@tanstack/react-query'
import { SESSION_KEY } from '@/features/session/api'
import { ApiError } from '@/lib/api'

/** A 401 means the session ended (deleted in another tab, or expired): check it again, which starts a
 * fresh one, so the next try works without a reload. */
function onSessionEnded(client: () => QueryClient) {
  return (error: unknown) => {
    if (error instanceof ApiError && error.status === 401) void client().invalidateQueries({ queryKey: SESSION_KEY })
  }
}

export function createQueryClient(): QueryClient {
  const client: QueryClient = new QueryClient({
    queryCache: new QueryCache({ onError: onSessionEnded(() => client) }),
    mutationCache: new MutationCache({ onError: onSessionEnded(() => client) }),
    defaultOptions: {
      queries: { staleTime: 30_000, refetchOnWindowFocus: true, retry: 2 },
      mutations: { retry: 0 },
    },
  })
  return client
}
