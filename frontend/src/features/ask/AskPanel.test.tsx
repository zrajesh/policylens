import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { delay, http, HttpResponse } from 'msw'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { EVENT_ID, errorEnvelope, sampleAnswer } from '@/mocks/handlers'
import { server } from '@/mocks/server'
import { renderWithQuery } from '@/test/render'
import { POLL_TIMEOUT_MS } from '@/lib/runs'
import AskPanel from './AskPanel'

afterEach(() => {
  vi.useRealTimers()
})

async function askSomething(question = 'Is cataract covered?') {
  const user = userEvent.setup()
  renderWithQuery(<AskPanel />)
  await user.type(screen.getByLabelText('Your question'), question)
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  return user
}

describe('AskPanel', () => {
  it('shows a loading state while the answer is on its way', async () => {
    server.use(
      http.get('/api/v1/runs/:id', async () => {
        await delay('infinite')
        return HttpResponse.json({})
      }),
    )
    await askSomething()
    expect(await screen.findByText('Searching your policy…')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Checking your policy…' })).toBeDisabled()
  })

  it('polls until the run completes, then shows the answer and sources', async () => {
    let calls = 0
    server.use(
      http.get('/api/v1/runs/:id', () => {
        calls += 1
        return calls === 1
          ? HttpResponse.json({ status: 'Running' })
          : HttpResponse.json({ status: 'Completed', output: sampleAnswer })
      }),
    )
    await askSomething()
    expect(await screen.findByText(sampleAnswer.answer, {}, { timeout: 3000 })).toBeInTheDocument()
    expect(screen.getByText('sample-policy.pdf')).toBeInTheDocument()
    expect(screen.getByText('3')).toBeInTheDocument()
    expect(calls).toBe(2)
  })

  it('shows an empty state when no answer came back', async () => {
    server.use(
      http.get('/api/v1/runs/:id', () =>
        HttpResponse.json({ status: 'Completed', output: { answer: '', sources: [], num_contexts: 0 } }),
      ),
    )
    await askSomething()
    expect(await screen.findByText(/couldn.t find an answer/)).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('shows the server message on a 500 and Retry works', async () => {
    let fail = true
    server.use(
      http.post('/api/v1/query', () =>
        fail ? errorEnvelope(502, 'upstream_error', 'Could not reach the job queue') : HttpResponse.json({ event_id: EVENT_ID }),
      ),
    )
    const user = await askSomething()
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not reach the job queue')
    fail = false
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText(sampleAnswer.answer)).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('explains a network failure (offline)', async () => {
    server.use(http.post('/api/v1/query', () => HttpResponse.error()))
    await askSomething()
    expect(await screen.findByRole('alert')).toHaveTextContent(/couldn.t reach PolicyLens/)
  })

  it('shows why a run failed', async () => {
    server.use(
      http.get('/api/v1/runs/:id', () => HttpResponse.json({ status: 'Failed', output: { message: 'Model timed out' } })),
    )
    await askSomething()
    expect(await screen.findByRole('alert')).toHaveTextContent('Model timed out')
  })

  it('keeps the previous answer visible while the next one loads', async () => {
    const user = await askSomething()
    expect(await screen.findByText(sampleAnswer.answer)).toBeInTheDocument()
    server.use(
      http.post('/api/v1/query', () => HttpResponse.json({ event_id: '01JTESTEVENT0002' })),
      http.get('/api/v1/runs/:id', async () => {
        await delay('infinite')
        return HttpResponse.json({})
      }),
    )
    await user.type(screen.getByLabelText('Your question'), ' And room rent?')
    await user.click(screen.getByRole('button', { name: 'Ask' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Checking your policy…' })).toBeDisabled())
    expect(screen.getByText(sampleAnswer.answer)).toBeInTheDocument()
    expect(screen.getByText(sampleAnswer.answer).closest('[aria-busy]')).toHaveAttribute('aria-busy', 'true')
  })

  it('blocks an empty question with a field error and sends nothing', async () => {
    let sent = 0
    server.use(
      http.post('/api/v1/query', () => {
        sent += 1
        return HttpResponse.json({ event_id: EVENT_ID })
      }),
    )
    const user = userEvent.setup()
    renderWithQuery(<AskPanel />)
    await user.type(screen.getByLabelText('Your question'), '   ')
    await user.click(screen.getByRole('button', { name: 'Ask' }))
    expect(screen.getByText('Type a question first.')).toBeInTheDocument()
    expect(screen.getByLabelText('Your question')).toHaveAttribute('aria-invalid', 'true')
    expect(sent).toBe(0)
  })

  it('sends only once on a double submit', async () => {
    let sent = 0
    server.use(
      http.post('/api/v1/query', async () => {
        sent += 1
        await delay(50)
        return HttpResponse.json({ event_id: EVENT_ID })
      }),
    )
    const user = userEvent.setup()
    renderWithQuery(<AskPanel />)
    await user.type(screen.getByLabelText('Your question'), 'Is cataract covered?')
    const button = screen.getByRole('button', { name: 'Ask' })
    await user.dblClick(button)
    await user.keyboard('{Enter}')
    expect(await screen.findByText(sampleAnswer.answer)).toBeInTheDocument()
    expect(sent).toBe(1)
  })

  it('settles on a stable error when the run status keeps failing, and Retry recovers', async () => {
    let statusCalls = 0
    let failStatus = true
    server.use(
      http.get('/api/v1/runs/:id', () => {
        statusCalls += 1
        return failStatus
          ? errorEnvelope(500, 'internal_error', 'Something went wrong on our side.')
          : HttpResponse.json({ status: 'Completed', output: sampleAnswer })
      }),
    )
    const user = await askSomething()
    expect(await screen.findByRole('alert', {}, { timeout: 4000 })).toHaveTextContent('Something went wrong on our side.')
    const callsAtError = statusCalls
    await new Promise((resolve) => setTimeout(resolve, 1500))
    expect(statusCalls).toBe(callsAtError)
    expect(screen.getByRole('alert')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Ask' })).toBeEnabled()

    failStatus = false
    server.use(http.post('/api/v1/query', () => HttpResponse.json({ event_id: '01JTESTEVENT0003' })))
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText(sampleAnswer.answer)).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  }, 10_000)

  it('settles on an error when the status endpoint is unreachable (offline)', async () => {
    server.use(http.get('/api/v1/runs/:id', () => HttpResponse.error()))
    await askSomething()
    expect(await screen.findByRole('alert', {}, { timeout: 4000 })).toHaveTextContent(/couldn.t reach PolicyLens/)
  }, 10_000)

  it('stops waiting with a timeout error when the run never finishes', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    server.use(http.get('/api/v1/runs/:id', () => HttpResponse.json({ status: 'Running' })))
    await askSomething()
    expect(await screen.findByText('Searching your policy…')).toBeInTheDocument()
    vi.setSystemTime(Date.now() + POLL_TIMEOUT_MS + 1000)
    await vi.advanceTimersByTimeAsync(1500)
    expect(await screen.findByRole('alert')).toHaveTextContent('taking longer than expected')
    expect(screen.getByRole('button', { name: 'Ask' })).toBeEnabled()
  })

  it('treats a completed run with no output as an empty answer', async () => {
    server.use(http.get('/api/v1/runs/:id', () => HttpResponse.json({ status: 'Completed', output: null })))
    await askSomething()
    expect(await screen.findByText(/couldn.t find an answer/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Ask' })).toBeEnabled()
  })
})
