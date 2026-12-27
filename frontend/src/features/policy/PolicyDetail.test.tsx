// Feature 1.14, Policy detail: the policy and its summary in every state (loading, not found, error
// with Retry, empty, data, refetching), needs-review tiles, sources, tabs, rename and delete.
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { delay, http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { errorEnvelope } from '@/mocks/handlers'
import { server } from '@/mocks/server'
import { policy, summary, summaryFields } from '@/test/policyFixtures'
import { renderRoute } from '@/test/router'
import { summaryQuery } from './api'
import PolicyDetailRoute from './PolicyDetailRoute'

const noop = () => {}
const TODAY = new Date()
const READY = policy()
const URL = `/policies/${READY.id}`

function onePolicy(body = READY) {
  return http.get('/api/v1/policies/:id', () => HttpResponse.json(body))
}
function summaries(fields = summaryFields(TODAY, 45)) {
  return http.get('/api/v1/policies/:id/summary', ({ params }) => HttpResponse.json(summary(String(params.id), fields)))
}

const renderDetail = (url = URL) => renderRoute(PolicyDetailRoute, { pattern: '/policies/$policyId', url })
const card = () => screen.getByRole('region', { name: 'Summary' })
const tile = (label: string) => within(card()).getByRole('group', { name: label })

describe('the policy', () => {
  it('shows a skeleton while it loads', async () => {
    server.use(http.get('/api/v1/policies/:id', async () => {
      await delay('infinite')
      return HttpResponse.json({})
    }))
    await renderDetail()
    expect(await screen.findByText('Loading the policy…')).toBeInTheDocument()
  })

  it("says it isn't there for a 404 (unknown or someone else's), without retrying", async () => {
    let calls = 0
    server.use(http.get('/api/v1/policies/:id', () => {
      calls += 1
      return errorEnvelope(404, 'not_found', 'Not found.')
    }))
    await renderDetail()
    expect(await screen.findByRole('heading', { level: 1, name: "We couldn't find this policy" })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Go to your policies' })).toHaveAttribute('href', '/policies')
    expect(calls).toBe(1)
  })

  it('shows an error with a Retry that loads it', async () => {
    let fail = true
    server.use(http.get('/api/v1/policies/:id', () => (fail ? errorEnvelope(503, 'unavailable', 'PolicyLens is busy. Try again.') : HttpResponse.json(READY))), summaries())
    await renderDetail()
    const alert = await screen.findByRole('alert', {}, { timeout: 8000 })
    expect(alert).toHaveTextContent('PolicyLens is busy. Try again.')
    fail = false
    await userEvent.click(within(alert).getByRole('button', { name: 'Retry' }))
    expect(await screen.findByRole('heading', { level: 1, name: 'Arogya Shield Gold' })).toBeInTheDocument()
  }, 15_000)

  it('shows plan name, insurer and period in the header, falling back to the policy’s own name', async () => {
    server.use(onePolicy(), summaries())
    await renderDetail()
    expect(await screen.findByRole('heading', { level: 1, name: 'Arogya Shield Gold' })).toBeInTheDocument()
    const header = screen.getByRole('region', { name: 'Policy' })
    expect(header).toHaveTextContent('Synthetic Health Insurance Ltd')
    await waitFor(() => expect(header).toHaveTextContent(/\d{1,2} \w{3} \d{4} to \d{1,2} \w{3} \d{4}/))
    expect(header).toHaveTextContent('Named “arogya-shield”')
  })
})

describe('header facts', () => {
  it('marks insurer, plan and period that need review, gives each a Source, and leaves waiting end dates unstated', async () => {
    const unsure = new Set(['insurer', 'plan_name', 'policy_period'])
    const fields = summaryFields(TODAY).map((field) => (unsure.has(field.key) ? { ...field, needs_review: true, confidence: 0.4 } : field))
    server.use(onePolicy(policy({ plan_name: null })), summaries(fields))
    await renderDetail()
    const header = await screen.findByRole('region', { name: 'Policy' })
    await waitFor(() => expect(within(header).getAllByText('Needs review')).toHaveLength(3))
    for (const label of ['Insurer', 'Plan name', 'Policy period']) {
      expect(within(header).getByRole('button', { name: `Source for ${label}` })).toBeInTheDocument()
    }
    expect(header.querySelectorAll('.decoration-dotted')).toHaveLength(3)
    await userEvent.click(screen.getByRole('tab', { name: 'Waiting periods' }))
    const waiting = await screen.findByRole('tabpanel', { name: 'Waiting periods' })
    expect(waiting).not.toHaveTextContent(/Ends on/)
    expect(waiting).toHaveTextContent('End date unknown until the policy period is checked')
  })

  it('shows confident facts plainly, with their Source', async () => {
    server.use(onePolicy(), summaries())
    await renderDetail()
    const header = await screen.findByRole('region', { name: 'Policy' })
    await waitFor(() => expect(within(header).getByRole('button', { name: 'Source for Policy period' })).toBeInTheDocument())
    expect(within(header).queryByText('Needs review')).not.toBeInTheDocument()
    expect(within(header).getByRole('button', { name: 'Source for Insurer' })).toBeInTheDocument()
  })
})

describe('the summary card', () => {
  it('shows a skeleton while it loads', async () => {
    server.use(onePolicy(), http.get('/api/v1/policies/:id/summary', async () => {
      await delay('infinite')
      return HttpResponse.json({})
    }))
    await renderDetail()
    expect(await within(await screen.findByRole('region', { name: 'Summary' })).findByText('Loading the summary…')).toBeInTheDocument()
  })

  it('shows every key number with its source quote', async () => {
    server.use(onePolicy(), summaries())
    await renderDetail()
    await screen.findByRole('region', { name: 'Summary' })
    await waitFor(() => expect(tile('Sum insured')).toHaveTextContent('₹5,00,000'))
    expect(tile('Co-pay')).toHaveTextContent('10%')
    expect(tile('Deductible')).toHaveTextContent('None')
    expect(tile('Pre-existing disease waiting period')).toHaveTextContent('36 months')
    expect(tile('No-claim bonus')).toHaveTextContent('10% per claim-free year, up to 50%')
    await userEvent.click(within(tile('Co-pay')).getByRole('button', { name: 'Source for Co-pay' }))
    const source = await screen.findByRole('dialog', { name: 'Source for Co-pay' })
    expect(source).toHaveTextContent('Page 1 · Schedule of Benefits · Clause 5.2')
    expect(source).toHaveTextContent('A co-payment of 10% applies to every admissible claim.')
  })

  it('marks a field that needs review with a label and a dotted underline, and a missing one as not found', async () => {
    const fields = summaryFields(TODAY).map((field) => {
      if (field.key === 'co_pay') return { ...field, needs_review: true, confidence: 0.5 }
      if (field.key === 'deductible') return { ...field, value: null, needs_review: true, confidence: 0, citation: null }
      return field
    })
    server.use(onePolicy(), summaries(fields))
    await renderDetail()
    await screen.findByRole('region', { name: 'Summary' })
    await waitFor(() => expect(tile('Co-pay')).toHaveTextContent('Needs review'))
    expect(tile('Co-pay')).toHaveAccessibleDescription('Needs review')
    expect(tile('Co-pay').querySelector('[data-value]')).toHaveClass('decoration-dotted')
    expect(tile('Sum insured')).not.toHaveTextContent('Needs review')
    expect(tile('Sum insured').querySelector('[data-value]')).not.toHaveClass('decoration-dotted')
    expect(tile('Deductible')).toHaveTextContent('Not found')
    expect(within(tile('Deductible')).queryByRole('button')).not.toBeInTheDocument()
  })

  it('says the policy is still being read when there are no fields yet, or that it failed', async () => {
    server.use(onePolicy(policy({ status: 'processing', plan_name: null })), summaries([]))
    const first = await renderDetail()
    expect(await within(await screen.findByRole('region', { name: 'Summary' })).findByText(/We're still reading this policy/)).toBeInTheDocument()
    first.unmount()
    server.use(onePolicy(policy({ status: 'failed', plan_name: null })), summaries([]))
    const second = await renderDetail()
    expect(await within(await screen.findByRole('region', { name: 'Summary' })).findByText(/We couldn't read this policy/)).toBeInTheDocument()
    second.unmount()
    server.use(onePolicy(policy({ plan_name: null })), summaries([]))
    await renderDetail()
    expect(await within(await screen.findByRole('region', { name: 'Summary' })).findByText(/couldn't find its key numbers/)).toBeInTheDocument()
  })

  it('shows an error with a Retry that loads the summary', async () => {
    let fail = true
    server.use(onePolicy(), http.get('/api/v1/policies/:id/summary', ({ params }) => (fail ? errorEnvelope(500, 'internal', 'Something went wrong on our side.') : HttpResponse.json(summary(String(params.id), summaryFields(TODAY))))))
    await renderDetail()
    const region = await screen.findByRole('region', { name: 'Summary' })
    const alert = await within(region).findByRole('alert', {}, { timeout: 8000 })
    fail = false
    await userEvent.click(within(alert).getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(tile('Sum insured')).toHaveTextContent('₹5,00,000'))
  }, 15_000)

  it('keeps the numbers on screen with a slim bar while they refetch', async () => {
    let gate: Promise<void> | null = null
    server.use(onePolicy(), http.get('/api/v1/policies/:id/summary', async ({ params }) => {
      if (gate) await gate
      return HttpResponse.json(summary(String(params.id), summaryFields(TODAY)))
    }))
    const { client } = await renderDetail()
    await screen.findByRole('region', { name: 'Summary' })
    await waitFor(() => expect(tile('Sum insured')).toHaveTextContent('₹5,00,000'))
    let open = noop
    gate = new Promise<void>((resolve) => (open = resolve))
    await act(async () => {
      void client.invalidateQueries({ queryKey: summaryQuery(READY.id).queryKey })
    })
    expect(await within(card()).findByRole('progressbar', { name: 'Updating the summary' })).toBeInTheDocument()
    expect(tile('Sum insured')).toHaveTextContent('₹5,00,000')
    open()
    await waitFor(() => expect(within(card()).queryByRole('progressbar')).not.toBeInTheDocument())
  })
})

describe('tabs', () => {
  it('switch by click or keyboard, keep the choice in the URL, and filter exclusions', async () => {
    server.use(onePolicy(), summaries())
    const { router } = await renderDetail()
    const tabs = await screen.findByRole('tablist', { name: 'Policy sections' })
    expect(within(tabs).getAllByRole('tab').map((tab) => tab.textContent)).toEqual(['Overview', 'Coverage', 'Exclusions', 'Waiting periods', 'Documents'])
    expect(within(tabs).getByRole('tab', { name: 'Overview' })).toHaveAttribute('aria-selected', 'true')

    await userEvent.click(within(tabs).getByRole('tab', { name: 'Exclusions' }))
    await waitFor(() => expect(router.state.location.search).toEqual({ tab: 'exclusions' }))
    const panel = screen.getByRole('tabpanel', { name: 'Exclusions' })
    await waitFor(() => expect(within(panel).getAllByRole('listitem')).toHaveLength(3))
    await userEvent.type(within(panel).getByRole('searchbox', { name: 'Search exclusions' }), 'obes')
    expect(within(panel).getAllByRole('listitem').map((item) => item.textContent)).toEqual(['Obesity treatmentNot covered under this policy.'])
    await userEvent.clear(within(panel).getByRole('searchbox'))
    await userEvent.type(within(panel).getByRole('searchbox'), 'zzz')
    expect(within(panel).getByText('No exclusion matches “zzz”.')).toBeInTheDocument()

    within(tabs).getByRole('tab', { name: 'Exclusions' }).focus()
    await userEvent.keyboard('{ArrowRight}')
    expect(within(tabs).getByRole('tab', { name: 'Waiting periods' })).toHaveFocus()
    await userEvent.keyboard('{End}')
    expect(within(tabs).getByRole('tab', { name: 'Documents' })).toHaveFocus()
    await userEvent.keyboard('{ArrowRight}')
    expect(within(tabs).getByRole('tab', { name: 'Overview' })).toHaveFocus()
    await userEvent.keyboard('{ArrowLeft}{ArrowLeft}{Enter}')
    const waiting = await screen.findByRole('tabpanel', { name: 'Waiting periods' })
    expect(within(waiting).getByRole('group', { name: 'Pre-existing disease waiting period' })).toHaveTextContent(/Ends on \d{1,2} \w{3} \d{4}/)
  })

  it('opens the tab named in the URL, and Coverage lists the sub-limits', async () => {
    server.use(onePolicy(), summaries())
    await renderDetail(`${URL}?tab=coverage`)
    const panel = await screen.findByRole('tabpanel', { name: 'Coverage' })
    await waitFor(() => expect(panel).toHaveTextContent('Cataract: ₹40,000'))
    expect(within(panel).getByRole('group', { name: 'Room rent limit' })).toBeInTheDocument()
  })

  it('lists the policy’s own documents with their status', async () => {
    const list = {
      items: [
            { id: 'd1', policy_id: READY.id, policy_name: 'arogya-shield', filename: 'arogya.pdf', status: 'ready', error: null, retryable: false, pages: 12, created_at: '2026-12-27T10:00:00Z', updated_at: '2026-12-27T10:00:00Z' },
            { id: 'd2', policy_id: 'other', policy_name: 'other', filename: 'other.pdf', status: 'ready', error: null, retryable: false, pages: 3, created_at: '2026-12-27T10:00:00Z', updated_at: '2026-12-27T10:00:00Z' },
      ],
    }
    server.use(
      onePolicy(),
      summaries(),
      http.get('/api/v1/documents', () => HttpResponse.json(list)),
      // The live stream (1.11) sends the same list once and stays open.
      http.get('/api/v1/documents/events', () => {
        const body = new ReadableStream<Uint8Array>({
          start(controller) {
            controller.enqueue(new TextEncoder().encode(`event: documents\ndata: ${JSON.stringify(list)}\n\n`))
          },
        })
        return new HttpResponse(body, { headers: { 'Content-Type': 'text/event-stream' } })
      }),
    )
    await renderDetail(`${URL}?tab=documents`)
    const panel = await screen.findByRole('tabpanel', { name: 'Documents' })
    await waitFor(() => expect(panel).toHaveTextContent('arogya.pdf'))
    expect(panel).toHaveTextContent('Ready')
    expect(panel).not.toHaveTextContent('other.pdf')
  })
})

async function openRename() {
  await userEvent.click(await screen.findByRole('button', { name: 'Policy actions' }))
  await userEvent.click(await screen.findByRole('menuitem', { name: 'Rename' }))
  return screen.findByRole('dialog', { name: 'Rename policy' })
}

describe('rename', () => {
  it('checks the name, shows a server refusal, and sends one request however often Save is pressed', async () => {
    let patches = 0
    let release = noop
    const held = new Promise<void>((resolve) => (release = resolve))
    let refuse = true
    let current = READY
    server.use(http.get('/api/v1/policies/:id', () => HttpResponse.json(current)), summaries(), http.patch('/api/v1/policies/:id', async ({ request }) => {
      patches += 1
      const { name } = (await request.json()) as { name: string }
      if (refuse) return errorEnvelope(422, 'validation_error', 'That name has characters we can’t keep.')
      await held
      current = { ...READY, name }
      return HttpResponse.json(current)
    }))
    await renderDetail()
    const dialog = await openRename()
    const input = within(dialog).getByRole('textbox', { name: 'Name' })
    expect(input).toHaveValue('arogya-shield')
    await userEvent.clear(input)
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(within(dialog).getByText('Give the policy a name.')).toBeInTheDocument()
    expect(input).toHaveAttribute('aria-invalid', 'true')
    await userEvent.type(input, 'x'.repeat(121))
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(within(dialog).getByText('Use 120 characters or fewer.')).toBeInTheDocument()
    expect(patches).toBe(0)

    await userEvent.clear(input)
    await userEvent.type(input, 'Family cover')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('That name has characters we can’t keep.')
    expect(input).toHaveValue('Family cover')

    refuse = false
    const save = within(dialog).getByRole('button', { name: 'Save' })
    await userEvent.click(save)
    await userEvent.click(save)
    expect(await within(dialog).findByRole('button', { name: 'Saving…' })).toBeDisabled()
    release()
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Rename policy' })).not.toBeInTheDocument())
    expect(patches).toBe(2)
    expect(screen.getByRole('region', { name: 'Policy' })).toHaveTextContent('Named “Family cover”')
    // Focus goes back to the menu button.
    expect(screen.getByRole('button', { name: 'Policy actions' })).toHaveFocus()
  })

  it('returns focus to the menu button when the dialog is cancelled', async () => {
    server.use(onePolicy(), summaries())
    await renderDetail()
    const dialog = await openRename()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Policy actions' })).toHaveFocus())
  })
})

describe('delete', () => {
  it('confirms, shows a failure in place, sends one request, and goes to the library when done', async () => {
    let deletes = 0
    let fail = true
    let release = noop
    const held = new Promise<void>((resolve) => (release = resolve))
    server.use(onePolicy(), summaries(), http.delete('/api/v1/policies/:id', async () => {
      deletes += 1
      if (fail) return errorEnvelope(500, 'internal', 'Something went wrong on our side.')
      await held
      return new HttpResponse(null, { status: 204 })
    }))
    const { router } = await renderDetail()
    await userEvent.click(await screen.findByRole('button', { name: 'Policy actions' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Delete' }))
    const confirm = await screen.findByRole('alertdialog', { name: 'Delete this policy?' })
    expect(within(confirm).getByRole('button', { name: 'Cancel' })).toHaveFocus()
    await userEvent.click(within(confirm).getByRole('button', { name: 'Delete policy' }))
    expect(await within(confirm).findByRole('alert')).toHaveTextContent('Something went wrong on our side.')
    expect(router.state.location.pathname).toBe(URL)

    fail = false
    const button = within(confirm).getByRole('button', { name: 'Delete policy' })
    await userEvent.click(button)
    await userEvent.click(button)
    expect(await within(confirm).findByRole('button', { name: 'Deleting…' })).toBeDisabled()
    release()
    await waitFor(() => expect(router.state.location.pathname).toBe('/policies'))
    expect(deletes).toBe(2)
  })
})
