// Acceptance for feature 1.11, processing status: the policy library on /policies.
// 1. Status updates appear live without refresh.
// 2. Failed documents show the reason and Retry works.
// 3. The library shows loading, empty, error with retry, data and refetching states.
// The network is controlled with MSW: GET /api/v1/documents for the list, and the live stream
// GET /api/v1/documents/events (text/event-stream) pushed by hand. Synthetic data only.
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { delay, http, HttpResponse } from 'msw'
import { afterEach, describe, expect, it } from 'vitest'
import { errorEnvelope } from '@/mocks/handlers'
import { server } from '@/mocks/server'
import { renderWithQuery } from '@/test/render'
import { DOCUMENTS_KEY } from './api'
import PolicyLibrary from './PolicyLibrary'

type Doc = {
  id: string
  policy_id: string
  policy_name: string
  filename: string | null
  status: string
  error: string | null
  retryable: boolean
  pages: number | null
  created_at: string
  updated_at: string
}

function doc(overrides: Partial<Doc> = {}): Doc {
  return {
    id: 'document-1',
    policy_id: 'policy-1',
    policy_name: 'Star Health Comprehensive',
    filename: 'star-health.pdf',
    status: 'parsing',
    error: null,
    retryable: false,
    pages: null,
    created_at: '2026-12-27T10:00:00+00:00',
    updated_at: '2026-12-27T10:00:00+00:00',
    ...overrides,
  }
}

const UNREADABLE = "We couldn't read this file. It may be scanned at low quality. Try a clearer copy."

// A live stream the test pushes events into; every connection is kept so a test can end it.
const encoder = new TextEncoder()
let open: ReadableStreamDefaultController<Uint8Array>[] = []

function push(items: Doc[]) {
  const frame = encoder.encode(`event: documents\ndata: ${JSON.stringify({ items })}\n\n`)
  for (const controller of open) controller.enqueue(frame)
}

function liveStream(first?: Doc[]) {
  return http.get('/api/v1/documents/events', () => {
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        open.push(controller)
        controller.enqueue(encoder.encode('retry: 3000\n\n'))
        if (first) controller.enqueue(encoder.encode(`event: documents\ndata: ${JSON.stringify({ items: first })}\n\n`))
      },
    })
    return new HttpResponse(body, { headers: { 'Content-Type': 'text/event-stream' } })
  })
}

function listed(items: Doc[]) {
  return http.get('/api/v1/documents', () => HttpResponse.json({ items }))
}

afterEach(() => {
  for (const controller of open) {
    try {
      controller.close()
    } catch {
      // already closed
    }
  }
  open = []
})

