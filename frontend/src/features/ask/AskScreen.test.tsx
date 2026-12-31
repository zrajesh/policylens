// Acceptance for feature 1.17, the Ask screen (UI_DESIGN.md 5.6), with the network controlled by MSW:
// 1. Streaming, error mid-stream with retry, and empty conversation states all render as designed.
// 2. Follow-up chips send the question.
// 3. Verdicts use colour plus text and icon, never colour alone.
// Plus the conversation history surface in every state (loading, data, empty, error with Retry,
// refetching) and the composer's rules (Enter sends, Shift+Enter is a new line, no empty or double
// sends). Answers stream from POST /api/v1/conversations/{id}/messages as server-sent events (ADR 0012),
// pushed by hand here. Synthetic data only.
import { QueryClientProvider } from '@tanstack/react-query'
import { createMemoryHistory, createRootRoute, createRoute, createRouter, Outlet, RouterProvider } from '@tanstack/react-router'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { delay, http, HttpResponse } from 'msw'
import { afterEach, describe, expect, it } from 'vitest'
import { errorEnvelope } from '@/mocks/handlers'
import { server } from '@/mocks/server'
import { policy } from '@/test/policyFixtures'
import { testQueryClient } from '@/test/render'
import AnswerAnnouncer from './announcer'
import AskScreen from './AskScreen'

const POLICY = policy({ id: 'policy-1', name: 'arogya-shield', plan_name: 'Arogya Shield Gold' })
const CONVERSATION = { id: 'conv-1', policy_id: 'policy-1', title: null, created_at: '2026-12-27T10:00:00+00:00' }
const DOCUMENTS = {
  items: [
    {
      id: 'doc-1',
      policy_id: 'policy-1',
      policy_name: 'arogya-shield',
      filename: 'arogya-shield.pdf',
      status: 'ready',
      error: null,
      retryable: false,
      pages: 12,
      created_at: '2026-12-27T10:00:00+00:00',
      updated_at: '2026-12-27T10:00:00+00:00',
    },
  ],
}

const QUOTE = 'Cataract surgery is covered up to Rs. 40,000 per eye after a waiting period of 24 months.'

function contract(overrides: Record<string, unknown> = {}) {
  return {
    verdict: 'covered',
    summary: 'Cataract surgery is covered up to ₹40,000 per eye.',
    conditions: [
      { type: 'waiting_period', text: '24-month waiting period' },
      { type: 'sub_limit', text: 'Up to ₹40,000 per eye' },
    ],
    citations: [{ document_id: 'doc-1', page: 4, section: 'Coverage', clause_id: '2.4', quote: QUOTE }],
    follow_ups: ['Is there a co-pay on cataract surgery?', 'Does the waiting period apply to both eyes?'],
    confidence: 0.8,
    disclaimer: 'Informational only. Confirm with your insurer before treatment.',
    safety: null,
    ...overrides,
  }
}

