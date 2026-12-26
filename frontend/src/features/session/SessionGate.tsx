import { useQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { errorMessage } from '@/lib/api'
import Logo from '@/features/shell/Logo'
import { sessionQuery } from './api'

/** Starts (or resumes) the anonymous session before the app renders. No sign-in screen: while the
 * session is pending a calm loading state shows, an error offers Retry, and once there is a session
 * the app stays on screen even while it is checked again in the background. */
export default function SessionGate({ children }: { children: ReactNode }) {
  const { data, error, isFetching, refetch } = useQuery(sessionQuery)

  if (data) return <>{children}</>

  return (
    <main id="main" tabIndex={-1} className="flex min-h-dvh items-center justify-center px-4 focus:outline-none">
      <div className="flex max-w-sm flex-col items-center gap-3 text-center">
        <Logo size={40} />
        {error && !isFetching ? (
          <div role="alert" className="flex flex-col items-center gap-3">
            <h1 className="text-h2 font-semibold">We couldn't open PolicyLens</h1>
            <p className="text-muted">{errorMessage(error)}</p>
            <button
              type="button"
              onClick={() => void refetch()}
              className="min-h-11 rounded-md bg-primary px-4 font-medium text-on-primary transition-transform duration-(--motion-instant) active:scale-[0.98]"
            >
              Retry
            </button>
          </div>
        ) : (
          <output className="block text-muted">Opening PolicyLens…</output>
        )}
      </div>
    </main>
  )
}