describe('PolicyLibrary', () => {
  it('shows a skeleton while the library loads', async () => {
    server.use(
      http.get('/api/v1/documents', async () => {
        await delay('infinite')
        return HttpResponse.json({ items: [] })
      }),
      liveStream(),
    )
    renderWithQuery(<PolicyLibrary />)
    const region = await screen.findByRole('region', { name: 'Your library' })
    expect(region).toHaveAttribute('aria-busy', 'true')
    expect(within(region).getByText('Loading your policies…')).toBeInTheDocument()
  })

  it('shows the empty state with a way to add a policy', async () => {
    server.use(listed([]), liveStream())
    renderWithQuery(<PolicyLibrary />)
    expect(await screen.findByText('No policies yet. Add your policy PDF and ask anything about it.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Add your first policy' })).toHaveAttribute('href', '#upload-heading')
  })

  it('shows each policy with its document and status', async () => {
    server.use(listed([doc({ status: 'ready', pages: 42 })]), liveStream())
    renderWithQuery(<PolicyLibrary />)
    const item = await screen.findByRole('listitem', { name: /Star Health Comprehensive/ })
    expect(item).toHaveTextContent('star-health.pdf')
    expect(item).toHaveTextContent('Ready')
    expect(item).toHaveTextContent('42 pages')
  })

  it('shows an error with a Retry that loads the library', async () => {
    let fail = true
    server.use(
      http.get('/api/v1/documents', () =>
        fail ? errorEnvelope(500, 'internal_error', 'Something went wrong on our side.') : HttpResponse.json({ items: [doc({ status: 'ready' })] }),
      ),
      liveStream(),
    )
    const user = userEvent.setup()
    renderWithQuery(<PolicyLibrary />)
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Something went wrong on our side.')
    fail = false
    await user.click(within(alert).getByRole('button', { name: 'Retry' }))
    expect(await screen.findByRole('listitem', { name: /Star Health Comprehensive/ })).toHaveTextContent('Ready')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('keeps the library on screen with a progress bar while it refetches', async () => {
    let slow = false
    server.use(
      http.get('/api/v1/documents', async () => {
        if (slow) await delay('infinite')
        return HttpResponse.json({ items: [doc({ status: 'ready' })] })
      }),
      liveStream(),
    )
    const { client } = renderWithQuery(<PolicyLibrary />)
    await screen.findByRole('listitem', { name: /Star Health Comprehensive/ })
    slow = true
    void client.invalidateQueries({ queryKey: DOCUMENTS_KEY })
    expect(await screen.findByRole('progressbar', { name: 'Updating your policies' })).toBeInTheDocument()
    expect(screen.getByRole('listitem', { name: /Star Health Comprehensive/ })).toBeInTheDocument()
  })

  it('updates statuses live from the stream, without fetching the list again', async () => {
    let lists = 0
    server.use(
      http.get('/api/v1/documents', () => {
        lists += 1
        return HttpResponse.json({ items: [doc({ status: 'uploaded' })] })
      }),
      liveStream(),
    )
    renderWithQuery(<PolicyLibrary />)
    const item = await screen.findByRole('listitem', { name: /Star Health Comprehensive/ })
    expect(item).toHaveTextContent('Waiting to be read')
    await waitFor(() => expect(open).toHaveLength(1))
    push([doc({ status: 'scanning' })])
    await waitFor(() => expect(item).toHaveTextContent('Checking the file'))
    push([doc({ status: 'parsing' })])
    await waitFor(() => expect(item).toHaveTextContent('Reading pages'))
    push([doc({ status: 'indexing' })])
    await waitFor(() => expect(item).toHaveTextContent('Finding sections'))
    push([doc({ status: 'ready', pages: 12 })])
    await waitFor(() => expect(item).toHaveTextContent('Ready'))
    expect(item).toHaveTextContent('12 pages')
    // A policy added elsewhere (another tab) appears too.
    push([doc({ status: 'ready', pages: 12 }), doc({ id: 'document-2', policy_id: 'policy-2', policy_name: 'Family Floater', filename: 'floater.pdf', status: 'parsing' })])
    expect(await screen.findByRole('listitem', { name: /Family Floater/ })).toHaveTextContent('Reading pages')
    expect(lists).toBe(1)
  })

  it('shows why a document failed, and Retry reads it again', async () => {
    const retries: string[] = []
    server.use(
      listed([doc({ status: 'failed', error: UNREADABLE, retryable: true })]),
      liveStream(),
      http.post('/api/v1/documents/:id/retry', async ({ params, request }) => {
        retries.push(String(params.id))
        expect(request.headers.get('X-Requested-With')).toBe('policylens')
        await delay(50)
        return HttpResponse.json({ event_id: 'EVT1', policy_id: 'policy-1', document_id: 'document-1' }, { status: 202 })
      }),
    )
    const user = userEvent.setup()
    renderWithQuery(<PolicyLibrary />)
    const item = await screen.findByRole('listitem', { name: /Star Health Comprehensive/ })
    expect(item).toHaveTextContent("Couldn't read")
    expect(item).toHaveTextContent(UNREADABLE)
    const retry = within(item).getByRole('button', { name: 'Retry reading star-health.pdf' })
    await user.dblClick(retry)
    await waitFor(() => expect(item).toHaveTextContent('Waiting to be read'))
    expect(retries).toEqual(['document-1'])
    expect(item).not.toHaveTextContent(UNREADABLE)
    await waitFor(() => expect(open).toHaveLength(1))
    push([doc({ status: 'ready', pages: 30 })])
    await waitFor(() => expect(item).toHaveTextContent('Ready'))
  })

  it("explains when a retry is refused, and keeps the failure's reason", async () => {
    server.use(
      listed([doc({ status: 'failed', error: UNREADABLE, retryable: true })]),
      liveStream(),
      http.post('/api/v1/documents/:id/retry', () =>
        errorEnvelope(409, 'policy_limit_reached', 'You can keep up to 3 policies at a time. To add another, delete one of them first.'),
      ),
    )
    const user = userEvent.setup()
    renderWithQuery(<PolicyLibrary />)
    const item = await screen.findByRole('listitem', { name: /Star Health Comprehensive/ })
    await user.click(within(item).getByRole('button', { name: /Retry reading/ }))
    expect(await within(item).findByRole('alert')).toHaveTextContent('You can keep up to 3 policies at a time.')
    expect(item).toHaveTextContent(UNREADABLE)
  })

  it('offers no Retry for a file that cannot be read again', async () => {
    const unsafe = "This file was flagged by our virus scan, so it can't be read again. Add a clean copy."
    server.use(listed([doc({ status: 'failed', error: unsafe, retryable: false })]), liveStream())
    renderWithQuery(<PolicyLibrary />)
    const item = await screen.findByRole('listitem', { name: /Star Health Comprehensive/ })
    expect(item).toHaveTextContent(unsafe)
    expect(within(item).queryByRole('button', { name: /Retry/ })).not.toBeInTheDocument()
  })

  it('reconnects when the stream drops, and catches up', async () => {
    server.use(listed([doc({ status: 'parsing' })]), liveStream())
    renderWithQuery(<PolicyLibrary />)
    const item = await screen.findByRole('listitem', { name: /Star Health Comprehensive/ })
    await waitFor(() => expect(open).toHaveLength(1))
    open[0]?.close()
    open = []
    // The next connection's first event is the library as it is now.
    server.use(liveStream([doc({ status: 'ready' })]))
    await waitFor(() => expect(item).toHaveTextContent('Ready'), { timeout: 6000 })
  }, 10_000)
})