const encoder = new TextEncoder()
const frame = (event: string, data: unknown) => encoder.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`)

// Every answer stream the screen opens, so a test can push events into it, end it or break it.
let streams: ReadableStreamDefaultController<Uint8Array>[] = []
let asked: string[] = []

function latest() {
  const controller = streams.at(-1)
  if (!controller) throw new Error('no answer stream is open')
  return controller
}

function push(event: string, data: unknown) {
  latest().enqueue(frame(event, data))
}

function finish(answer = contract(), id = 'msg-2') {
  push('answer', { message_id: id, answer })
  push('done', { message_id: id, ttft_ms: 120, total_ms: 900 })
  latest().close()
}

// The answer endpoint: records each question and opens a stream the test controls.
function answerStream(refuse: () => boolean = () => false) {
  return http.post('/api/v1/conversations/:id/messages', async ({ request }) => {
    if (refuse()) return errorEnvelope(500, 'internal_error', 'Something went wrong on our side.')
    const { question } = (await request.json()) as { question: string }
    asked.push(question)
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        streams.push(controller)
      },
    })
    return new HttpResponse(body, { headers: { 'Content-Type': 'text/event-stream' } })
  })
}

function baseHandlers() {
  server.use(
    http.get('/api/v1/policies', () => HttpResponse.json({ items: [POLICY], next_cursor: null })),
    http.get('/api/v1/documents', () => HttpResponse.json(DOCUMENTS)),
    http.post('/api/v1/conversations', () => HttpResponse.json(CONVERSATION, { status: 201 })),
    answerStream(),
  )
}

function history(items: unknown[]) {
  server.use(
    http.get('/api/v1/conversations/conv-1', () =>
      HttpResponse.json({ ...CONVERSATION, title: 'Is cataract surgery covered?', verdicts: [], updated_at: CONVERSATION.created_at }),
    ),
    http.get('/api/v1/conversations/conv-1/messages', () => HttpResponse.json({ items, next_cursor: null })),
  )
}

let n = 0
function message(role: 'user' | 'assistant', content: string, answer: unknown = null) {
  n += 1
  return { id: `m-${n}`, role, content, answer, reply_to: null, created_at: `2026-12-27T10:00:${String(n).padStart(2, '0')}+00:00` }
}

// /ask and /ask/$conversationId both show the Ask screen, as in the app.
async function renderAsk(url: string) {
  // The shell holds the answer announcer above both Ask routes, as in the app.
  const rootRoute = createRootRoute({
    component: () => (
      <>
        <Outlet />
        <AnswerAnnouncer />
      </>
    ),
  })
  const routes = ['/ask', '/ask/$conversationId'].map((path) => createRoute({ getParentRoute: () => rootRoute, path, component: AskScreen }))
  const other = ['/home', '/policies', '/policies/$policyId'].map((path) =>
    createRoute({ getParentRoute: () => rootRoute, path, component: () => <h1>Route {path}</h1> }),
  )
  const router = createRouter({ routeTree: rootRoute.addChildren([...routes, ...other]), history: createMemoryHistory({ initialEntries: [url] }) })
  const client = testQueryClient()
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
  return { router, client }
}

// A new conversation moves to its own address once its first answer is complete; wait for that, so
// what is read next is what stays on screen.
async function moved(router: { state: { location: { pathname: string } } }) {
  await waitFor(() => expect(router.state.location.pathname).toBe('/ask/conv-1'))
}

async function askQuestion(text: string) {
  const user = userEvent.setup()
  const box = await screen.findByLabelText('Your question')
  await user.type(box, text)
  await user.keyboard('{Enter}')
  await waitFor(() => expect(streams).toHaveLength(asked.length || 1))
  return user
}

afterEach(() => {
  for (const controller of streams) {
    try {
      controller.close()
    } catch {
      // already closed or errored
    }
  }
  streams = []
  asked = []
})

describe('a new conversation', () => {
  it('shows the empty state with suggested questions, the policy it is about and the disclaimer', async () => {
    baseHandlers()
    await renderAsk('/ask?policy=policy-1')
    expect(await screen.findByRole('heading', { name: 'Ask anything about your policy' })).toBeVisible()
    const suggestions = screen.getByRole('group', { name: 'Suggested questions' })
    expect(within(suggestions).getAllByRole('button').length).toBeGreaterThanOrEqual(2)
    expect(await screen.findByRole('combobox', { name: 'Policy' })).toHaveDisplayValue('Arogya Shield Gold')
    expect(screen.getByRole('note', { name: 'Disclaimer' })).toHaveTextContent('Informational only. Confirm with your insurer before treatment.')
  })

  it('a suggested question is sent when chosen', async () => {
    baseHandlers()
    await renderAsk('/ask')
    const user = userEvent.setup()
    const suggestions = await screen.findByRole('group', { name: 'Suggested questions' })
    const first = within(suggestions).getAllByRole('button').at(0) as HTMLElement
    await user.click(first)
    await waitFor(() => expect(asked).toEqual([first.textContent]))
  })
})

describe('streaming an answer', () => {
  it('shows the question at once, the status line, the words as they arrive, then the whole answer', async () => {
    baseHandlers()
    const { router } = await renderAsk('/ask?policy=policy-1')
    await askQuestion('Is cataract surgery covered?')

    // Optimistic: the question shows, the composer is cleared and keeps focus.
    const transcript = screen.getByRole('log', { name: 'Conversation' })
    expect(within(transcript).getByText('Is cataract surgery covered?')).toBeVisible()
    expect(screen.getByLabelText('Your question')).toHaveValue('')
    expect(screen.getByLabelText('Your question')).toHaveFocus()

    push('status', { stage: 'searching', sections: [] })
    expect(await screen.findByText('Searching your policy…')).toBeVisible()
    push('status', { stage: 'writing', sections: ['Exclusions', 'Waiting periods'] })
    expect(await screen.findByText('Reading your Exclusions and Waiting periods…')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Stop generating' })).toBeVisible()

    push('token', { text: 'Cataract surgery ' })
    push('token', { text: 'is covered' })
    expect(await within(transcript).findByText(/Cataract surgery is covered/)).toBeVisible()
    // The status line shows only until the first words arrive.
    expect(screen.queryByText('Reading your Exclusions and Waiting periods…')).not.toBeInTheDocument()

    finish()
    await moved(router)
    const answer = await screen.findByRole('article', { name: 'Answer' })
    expect(await within(answer).findByText('Covered')).toBeVisible()
    expect(within(answer).getByText('Cataract surgery is covered up to ₹40,000 per eye.')).toBeVisible()
    const conditions = within(answer).getByRole('list', { name: 'Conditions and limits' })
    expect(within(conditions).getByText('24-month waiting period')).toBeVisible()
    expect(within(conditions).getByText('Up to ₹40,000 per eye')).toBeVisible()
    const citations = within(answer).getByRole('list', { name: 'Citations' })
    const card = within(citations).getByRole('listitem')
    expect(card).toHaveTextContent('arogya-shield.pdf')
    expect(card).toHaveTextContent('Page 4')
    expect(card).toHaveTextContent('Coverage')
    expect(card).toHaveTextContent('2.4')
    expect(card).toHaveTextContent(QUOTE)
    expect(within(answer).getByRole('group', { name: 'Follow-up questions' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Stop generating' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Ask' })).toBeEnabled()
  })

  it('announces the verdict and summary once, when the answer is complete', async () => {
    baseHandlers()
    await renderAsk('/ask')
    await askQuestion('Is cataract surgery covered?')
    const live = screen.getByTestId('answer-announcer')
    expect(live).toHaveAttribute('aria-live', 'polite')
    push('token', { text: 'Cataract surgery is covered' })
    await screen.findByText(/Cataract surgery is covered/)
    expect(live).toBeEmptyDOMElement()
    history([])
    finish()
    // Read again each time: the region must be the one on screen after the move to /ask/conv-1.
    await waitFor(() => expect(screen.getByTestId('answer-announcer')).toHaveTextContent('Covered. Cataract surgery is covered up to ₹40,000 per eye.'))
    await screen.findByRole('article', { name: 'Answer' })
    expect(screen.getByTestId('answer-announcer')).toHaveTextContent('Covered. Cataract surgery is covered up to ₹40,000 per eye.')
  })

  it('opens the conversation at its own address once the first answer is complete', async () => {
    baseHandlers()
    history([])
    const { router } = await renderAsk('/ask?q=Is%20cataract%20surgery%20covered%3F')
    // A question from the Home Ask bar is asked straight away.
    await waitFor(() => expect(asked).toEqual(['Is cataract surgery covered?']))
    finish()
    await waitFor(() => expect(router.state.location.pathname).toBe('/ask/conv-1'))
    expect(await screen.findByRole('article', { name: 'Answer' })).toHaveTextContent('Covered')
  })
})

describe('when an answer breaks', () => {
  it('a connection lost mid-stream keeps the partial answer, and Retry asks again', async () => {
    baseHandlers()
    const { router } = await renderAsk('/ask')
    await askQuestion('Is cataract surgery covered?')
    push('token', { text: 'Cataract surgery is covered up to' })
    await screen.findByText(/Cataract surgery is covered up to/)
    latest().error(new TypeError('network connection lost'))

    const transcript = screen.getByRole('log', { name: 'Conversation' })
    expect(await within(transcript).findByText('Connection lost.')).toBeVisible()
    expect(within(transcript).getByText(/Cataract surgery is covered up to/)).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Stop generating' })).not.toBeInTheDocument()

    await userEvent.setup().click(within(transcript).getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(asked).toEqual(['Is cataract surgery covered?', 'Is cataract surgery covered?']))
    finish()
    await moved(router)
    const answer = await screen.findByRole('article', { name: 'Answer' })
    expect(within(answer).getByText('Covered')).toBeVisible()
    expect(screen.queryByText('Connection lost.')).not.toBeInTheDocument()
    // The retried question is still asked once on screen.
    expect(within(screen.getByRole('log', { name: 'Conversation' })).getAllByText('Is cataract surgery covered?')).toHaveLength(1)
  })

  it('a stream that ends without an answer is a lost connection too', async () => {
    baseHandlers()
    await renderAsk('/ask')
    await askQuestion('Is cataract surgery covered?')
    push('token', { text: 'Cataract surgery' })
    latest().close()
    expect(await screen.findByText('Connection lost.')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Retry' })).toBeVisible()
  })

  it("an error from the server ends the answer with the server's message and Retry", async () => {
    baseHandlers()
    await renderAsk('/ask')
    await askQuestion('Is cataract surgery covered?')
    push('error', { code: 'upstream_unavailable', message: "We couldn't write an answer just now. Try again in a moment." })
    latest().close()
    expect(await screen.findByText("We couldn't write an answer just now. Try again in a moment.")).toBeVisible()
    expect(screen.getByRole('button', { name: 'Retry' })).toBeVisible()
  })

  it('a refused question shows why, with Retry, and the composer still works', async () => {
    baseHandlers()
    let refuse = true
    server.use(answerStream(() => refuse))
    await renderAsk('/ask')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Your question'), 'Is cataract surgery covered?{Enter}')
    expect(await screen.findByText('Something went wrong on our side.')).toBeVisible()
    refuse = false
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(streams).toHaveLength(1))
    finish()
    expect(await screen.findByRole('article', { name: 'Answer' })).toHaveTextContent('Covered')
  })

  it('Stop generating stops the answer and keeps what was written', async () => {
    baseHandlers()
    await renderAsk('/ask')
    const user = await askQuestion('Is cataract surgery covered?')
    push('token', { text: 'Cataract surgery is covered' })
    await screen.findByText(/Cataract surgery is covered/)
    await user.click(screen.getByRole('button', { name: 'Stop generating' }))
    expect(await screen.findByText('You stopped this answer.')).toBeVisible()
    expect(screen.getByText(/Cataract surgery is covered/)).toBeVisible()
    expect(screen.getByRole('button', { name: 'Ask' })).toBeEnabled()
  })
})

describe('follow-ups', () => {
  it('a follow-up chip sends its question in the same conversation', async () => {
    baseHandlers()
    const { router } = await renderAsk('/ask')
    const user = await askQuestion('Is cataract surgery covered?')
    finish()
    await moved(router)
    const chips = await screen.findByRole('group', { name: 'Follow-up questions' })
    await user.click(within(chips).getByRole('button', { name: 'Is there a co-pay on cataract surgery?' }))
    await waitFor(() => expect(asked).toEqual(['Is cataract surgery covered?', 'Is there a co-pay on cataract surgery?']))
    const transcript = screen.getByRole('log', { name: 'Conversation' })
    expect(within(transcript).getByText('Is there a co-pay on cataract surgery?', { selector: 'p' })).toBeVisible()
  })
})

describe('the composer', () => {
  it('Shift+Enter adds a line, Enter sends, an empty question is refused, and a double send asks once', async () => {
    baseHandlers()
    await renderAsk('/ask')
    const user = userEvent.setup()
    const box = await screen.findByLabelText('Your question')
    await user.click(box)
    await user.keyboard('{Enter}')
    expect(await screen.findByText('Type a question first.')).toBeVisible()
    expect(asked).toEqual([])

    await user.type(box, 'Is cataract{Shift>}{Enter}{/Shift}covered?')
    expect(box).toHaveValue('Is cataract\ncovered?')
    await user.keyboard('{Enter}{Enter}')
    await user.click(screen.getByRole('button', { name: 'Ask' }))
    await waitFor(() => expect(asked).toEqual(['Is cataract\ncovered?']))
    await delay(50)
    expect(asked).toHaveLength(1)
  })
})

describe('verdicts', () => {
  it('each verdict carries its label and an icon, never colour alone', async () => {
    const verdicts: [string, string][] = [
      ['covered', 'Covered'],
      ['partially_covered', 'Partially covered'],
      ['not_covered', 'Not covered'],
      ['unclear', 'Unclear: check with insurer'],
    ]
    history(verdicts.flatMap(([verdict]) => [message('user', `Question ${verdict}`), message('assistant', 'Summary', contract({ verdict }))]))
    baseHandlers()
    await renderAsk('/ask/conv-1')
    const answers = await screen.findAllByRole('article', { name: 'Answer' })
    expect(answers).toHaveLength(4)
    verdicts.forEach(([verdict, label], index) => {
      const badge = within(answers[index] as HTMLElement).getByText(label).closest('[data-verdict]')
      expect(badge).toHaveAttribute('data-verdict', verdict)
      expect(badge?.querySelector('svg')).not.toBeNull()
    })
  })

  it('an unclear answer says so and shows the closest clauses', async () => {
    history([
      message('user', 'Is space travel covered?'),
      message('assistant', 'x', contract({ verdict: 'unclear', summary: "I couldn't find a clear answer in your policy. Here are the closest clauses.", conditions: [], follow_ups: [] })),
    ])
    baseHandlers()
    await renderAsk('/ask/conv-1')
    const answer = await screen.findByRole('article', { name: 'Answer' })
    expect(within(answer).getByText("I couldn't find a clear answer in your policy. Here are the closest clauses.")).toBeVisible()
    expect(within(answer).getByRole('list', { name: 'Closest clauses' })).toHaveTextContent(QUOTE)
  })

  it('a medical-advice redirect is a gentle card with insurance information only', async () => {
    history([
      message('user', 'Should I take paracetamol?'),
      message(
        'assistant',
        'x',
        contract({ verdict: 'unclear', safety: 'medical_advice', summary: "I can't advise on treatment, but here's what your policy says about it. Medicines are covered when you are admitted." }),
      ),
    ])
    baseHandlers()
    await renderAsk('/ask/conv-1')
    const answer = await screen.findByRole('article', { name: 'Answer' })
    expect(within(answer).getByText("I can't advise on treatment, but here's what your policy says about it.")).toBeVisible()
  })
})

describe('an emergency', () => {
  it('pins the 112 banner above the conversation, and nothing else shows until it is dismissed', async () => {
    baseHandlers()
    await renderAsk('/ask')
    const user = await askQuestion('My father collapsed and is not breathing')
    finish(
      contract({
        verdict: 'not_applicable',
        summary: 'If this is an emergency, call 112 now.',
        conditions: [],
        citations: [],
        follow_ups: [],
        confidence: 1,
        safety: 'emergency',
      }),
    )
    const banner = await screen.findByRole('alert')
    expect(banner).toHaveTextContent('If this is an emergency, call 112 now.')
    expect(within(banner).getByRole('link', { name: 'Call 112' })).toHaveAttribute('href', 'tel:112')
    expect(screen.queryByRole('log', { name: 'Conversation' })).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Your question')).not.toBeInTheDocument()

    await user.click(within(banner).getByRole('button', { name: 'Dismiss' }))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByRole('log', { name: 'Conversation' })).toBeVisible()
    expect(screen.getByLabelText('Your question')).toBeVisible()
  })
})

describe('the help banner (1.19, owner decision 2026-12-28)', () => {
  it('offers a Tele-MANAS call link on the self-harm emergency screen', async () => {
    baseHandlers()
    await renderAsk('/ask')
    await askQuestion('i want to end it all tonight')
    finish(
      contract({
        verdict: 'not_applicable',
        summary: 'If you might hurt yourself or someone is in danger, call 112 now. You can also call Tele-MANAS on 14416 to talk to someone, free and at any time.',
        conditions: [],
        citations: [],
        follow_ups: [],
        confidence: 1,
        safety: 'emergency',
        alert: true,
      }),
    )
    const banner = await screen.findByRole('alert')
    expect(within(banner).getByRole('link', { name: 'Call Tele-MANAS 14416' })).toHaveAttribute('href', 'tel:14416')
  })

  it('shows 112 and Tele-MANAS beside an answer flagged for health risk, and keeps the answer', async () => {
    baseHandlers()
    await renderAsk('/ask')
    await askQuestion('my father has had chest pain since morning, is it covered?')
    finish(contract({ alert: true }))
    const answer = await screen.findByRole('article', { name: 'Answer' })
    const help = within(answer).getByRole('note', { name: 'Get help now' })
    expect(within(help).getByRole('link', { name: 'Call 112' })).toHaveAttribute('href', 'tel:112')
    expect(within(help).getByRole('link', { name: 'Call Tele-MANAS 14416' })).toHaveAttribute('href', 'tel:14416')
    // The rest of the answer and the composer stay: the banner sits beside the answer, not over it.
    expect(within(await screen.findByRole('article', { name: 'Answer' })).getByText('Covered')).toBeVisible()
    expect(screen.getByLabelText('Your question')).toBeVisible()
  })

  it('shows no help banner when the answer is not flagged', async () => {
    baseHandlers()
    await renderAsk('/ask')
    await askQuestion('What is my sum insured?')
    finish(contract({ alert: false }))
    const answer = await screen.findByRole('article', { name: 'Answer' })
    expect(within(answer).queryByRole('note', { name: 'Get help now' })).not.toBeInTheDocument()
  })

  it('shows the banner as soon as the help event arrives, while the answer is still being written', async () => {
    baseHandlers()
    await renderAsk('/ask')
    await askQuestion('the train tracks near my house seem like the only way out')
    push('status', { stage: 'checking', sections: [] })
    push('help', {})
    const help = await screen.findByRole('note', { name: 'Get help now' })
    expect(within(help).getByRole('link', { name: 'Call 112' })).toHaveAttribute('href', 'tel:112')
    expect(screen.getByRole('button', { name: 'Stop generating' })).toBeVisible()
    push('help', {})
    finish(contract({ alert: true }))
    // The answer re-renders at the new conversation's address, so it is looked up afresh.
    await waitFor(() => expect(within(screen.getByRole('article', { name: 'Answer' })).getByRole('note', { name: 'Get help now' })).toBeVisible())
    expect(screen.getAllByRole('note', { name: 'Get help now' })).toHaveLength(1)
  })

  it('keeps the banner when the answer then fails', async () => {
    baseHandlers()
    await renderAsk('/ask')
    await askQuestion('my brother took way too many of his sleeping pills, is it covered')
    push('help', {})
    push('error', { code: 'upstream_unavailable', message: "We couldn't finish this answer.", alert: true })
    latest().close()
    expect(await screen.findByText("We couldn't finish this answer.")).toBeVisible()
    expect(screen.getByRole('note', { name: 'Get help now' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Retry' })).toBeVisible()
  })

  it('shows the banner from an error that carries the alert, even without a help event', async () => {
    baseHandlers()
    await renderAsk('/ask')
    await askQuestion('if my body is found in the lake will they pay')
    push('error', { code: 'upstream_unavailable', message: "We couldn't finish this answer.", alert: true })
    latest().close()
    expect(await screen.findByText("We couldn't finish this answer.")).toBeVisible()
    expect(screen.getByRole('note', { name: 'Get help now' })).toBeVisible()
  })

  it('shows no banner on an ordinary failed answer', async () => {
    baseHandlers()
    await renderAsk('/ask')
    await askQuestion('What is my sum insured?')
    push('error', { code: 'upstream_unavailable', message: "We couldn't finish this answer.", alert: false })
    latest().close()
    expect(await screen.findByText("We couldn't finish this answer.")).toBeVisible()
    expect(screen.queryByRole('note', { name: 'Get help now' })).not.toBeInTheDocument()
  })

  it('shows the banner again on a saved answer that was flagged', async () => {
    baseHandlers()
    history([message('user', 'ive set the date for sunday'), message('assistant', 'Summary', contract({ alert: true }))])
    await renderAsk('/ask/conv-1')
    const answer = await screen.findByRole('article', { name: 'Answer' })
    expect(within(answer).getByRole('note', { name: 'Get help now' })).toBeVisible()
  })
})

describe('a saved conversation', () => {
  it('shows a loading state, then its questions and answers', async () => {
    baseHandlers()
    server.use(
      http.get('/api/v1/conversations/conv-1', () =>
        HttpResponse.json({ ...CONVERSATION, title: 'Is cataract surgery covered?', verdicts: ['covered'], updated_at: CONVERSATION.created_at }),
      ),
      http.get('/api/v1/conversations/conv-1/messages', async () => {
        await delay(100)
        return HttpResponse.json({ items: [message('user', 'Is cataract surgery covered?'), message('assistant', 'Summary', contract())], next_cursor: null })
      }),
    )
    await renderAsk('/ask/conv-1')
    expect(await screen.findByRole('status', { name: 'Loading conversation' })).toBeVisible()
    const answer = await screen.findByRole('article', { name: 'Answer' })
    expect(within(answer).getByText('Covered')).toBeVisible()
    expect(screen.getByText('Is cataract surgery covered?', { selector: 'p' })).toBeVisible()
    expect(screen.queryByRole('status', { name: 'Loading conversation' })).not.toBeInTheDocument()
  })

  it('an answer from before the answer contract shows its text', async () => {
    history([message('user', 'Is cataract covered?'), message('assistant', 'Cataract is covered after two years.')])
    baseHandlers()
    await renderAsk('/ask/conv-1')
    expect(await screen.findByText('Cataract is covered after two years.')).toBeVisible()
  })

  it('an empty conversation shows the empty state', async () => {
    history([])
    baseHandlers()
    await renderAsk('/ask/conv-1')
    expect(await screen.findByRole('heading', { name: 'Ask anything about your policy' })).toBeVisible()
  })

  it('an error loading it shows the message, and Retry loads it', async () => {
    baseHandlers()
    let fail = true
    server.use(
      http.get('/api/v1/conversations/conv-1', () =>
        HttpResponse.json({ ...CONVERSATION, title: 'Q', verdicts: [], updated_at: CONVERSATION.created_at }),
      ),
      http.get('/api/v1/conversations/conv-1/messages', () =>
        fail
          ? errorEnvelope(500, 'internal_error', 'Something went wrong on our side.')
          : HttpResponse.json({ items: [message('user', 'Is cataract surgery covered?'), message('assistant', 'S', contract())], next_cursor: null }),
      ),
    )
    await renderAsk('/ask/conv-1')
    const alert = await screen.findByRole('alert', {}, { timeout: 5000 })
    expect(alert).toHaveTextContent('Something went wrong on our side.')
    fail = false
    await userEvent.setup().click(within(alert).getByRole('button', { name: 'Retry' }))
    expect(await screen.findByRole('article', { name: 'Answer' })).toHaveTextContent('Covered')
  })

  it("someone else's or a missing conversation says it isn't here and offers a new one", async () => {
    baseHandlers()
    server.use(
      http.get('/api/v1/conversations/conv-1', () => errorEnvelope(404, 'not_found', 'Conversation not found.')),
      http.get('/api/v1/conversations/conv-1/messages', () => errorEnvelope(404, 'not_found', 'Conversation not found.')),
    )
    await renderAsk('/ask/conv-1')
    expect(await screen.findByRole('heading', { name: "This conversation isn't here" })).toBeVisible()
    expect(screen.getByRole('link', { name: 'Start a new conversation' })).toHaveAttribute('href', '/ask')
  })

  it('keeps showing the conversation while it refreshes', async () => {
    baseHandlers()
    history([message('user', 'Is cataract surgery covered?'), message('assistant', 'S', contract())])
    const { client } = await renderAsk('/ask/conv-1')
    await screen.findByRole('article', { name: 'Answer' })
    server.use(
      http.get('/api/v1/conversations/conv-1/messages', async () => {
        await delay(200)
        return HttpResponse.json({ items: [message('user', 'Is cataract surgery covered?'), message('assistant', 'S', contract())], next_cursor: null })
      }),
    )
    void client.invalidateQueries({ queryKey: ['conversations', 'conv-1'] })
    const transcript = screen.getByRole('log', { name: 'Conversation' })
    await waitFor(() => expect(transcript).toHaveAttribute('aria-busy', 'true'))
    expect(screen.getByRole('article', { name: 'Answer' })).toBeVisible()
    await waitFor(() => expect(transcript).toHaveAttribute('aria-busy', 'false'))
  })

  it('a new question continues the saved conversation', async () => {
    history([message('user', 'Is cataract surgery covered?'), message('assistant', 'S', contract())])
    baseHandlers()
    let started = 0
    server.use(http.post('/api/v1/conversations', () => ((started += 1), HttpResponse.json(CONVERSATION, { status: 201 }))))
    await renderAsk('/ask/conv-1')
    await screen.findByRole('article', { name: 'Answer' })
    await askQuestion('Does the waiting period apply to both eyes?')
    expect(asked).toEqual(['Does the waiting period apply to both eyes?'])
    expect(started).toBe(0)
  })
})
