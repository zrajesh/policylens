import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { delay, http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { EVENT_ID, errorEnvelope } from '@/mocks/handlers'
import { server } from '@/mocks/server'
import { renderWithQuery } from '@/test/render'
import UploadPanel from './UploadPanel'

const pdf = () => new File(['%PDF-1.7 synthetic'], 'sample-policy.pdf', { type: 'application/pdf' })

async function uploadFile() {
  const user = userEvent.setup()
  renderWithQuery(<UploadPanel />)
  expect(screen.getByRole('button', { name: 'Read policy' })).toBeDisabled()
  await user.upload(screen.getByLabelText('Policy PDF'), pdf())
  await user.click(screen.getByRole('button', { name: 'Read policy' }))
  return user
}

describe('UploadPanel', () => {
  it('shows progress while the policy is read', async () => {
    server.use(
      http.post('/api/v1/upload', async () => {
        await delay('infinite')
        return HttpResponse.json({})
      }),
    )
    await uploadFile()
    expect(await screen.findByText('Uploading and reading your policy…')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reading…' })).toBeDisabled()
  })

  it('reports how many sections were read', async () => {
    server.use(http.get('/api/v1/runs/:id', () => HttpResponse.json({ status: 'Completed', output: { ingested: 12 } })))
    await uploadFile()
    expect(await screen.findByText(/sections from/)).toHaveTextContent('Read 12 sections from sample-policy.pdf.')
  })

  it('handles a file with nothing readable (zero sections)', async () => {
    server.use(http.get('/api/v1/runs/:id', () => HttpResponse.json({ status: 'Completed', output: { ingested: 0 } })))
    await uploadFile()
    expect(await screen.findByText(/sections from/)).toHaveTextContent('Read 0 sections')
  })

  it('shows the server error and Retry uploads again', async () => {
    let fail = true
    server.use(
      http.post('/api/v1/upload', () =>
        fail ? errorEnvelope(400, 'bad_request', 'File is not a valid PDF') : HttpResponse.json({ event_id: EVENT_ID }),
      ),
      http.get('/api/v1/runs/:id', () => HttpResponse.json({ status: 'Completed', output: { ingested: 4 } })),
    )
    const user = await uploadFile()
    expect(await screen.findByRole('alert')).toHaveTextContent('File is not a valid PDF')
    fail = false
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText(/sections from/)).toHaveTextContent('Read 4 sections')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('explains a network failure (offline)', async () => {
    server.use(http.post('/api/v1/upload', () => HttpResponse.error()))
    await uploadFile()
    expect(await screen.findByRole('alert')).toHaveTextContent(/couldn.t reach PolicyLens/)
  })

  it('settles on an error when the run status fails, and stays enabled for another try', async () => {
    server.use(http.get('/api/v1/runs/:id', () => errorEnvelope(500, 'internal_error', 'Something went wrong on our side.')))
    await uploadFile()
    expect(await screen.findByRole('alert', {}, { timeout: 4000 })).toHaveTextContent('Something went wrong on our side.')
    expect(screen.getByRole('button', { name: 'Read policy' })).toBeEnabled()
  }, 10_000)

  it('treats a completed run with no output as zero sections', async () => {
    server.use(http.get('/api/v1/runs/:id', () => HttpResponse.json({ status: 'Completed', output: null })))
    await uploadFile()
    expect(await screen.findByText(/sections from/)).toHaveTextContent('Read 0 sections')
  })
})

describe('UploadPanel refusals that a retry cannot fix', () => {
  it.each([
    ['policy_limit_reached', 'You can keep up to 3 policies at a time. To add another, delete your data in the Privacy center and start again.'],
    ['duplicate_document', "You've already added this file."],
  ])('shows what to do instead of Retry for %s', async (code, message) => {
    server.use(http.post('/api/v1/upload', () => errorEnvelope(409, code, message)))
    await uploadFile()
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(message)
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
  })

  it('keeps Retry for an ended session, which a retry does fix', async () => {
    server.use(http.post('/api/v1/upload', () => errorEnvelope(401, 'unauthenticated', 'Your session has ended. Try again to start a new one.')))
    await uploadFile()
    expect(await screen.findByRole('alert')).toHaveTextContent('Try again')
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })
})
