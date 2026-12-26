import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { delay, http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { errorEnvelope, sampleSession } from '@/mocks/handlers'
import { server } from '@/mocks/server'
import { renderWithQuery } from '@/test/render'
import { SESSION_KEY } from './api'
import SessionGate from './SessionGate'

function renderGate() {
  return renderWithQuery(
    <SessionGate>
      <h1>Home</h1>
    </SessionGate>,
  )
}

describe('SessionGate', () => {
  it('shows a calm loading state while the session starts, and no sign-in screen', async () => {
    server.use(
      http.post('/api/v1/session', async () => {
        await delay('infinite')
        return HttpResponse.json(sampleSession)
      }),
    )
    renderGate()
    expect(await screen.findByRole('status')).toHaveTextContent('Opening PolicyLens…')
    expect(screen.queryByRole('heading', { name: 'Home' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /sign in/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('starts the session with POST and then shows the app', async () => {
    const calls: string[] = []
    server.use(
      http.post('/api/v1/session', ({ request }) => {
        calls.push(request.headers.get('X-Requested-With') ?? '')
        return HttpResponse.json(sampleSession, { status: 201 })
      }),
    )
    renderGate()
    expect(await screen.findByRole('heading', { name: 'Home' })).toBeInTheDocument()
    expect(calls).toEqual(['policylens'])
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('shows the server message with a Retry that works', async () => {
    let fail = true
    server.use(
      http.post('/api/v1/session', () =>
        fail
          ? errorEnvelope(429, 'rate_limited', 'Too many new sessions from this network. Try again in 5 minutes.')
          : HttpResponse.json(sampleSession, { status: 201 }),
      ),
    )
    const user = userEvent.setup()
    renderGate()
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent("We couldn't open PolicyLens")
    expect(alert).toHaveTextContent('Too many new sessions from this network. Try again in 5 minutes.')
    fail = false
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByRole('heading', { name: 'Home' })).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('explains a network failure plainly', async () => {
    server.use(http.post('/api/v1/session', () => HttpResponse.error()))
    renderGate()
    expect(await screen.findByRole('alert')).toHaveTextContent(/couldn.t reach PolicyLens/)
  })

  it('keeps the app on screen while the session is checked again', async () => {
    let calls = 0
    server.use(
      http.post('/api/v1/session', async () => {
        calls += 1
        if (calls > 1) await delay('infinite')
        return HttpResponse.json(sampleSession)
      }),
    )
    const { client } = renderGate()
    expect(await screen.findByRole('heading', { name: 'Home' })).toBeInTheDocument()
    void client.invalidateQueries({ queryKey: SESSION_KEY })
    await waitFor(() => expect(calls).toBe(2))
    expect(client.isFetching({ queryKey: SESSION_KEY })).toBe(1)
    expect(screen.getByRole('heading', { name: 'Home' })).toBeInTheDocument()
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('keeps the app on screen when a background check fails', async () => {
    let calls = 0
    server.use(
      http.post('/api/v1/session', () => {
        calls += 1
        return calls > 1 ? errorEnvelope(500, 'internal_error', 'Something went wrong on our side.') : HttpResponse.json(sampleSession)
      }),
    )
    const { client } = renderGate()
    expect(await screen.findByRole('heading', { name: 'Home' })).toBeInTheDocument()
    await client.refetchQueries({ queryKey: SESSION_KEY })
    expect(calls).toBe(2)
    expect(screen.getByRole('heading', { name: 'Home' })).toBeInTheDocument()
  })
})
