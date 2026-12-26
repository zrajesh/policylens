import { QueryObserver } from '@tanstack/react-query'
import { http, HttpResponse } from 'msw'
import { expect, it } from 'vitest'
import { SESSION_KEY } from '@/features/session/api'
import { request } from '@/lib/api'
import { errorEnvelope, sampleSession } from '@/mocks/handlers'
import { server } from '@/mocks/server'
import { createQueryClient } from './queryClient'

it('checks the session again when a request finds it has ended (401)', async () => {
  let sessionCalls = 0
  server.use(
    http.post('/api/v1/session', () => {
      sessionCalls += 1
      return HttpResponse.json(sampleSession)
    }),
    http.get('/api/v1/thing', () => errorEnvelope(401, 'unauthenticated', 'Your session has ended.')),
  )
  const client = createQueryClient()
  client.setDefaultOptions({ queries: { retry: false } })
  // The app's session gate keeps an observer on the session, like this one.
  const observer = new QueryObserver(client, {
    queryKey: SESSION_KEY,
    queryFn: () => request('/api/v1/session', { method: 'POST' }),
  })
  const unsubscribe = observer.subscribe(() => undefined)
  await expect.poll(() => sessionCalls).toBe(1)
  await client.fetchQuery({ queryKey: ['thing'], queryFn: () => request('/api/v1/thing') }).catch(() => undefined)
  await expect.poll(() => sessionCalls).toBe(2)
  unsubscribe()
})

it('leaves the session alone for other errors', async () => {
  let sessionCalls = 0
  server.use(
    http.post('/api/v1/session', () => {
      sessionCalls += 1
      return HttpResponse.json(sampleSession)
    }),
    http.get('/api/v1/thing', () => errorEnvelope(404, 'not_found', 'Not here.')),
  )
  const client = createQueryClient()
  const observer = new QueryObserver(client, {
    queryKey: SESSION_KEY,
    queryFn: () => request('/api/v1/session', { method: 'POST' }),
  })
  const unsubscribe = observer.subscribe(() => undefined)
  await expect.poll(() => sessionCalls).toBe(1)
  await client.fetchQuery({ queryKey: ['thing'], queryFn: () => request('/api/v1/thing'), retry: false }).catch(() => undefined)
  await new Promise((resolve) => setTimeout(resolve, 50))
  expect(sessionCalls).toBe(1)
  unsubscribe()
})
