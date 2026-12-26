import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { delay, http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { errorEnvelope, sampleSession } from '@/mocks/handlers'
import { server } from '@/mocks/server'
import { renderWithQuery } from '@/test/render'
import { SESSION_KEY } from './api'
import YourData from './YourData'

async function openDialog() {
  const user = userEvent.setup()
  const rendered = renderWithQuery(<YourData />)
  await user.click(screen.getByRole('button', { name: 'Delete my data' }))
  const dialog = await screen.findByRole('dialog', { name: 'Delete all your data?' })
  return { user, dialog, ...rendered }
}

describe('YourData', () => {
  it('says when the data is deleted, using the session', async () => {
    renderWithQuery(<YourData />)
    expect(await screen.findByText(/deleted on 2 January 2027/)).toBeInTheDocument()
  })

  it('asks for confirmation with focus on Cancel, and Cancel sends nothing', async () => {
    let deletes = 0
    server.use(
      http.delete('/api/v1/session', () => {
        deletes += 1
        return new HttpResponse(null, { status: 204 })
      }),
    )
    const { user, dialog } = await openDialog()
    expect(dialog).toHaveTextContent("This permanently deletes your policies, conversations and extracted data. This can't be undone.")
    expect(within(dialog).getByRole('button', { name: 'Cancel' })).toHaveFocus()
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Delete my data' })).toHaveFocus()
    expect(deletes).toBe(0)
  })

  it('blocks a second request while deleting and labels the button', async () => {
    let deletes = 0
    server.use(
      http.delete('/api/v1/session', async () => {
        deletes += 1
        await delay('infinite')
        return new HttpResponse(null, { status: 204 })
      }),
    )
    const { user, dialog } = await openDialog()
    await user.dblClick(within(dialog).getByRole('button', { name: 'Delete everything' }))
    const pending = await within(dialog).findByRole('button', { name: 'Deleting…' })
    expect(pending).toBeDisabled()
    expect(within(dialog).getByRole('button', { name: 'Cancel' })).toBeDisabled()
    await user.keyboard('{Escape}')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(deletes).toBe(1)
  })

  it('deletes, clears the cache, starts a fresh session and announces it', async () => {
    const calls: string[] = []
    server.use(
      http.delete('/api/v1/session', ({ request }) => {
        calls.push(`DELETE ${request.headers.get('X-Requested-With')}`)
        return new HttpResponse(null, { status: 204 })
      }),
      http.post('/api/v1/session', () => {
        calls.push('POST')
        return HttpResponse.json({ ...sampleSession, expires_at: '2027-01-09T10:00:00+00:00' }, { status: 201 })
      }),
    )
    const { user, dialog, client } = await openDialog()
    await waitFor(() => expect(calls).toEqual(['POST']))
    client.setQueryData(['runs', 'old-event'], { status: 'Completed', output: { answer: 'old answer' } })
    await user.click(within(dialog).getByRole('button', { name: 'Delete everything' }))

    expect(await screen.findByRole('status')).toHaveTextContent('Your data was deleted.')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(calls).toEqual(['POST', 'DELETE policylens', 'POST'])
    expect(client.getQueryData(['runs', 'old-event'])).toBeUndefined()
    expect(client.getQueryData(SESSION_KEY)).toMatchObject({ expires_at: '2027-01-09T10:00:00+00:00' })
    expect(await screen.findByText(/deleted on 9 January 2027/)).toBeInTheDocument()
  })

  it('shows the server error with a Retry that works', async () => {
    let fail = true
    server.use(
      http.delete('/api/v1/session', () =>
        fail ? errorEnvelope(502, 'upstream_error', 'Could not reach the vector store') : new HttpResponse(null, { status: 204 }),
      ),
    )
    const { user, dialog } = await openDialog()
    await user.click(within(dialog).getByRole('button', { name: 'Delete everything' }))
    const alert = await within(dialog).findByRole('alert')
    expect(alert).toHaveTextContent('Could not reach the vector store')
    expect(within(dialog).getByRole('button', { name: 'Delete everything' })).toBeEnabled()
    fail = false
    await user.click(within(alert).getByRole('button', { name: 'Retry' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Your data was deleted.')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('opens clean after an earlier error', async () => {
    server.use(http.delete('/api/v1/session', () => errorEnvelope(500, 'internal_error', 'Something went wrong on our side.')))
    const { user, dialog } = await openDialog()
    await user.click(within(dialog).getByRole('button', { name: 'Delete everything' }))
    await within(dialog).findByRole('alert')
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await user.click(screen.getByRole('button', { name: 'Delete my data' }))
    const reopened = await screen.findByRole('dialog')
    expect(within(reopened).queryByRole('alert')).not.toBeInTheDocument()
  })
})
