// Feature 1.14, Home: every data surface in every state (loading, empty, error with Retry, data,
// refetching), card statuses, heads-ups and the Ask bar. The network is controlled with MSW.
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { delay, http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { POLICIES_KEY } from '@/features/policy/api'
import { errorEnvelope } from '@/mocks/handlers'
import { server } from '@/mocks/server'
import { policy, summary, summaryFields } from '@/test/policyFixtures'
import { renderRoute } from '@/test/router'
import HomeScreen from './HomeScreen'

const noop = () => {}
const TODAY = new Date()
const READY = policy()

function listing(items: ReturnType<typeof policy>[]) {
  return http.get('/api/v1/policies', () => HttpResponse.json({ items, next_cursor: null }))
}

function summaries(fields = summaryFields(TODAY, 30)) {
  return http.get('/api/v1/policies/:id/summary', ({ params }) => HttpResponse.json(summary(String(params.id), fields)))
}

const ignore = (_status: string) => {}
const doc = (status: string) => ({ id: 'd1', policy_id: READY.id, policy_name: 'arogya-shield', filename: 'arogya.pdf', status, error: null, retryable: false, pages: null, created_at: '2026-12-27T10:00:00Z', updated_at: '2026-12-27T10:00:00Z' })

const renderHome = () => renderRoute(HomeScreen, { pattern: '/home', url: '/home' })
const policiesRegion = () => screen.getByRole('region', { name: 'Your policies' })

describe('Home policies', () => {
  it('shows a skeleton while the policies load', async () => {
    server.use(http.get('/api/v1/policies', async () => {
      await delay('infinite')
      return HttpResponse.json({})
    }))
    await renderHome()
    expect(await within(policiesRegion()).findByText('Loading your policies…')).toBeInTheDocument()
    expect(policiesRegion()).toHaveAttribute('aria-busy', 'true')
  })

  it('shows the empty state with the way to add a first policy, and no heads-up', async () => {
    server.use(listing([]))
    await renderHome()
    const link = await within(policiesRegion()).findByRole('link', { name: 'Add your first policy' })
    expect(link).toHaveAttribute('href', '/policies')
    expect(screen.queryByRole('region', { name: 'Heads-up' })).not.toBeInTheDocument()
  })

  it('shows an error with a Retry that loads the policies', async () => {
    let fail = true
    server.use(http.get('/api/v1/policies', () => (fail ? errorEnvelope(500, 'internal', 'Something went wrong on our side.') : HttpResponse.json({ items: [READY], next_cursor: null }))), summaries())
    await renderHome()
    // A 5xx is retried twice by itself first.
    const alert = await within(policiesRegion()).findByRole('alert', {}, { timeout: 8000 })
    expect(alert).toHaveTextContent('Something went wrong on our side.')
    fail = false
    await userEvent.click(within(alert).getByRole('button', { name: 'Retry' }))
    expect(await within(policiesRegion()).findByRole('link', { name: /Arogya Shield Gold/ })).toBeInTheDocument()
  }, 15_000)

  it('shows a card with insurer, sum insured, days until renewal and Ready, linking to the policy', async () => {
    server.use(listing([READY]), summaries())
    await renderHome()
    const card = await within(policiesRegion()).findByRole('link', { name: /Arogya Shield Gold/ })
    await waitFor(() => expect(card).toHaveTextContent('₹5,00,000'))
    expect(card).toHaveTextContent('Synthetic Health Insurance Ltd')
    expect(card).toHaveTextContent('Renews in 30 days')
    expect(card).toHaveTextContent('Ready')
    expect(card).toHaveAttribute('href', `/policies/${READY.id}`)
  })

  it('labels each card Processing, Couldn’t read or Needs review, and only asks for summaries of ready policies', async () => {
    const asked: string[] = []
    const fields = summaryFields(TODAY, 200).map((field) => (field.key === 'co_pay' ? { ...field, needs_review: true, confidence: 0.5 } : field))
    server.use(
      listing([
        policy({ id: 'p-processing', name: 'floater', plan_name: null, insurer: null, status: 'processing' }),
        policy({ id: 'p-failed', name: 'old-scan', plan_name: null, insurer: null, status: 'failed' }),
        policy({ id: 'p-review' }),
      ]),
      http.get('/api/v1/policies/:id/summary', ({ params }) => {
        asked.push(String(params.id))
        return HttpResponse.json(summary(String(params.id), fields))
      }),
    )
    await renderHome()
    const region = policiesRegion()
    expect(await within(region).findByRole('link', { name: /floater/ })).toHaveTextContent('Processing')
    expect(within(region).getByRole('link', { name: /old-scan/ })).toHaveTextContent("Couldn't read")
    await waitFor(() => expect(within(region).getByRole('link', { name: /Arogya Shield Gold/ })).toHaveTextContent('Needs review'))
    expect(asked).toEqual(['p-review'])
  })

  it('keeps the cards on screen with a slim progress bar while they refetch', async () => {
    let gate: Promise<void> | null = null
    server.use(
      http.get('/api/v1/policies', async () => {
        if (gate) await gate
        return HttpResponse.json({ items: [READY], next_cursor: null })
      }),
      summaries(),
    )
    const { client } = await renderHome()
    await within(policiesRegion()).findByRole('link', { name: /Arogya Shield Gold/ })
    let open = noop
    gate = new Promise<void>((resolve) => (open = resolve))
    await act(async () => {
      void client.invalidateQueries({ queryKey: POLICIES_KEY })
    })
    expect(await within(policiesRegion()).findByRole('progressbar', { name: 'Updating your policies' })).toBeInTheDocument()
    expect(within(policiesRegion()).getByRole('link', { name: /Arogya Shield Gold/ })).toBeInTheDocument()
    open()
    await waitFor(() => expect(within(policiesRegion()).queryByRole('progressbar')).not.toBeInTheDocument())
  })

  it('shows a card’s summary error with a Retry that brings its numbers', async () => {
    let fail = true
    server.use(listing([READY]), http.get('/api/v1/policies/:id/summary', ({ params }) => (fail ? errorEnvelope(500, 'internal', 'Something went wrong on our side.') : HttpResponse.json(summary(String(params.id), summaryFields(TODAY))))))
    await renderHome()
    const region = policiesRegion()
    const alert = await within(region).findByRole('alert', {}, { timeout: 8000 })
    fail = false
    await userEvent.click(within(alert).getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(within(region).getByRole('link', { name: /Arogya Shield Gold/ })).toHaveTextContent('₹5,00,000'))
  }, 15_000)
})

describe('Home live updates', () => {
  it('refetches the policies when a document finishes reading on the status stream', async () => {
    const encoder = new TextEncoder()
    let push = ignore
    let current = policy({ status: 'processing' })
    server.use(
      http.get('/api/v1/policies', () => HttpResponse.json({ items: [current], next_cursor: null })),
      summaries(),
      http.get('/api/v1/documents', () => HttpResponse.json({ items: [doc('parsing')] })),
      http.get('/api/v1/documents/events', () => {
        const body = new ReadableStream<Uint8Array>({
          start(controller) {
            push = (status: string) => controller.enqueue(encoder.encode(`event: documents\ndata: ${JSON.stringify({ items: [doc(status)] })}\n\n`))
            push('parsing')
          },
        })
        return new HttpResponse(body, { headers: { 'Content-Type': 'text/event-stream' } })
      }),
    )
    await renderHome()
    const card = await within(policiesRegion()).findByRole('link', { name: /Arogya Shield Gold/ })
    expect(card).toHaveTextContent('Processing')
    current = policy({ status: 'ready' })
    await act(async () => push('ready'))
    await waitFor(() => expect(within(policiesRegion()).getByRole('link', { name: /Arogya Shield Gold/ })).toHaveTextContent('₹5,00,000'))
    expect(within(policiesRegion()).getByRole('link', { name: /Arogya Shield Gold/ })).toHaveTextContent('Ready')
  })
})

describe('Home heads-up', () => {
  it('lists time-based insights with their source', async () => {
    server.use(listing([READY]), summaries(summaryFields(TODAY, 12)))
    await renderHome()
    const strip = await screen.findByRole('region', { name: 'Heads-up' })
    await waitFor(() => expect(strip).toHaveTextContent('Renewal in 12 days'))
    await userEvent.click(within(strip).getByRole('button', { name: 'Source for Renewal in 12 days (Arogya Shield Gold)' }))
    expect(await screen.findByRole('dialog', { name: 'Source for Renewal in 12 days (Arogya Shield Gold)' })).toHaveTextContent('Policy period: …')
  })

  it('says when nothing needs attention', async () => {
    server.use(listing([READY]), summaries(summaryFields(TODAY, 200)))
    await renderHome()
    const strip = await screen.findByRole('region', { name: 'Heads-up' })
    await waitFor(() => expect(strip).toHaveTextContent('Nothing needs your attention right now.'))
  })
})

describe('Home Ask bar', () => {
  it('asks for a question before sending, then opens Ask with it and the chosen policy', async () => {
    server.use(listing([READY]), summaries())
    const { router } = await renderHome()
    const bar = await screen.findByRole('search', { name: 'Ask about your policy' })
    await within(policiesRegion()).findByRole('link', { name: /Arogya Shield Gold/ })
    await userEvent.click(within(bar).getByRole('button', { name: 'Ask' }))
    expect(within(bar).getByText('Type a question first.')).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/home')

    await userEvent.selectOptions(within(bar).getByRole('combobox', { name: 'Policy' }), 'Arogya Shield Gold')
    await userEvent.type(within(bar).getByRole('textbox', { name: 'Your question' }), '  Is cataract covered?  ')
    await userEvent.click(within(bar).getByRole('button', { name: 'Ask' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/ask'))
    expect(router.state.location.search).toEqual({ q: 'Is cataract covered?', policy: READY.id })
  })

  it('offers suggested questions that open Ask', async () => {
    server.use(listing([]))
    const { router } = await renderHome()
    const bar = await screen.findByRole('search', { name: 'Ask about your policy' })
    await userEvent.click(within(bar).getByRole('textbox', { name: 'Your question' }))
    await userEvent.click(within(bar).getByRole('button', { name: "What's my room-rent limit?" }))
    await waitFor(() => expect(router.state.location.search).toEqual({ q: "What's my room-rent limit?" }))
  })
})
