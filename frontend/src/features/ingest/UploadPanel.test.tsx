import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { delay, http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { EVENT_ID, errorEnvelope, sampleTicket } from '@/mocks/handlers'
import { server } from '@/mocks/server'
import { renderWithQuery } from '@/test/render'
import { timeouts } from '@/lib/api'
import { LINK_LIFETIME_MS, linkLeftMs, putTimeoutMs, sha256Hex, uploadTimeouts } from './api'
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
      http.post('/api/v1/documents/:id/complete', async () => {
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
      http.post('/api/v1/documents/:id/complete', () =>
        fail
          ? errorEnvelope(422, 'hash_mismatch', "The file changed on the way: its checksum doesn't match the file you chose. Upload it again.")
          : HttpResponse.json({ event_id: EVENT_ID, policy_id: 'policy-1', document_id: 'document-1' }, { status: 202 }),
      ),
      http.get('/api/v1/runs/:id', () => HttpResponse.json({ status: 'Completed', output: { ingested: 4 } })),
    )
    const user = await uploadFile()
    expect(await screen.findByRole('alert')).toHaveTextContent('checksum')
    fail = false
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText(/sections from/)).toHaveTextContent('Read 4 sections')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('after the file was added but could not be read, Retry reads the same document again and adds no policy', async () => {
    const calls: string[] = []
    let runs = 0
    server.use(
      http.post('/api/v1/policies', () => {
        calls.push('create policy')
        return HttpResponse.json({ id: 'policy-1', name: 'sample-policy', status: 'processing' }, { status: 201 })
      }),
      http.post('/api/v1/documents/:id/retry', ({ params }) => {
        calls.push(`retry ${String(params.id)}`)
        return HttpResponse.json({ event_id: 'RETRYEVENT0001', policy_id: 'policy-1', document_id: 'document-1' }, { status: 202 })
      }),
      http.get('/api/v1/runs/:id', ({ params }) => {
        runs += 1
        return params.id === EVENT_ID
          ? HttpResponse.json({ status: 'Failed', output: { message: "We couldn't read this file. It may be scanned at low quality. Try a clearer copy." } })
          : HttpResponse.json({ status: 'Completed', output: { ingested: 5 } })
      }),
    )
    const user = await uploadFile()
    expect(await screen.findByRole('alert')).toHaveTextContent('Try a clearer copy')
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText(/sections from/)).toHaveTextContent('Read 5 sections')
    expect(calls).toEqual(['create policy', 'retry document-1'])
    expect(runs).toBeGreaterThanOrEqual(2)
  })

  it('explains a network failure (offline)', async () => {
    server.use(http.post('/api/v1/policies', () => HttpResponse.error()))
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
    ['policy_limit_reached', 'You can keep up to 3 policies at a time. To add another, delete one of them first.'],
    ['duplicate_document', "You've already added this file."],
    ['not_a_pdf', 'Only PDF files can be added. Choose the policy document as a PDF.'],
    ['file_too_large', 'This file is 30 MB. Files can be up to 25 MB.'],
  ])('shows what to do instead of Retry for %s', async (code, message) => {
    server.use(http.post('/api/v1/policies/:id/documents', () => errorEnvelope(code === 'file_too_large' ? 413 : code === 'not_a_pdf' ? 422 : 409, code, message)))
    await uploadFile()
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(message)
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
  })

  it('keeps Retry for an ended session, which a retry does fix', async () => {
    server.use(http.post('/api/v1/policies', () => errorEnvelope(401, 'unauthenticated', 'Your session has ended. Try again to start a new one.')))
    await uploadFile()
    expect(await screen.findByRole('alert')).toHaveTextContent('Try again')
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })
})

describe('UploadPanel direct upload', () => {
  it('declares the file with its SHA-256, PUTs it to storage with only the signed headers, then completes', async () => {
    const seen: string[] = []
    let declared: Record<string, unknown> = {}
    let put: { headers: Headers; body: string } | null = null
    server.use(
      http.post('/api/v1/policies', async ({ request }) => {
        seen.push(`create:${((await request.json()) as { name: string }).name}`)
        return HttpResponse.json({ id: 'policy-1' }, { status: 201 })
      }),
      http.post('/api/v1/policies/:id/documents', async ({ request, params }) => {
        seen.push(`declare:${String(params.id)}`)
        declared = (await request.json()) as Record<string, unknown>
        return HttpResponse.json(sampleTicket, { status: 201 })
      }),
      http.put('/_sim/storage/*', async ({ request }) => {
        seen.push('put')
        put = { headers: request.headers, body: await request.text() }
        return new HttpResponse(null, { status: 200 })
      }),
      http.post('/api/v1/documents/:id/complete', ({ params }) => {
        seen.push(`complete:${String(params.id)}`)
        return HttpResponse.json({ event_id: EVENT_ID, policy_id: 'policy-1', document_id: 'document-1' }, { status: 202 })
      }),
    )
    await uploadFile()
    expect(await screen.findByText(/sections from/)).toBeInTheDocument()
    expect(seen).toEqual(['create:sample-policy', 'declare:policy-1', 'put', 'complete:document-1'])
    expect(declared).toEqual({
      filename: 'sample-policy.pdf',
      size_bytes: 18,
      sha256: await sha256Hex(pdf()),
      content_type: 'application/pdf',
    })
    expect(put!.body).toBe('%PDF-1.7 synthetic')
    expect(put!.headers.get('content-type')).toBe('application/pdf')
    expect(put!.headers.get('x-requested-with')).toBeNull()
  })

  it('computes the standard SHA-256 hex digest', async () => {
    expect(await sha256Hex(new Blob(['abc']))).toBe('ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')
  })

  it('explains a failed PUT to storage and Retry resumes the same upload without adding a policy', async () => {
    let failPut = true
    let created = 0
    const deleted: string[] = []
    const completed: string[] = []
    server.use(
      http.post('/api/v1/policies', () => {
        created += 1
        return HttpResponse.json({ id: 'policy-1' }, { status: 201 })
      }),
      http.put('/_sim/storage/*', () => (failPut ? HttpResponse.error() : new HttpResponse(null, { status: 200 }))),
      http.post('/api/v1/documents/:id/complete', ({ params }) => {
        completed.push(String(params.id))
        return failPut
          ? errorEnvelope(409, 'upload_missing', "We haven't received the file yet.")
          : HttpResponse.json({ event_id: EVENT_ID, policy_id: 'policy-1', document_id: 'document-1' }, { status: 202 })
      }),
      http.delete('/api/v1/policies/:id', ({ params }) => {
        deleted.push(String(params.id))
        return new HttpResponse(null, { status: 204 })
      }),
      http.get('/api/v1/runs/:id', () => HttpResponse.json({ status: 'Completed', output: { ingested: 3 } })),
    )
    const user = await uploadFile()
    expect(await screen.findByRole('alert')).toHaveTextContent("We couldn't upload the file")
    expect(deleted).toEqual([])
    failPut = false
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText(/sections from/)).toHaveTextContent('Read 3 sections')
    expect(created).toBe(1)
    expect(completed).toEqual(['document-1'])
  })

  it('a lost complete response is resumed on Retry and never deletes the kept policy', async () => {
    let lose = true
    const deleted: string[] = []
    let declared = 0
    server.use(
      http.post('/api/v1/policies/:id/documents', () => {
        declared += 1
        return HttpResponse.json(sampleTicket, { status: 201 })
      }),
      http.post('/api/v1/documents/:id/complete', () =>
        lose ? HttpResponse.error() : HttpResponse.json({ event_id: null, policy_id: 'policy-1', document_id: 'document-1' }, { status: 202 }),
      ),
      http.delete('/api/v1/policies/:id', ({ params }) => {
        deleted.push(String(params.id))
        return new HttpResponse(null, { status: 204 })
      }),
    )
    const user = await uploadFile()
    expect(await screen.findByRole('alert')).toHaveTextContent(/couldn.t reach PolicyLens/)
    lose = false
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText(/Added sample-policy\.pdf/)).toHaveTextContent("We're reading it now.")
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(deleted).toEqual([])
    expect(declared).toBe(1)
  })

  it.each([
    ['a non-PDF', new File(['plain text'], 'notes.txt', { type: 'text/plain' }), 422, /Only PDF files/],
    ['another PDF', new File(['%PDF-1.7 another synthetic'], 'other-policy.pdf', { type: 'application/pdf' }), 202, /Added other-policy\.pdf|sections from/],
  ])('after a lost complete response, choosing %s never renames, reuses or deletes the policy that may hold the first file', async (_, other, outcome, shown) => {
    let lose = true
    let created = 0
    const touched: string[] = []
    const declaredOn: string[] = []
    server.use(
      http.post('/api/v1/policies', () => {
        created += 1
        return HttpResponse.json({ id: `policy-${created}` }, { status: 201 })
      }),
      http.patch('/api/v1/policies/:id', ({ params }) => {
        touched.push(`PATCH ${String(params.id)}`)
        return HttpResponse.json({ id: String(params.id) })
      }),
      http.delete('/api/v1/policies/:id', ({ params }) => {
        touched.push(`DELETE ${String(params.id)}`)
        return new HttpResponse(null, { status: 204 })
      }),
      http.post('/api/v1/policies/:id/documents', ({ params }) => {
        declaredOn.push(String(params.id))
        if (outcome === 422 && declaredOn.length > 1) {
          return errorEnvelope(422, 'not_a_pdf', 'Only PDF files can be added. Choose the policy document as a PDF.')
        }
        return HttpResponse.json({ ...sampleTicket, policy_id: String(params.id) }, { status: 201 })
      }),
      http.post('/api/v1/documents/:id/complete', () =>
        lose ? HttpResponse.error() : HttpResponse.json({ event_id: EVENT_ID, policy_id: 'policy-2', document_id: 'document-1' }, { status: 202 }),
      ),
    )
    await uploadFile()
    expect(await screen.findByRole('alert')).toHaveTextContent(/couldn.t reach PolicyLens/)
    lose = false
    // As in a browser whose picker shows all files: the input's accept filter isn't applied.
    const user = userEvent.setup({ applyAccept: false })
    await user.upload(screen.getByLabelText('Policy PDF'), other)
    await user.click(screen.getByRole('button', { name: 'Read policy' }))
    expect(await screen.findByText(shown)).toBeInTheDocument()
    expect(declaredOn).toEqual(['policy-1', 'policy-2'])
    expect(touched.filter((t) => t.endsWith('policy-1'))).toEqual([])
  })

  it('never deletes a policy that already holds the file it reports as a duplicate', async () => {
    const deleted: string[] = []
    server.use(
      http.post('/api/v1/documents/:id/complete', () =>
        HttpResponse.json(
          {
            error: {
              code: 'duplicate_document',
              message: "You've already added this file.",
              request_id: 'r',
              details: { policy_id: 'policy-1', document_id: 'document-0' },
            },
          },
          { status: 409 },
        ),
      ),
      http.delete('/api/v1/policies/:id', ({ params }) => {
        deleted.push(String(params.id))
        return new HttpResponse(null, { status: 204 })
      }),
    )
    await uploadFile()
    expect(await screen.findByRole('alert')).toHaveTextContent("You've already added this file.")
    expect(deleted).toEqual([])
  })

  it('removes the policy it added when the file is refused as a duplicate', async () => {
    const deleted: string[] = []
    server.use(
      http.post('/api/v1/documents/:id/complete', () => errorEnvelope(409, 'duplicate_document', "You've already added this file.")),
      http.delete('/api/v1/policies/:id', ({ params }) => {
        deleted.push(String(params.id))
        return new HttpResponse(null, { status: 204 })
      }),
    )
    await uploadFile()
    expect(await screen.findByRole('alert')).toHaveTextContent("You've already added this file.")
    expect(deleted).toEqual(['policy-1'])
  })

  it('sends one upload however often Read policy is pressed', async () => {
    let created = 0
    server.use(
      http.post('/api/v1/policies', async () => {
        created += 1
        await delay(50)
        return HttpResponse.json({ id: 'policy-1' }, { status: 201 })
      }),
    )
    const user = userEvent.setup()
    renderWithQuery(<UploadPanel />)
    await user.upload(screen.getByLabelText('Policy PDF'), pdf())
    const button = screen.getByRole('button', { name: 'Read policy' })
    await user.click(button)
    await user.click(button)
    expect(await screen.findByText(/sections from/)).toBeInTheDocument()
    expect(created).toBe(1)
  })
})

const mismatch = () =>
  errorEnvelope(422, 'hash_mismatch', "The file changed on the way: its checksum doesn't match the file you chose. Upload it again.")

describe('UploadPanel when cleaning up fails too', () => {
  it('reuses the policy it could not remove on the next attempt instead of adding another', async () => {
    let refuse = true
    let created = 0
    const renamed: string[] = []
    server.use(
      http.post('/api/v1/policies', () => {
        created += 1
        return HttpResponse.json({ id: 'policy-1' }, { status: 201 })
      }),
      http.patch('/api/v1/policies/:id', ({ params }) => {
        renamed.push(String(params.id))
        return HttpResponse.json({ id: String(params.id) })
      }),
      http.post('/api/v1/documents/:id/complete', () =>
        refuse ? mismatch() : HttpResponse.json({ event_id: EVENT_ID, policy_id: 'policy-1', document_id: 'document-1' }, { status: 202 }),
      ),
      http.delete('/api/v1/policies/:id', () => HttpResponse.error()),
      http.get('/api/v1/runs/:id', () => HttpResponse.json({ status: 'Completed', output: { ingested: 2 } })),
    )
    const user = await uploadFile()
    expect(await screen.findByRole('alert')).toHaveTextContent('checksum')
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('checksum')
    refuse = false
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText(/sections from/)).toHaveTextContent('Read 2 sections')
    expect(created).toBe(1)
    expect(renamed).toEqual(['policy-1', 'policy-1'])
  })

  it('adds a new policy when the one it kept was removed meanwhile', async () => {
    let created = 0
    let refuse = true
    server.use(
      http.post('/api/v1/policies', () => {
        created += 1
        return HttpResponse.json({ id: `policy-${created}` }, { status: 201 })
      }),
      http.patch('/api/v1/policies/:id', () => errorEnvelope(404, 'not_found', "We couldn't find that policy.")),
      http.delete('/api/v1/policies/:id', () => HttpResponse.error()),
      http.post('/api/v1/documents/:id/complete', () =>
        refuse ? mismatch() : HttpResponse.json({ event_id: EVENT_ID, policy_id: 'policy-2', document_id: 'document-1' }, { status: 202 }),
      ),
    )
    const user = await uploadFile()
    expect(await screen.findByRole('alert')).toHaveTextContent('checksum')
    refuse = false
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText(/sections from/)).toBeInTheDocument()
    expect(created).toBe(2)
  })
})

describe('UploadPanel when the upload stalls', () => {
  it('ends a PUT that never answers in an error with a working Retry', async () => {
    const saved = { ...uploadTimeouts }
    Object.assign(uploadTimeouts, { minPutMs: 60, slowBytesPerSecond: 1e9 })
    let stall = true
    server.use(
      http.put('/_sim/storage/*', async () => {
        if (stall) await delay('infinite')
        return new HttpResponse(null, { status: 200 })
      }),
      http.get('/api/v1/runs/:id', () => HttpResponse.json({ status: 'Completed', output: { ingested: 5 } })),
    )
    try {
      const user = await uploadFile()
      expect(await screen.findByRole('alert')).toHaveTextContent('The upload took too long')
      expect(screen.getByRole('button', { name: 'Read policy' })).toBeEnabled()
      stall = false
      await user.click(screen.getByRole('button', { name: 'Retry' }))
      expect(await screen.findByText(/sections from/)).toHaveTextContent('Read 5 sections')
    } finally {
      Object.assign(uploadTimeouts, saved)
    }
  })

  it('can be cancelled, and Retry carries on without adding another policy', async () => {
    let stall = true
    let created = 0
    const deleted: string[] = []
    server.use(
      http.post('/api/v1/policies', () => {
        created += 1
        return HttpResponse.json({ id: 'policy-1' }, { status: 201 })
      }),
      http.delete('/api/v1/policies/:id', ({ params }) => {
        deleted.push(String(params.id))
        return new HttpResponse(null, { status: 204 })
      }),
      http.put('/_sim/storage/*', async () => {
        if (stall) await delay('infinite')
        return new HttpResponse(null, { status: 200 })
      }),
      http.post('/api/v1/documents/:id/complete', () =>
        stall ? errorEnvelope(409, 'upload_missing', "We haven't received the file yet.") : HttpResponse.json({ event_id: EVENT_ID, policy_id: 'policy-1', document_id: 'document-1' }, { status: 202 }),
      ),
      http.get('/api/v1/runs/:id', () => HttpResponse.json({ status: 'Completed', output: { ingested: 2 } })),
    )
    const user = await uploadFile()
    await user.click(await screen.findByRole('button', { name: 'Cancel' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Upload cancelled')
    expect(screen.queryByRole('button', { name: 'Cancel' })).not.toBeInTheDocument()
    expect(deleted).toEqual([])
    stall = false
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText(/sections from/)).toHaveTextContent('Read 2 sections')
    expect(created).toBe(1)
  })

  it('ends an API call that never answers in an error with a working Retry', async () => {
    const saved = timeouts.requestMs
    timeouts.requestMs = 60
    let stall = true
    server.use(
      http.post('/api/v1/documents/:id/complete', async () => {
        if (stall) await delay('infinite')
        return HttpResponse.json({ event_id: EVENT_ID, policy_id: 'policy-1', document_id: 'document-1' }, { status: 202 })
      }),
      http.get('/api/v1/runs/:id', () => HttpResponse.json({ status: 'Completed', output: { ingested: 7 } })),
    )
    try {
      const user = await uploadFile()
      expect(await screen.findByRole('alert')).toHaveTextContent('took too long')
      stall = false
      await user.click(screen.getByRole('button', { name: 'Retry' }))
      expect(await screen.findByText(/sections from/)).toHaveTextContent('Read 7 sections')
    } finally {
      timeouts.requestMs = saved
    }
  })

  it.each([
    ['adding the policy', 'post', '/api/v1/policies'],
    ['declaring the file', 'post', '/api/v1/policies/:id/documents'],
    ['completing the upload', 'post', '/api/v1/documents/:id/complete'],
  ] as const)('Cancel ends the attempt at once while %s, and Retry carries on', async (_, method, path) => {
    let stall = true
    const handlers = { post: http.post }
    server.use(
      handlers[method](path, async () => {
        if (stall) await delay('infinite')
        if (path === '/api/v1/policies') return HttpResponse.json({ id: 'policy-1' }, { status: 201 })
        if (path.endsWith('/documents')) return HttpResponse.json(sampleTicket, { status: 201 })
        return HttpResponse.json({ event_id: EVENT_ID, policy_id: 'policy-1', document_id: 'document-1' }, { status: 202 })
      }),
      http.get('/api/v1/runs/:id', () => HttpResponse.json({ status: 'Completed', output: { ingested: 3 } })),
    )
    const user = await uploadFile()
    const started = Date.now()
    await user.click(await screen.findByRole('button', { name: 'Cancel' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Upload cancelled')
    expect(Date.now() - started).toBeLessThan(2_000)
    expect(screen.queryByRole('button', { name: 'Cancel' })).not.toBeInTheDocument()
    stall = false
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText(/sections from/)).toHaveTextContent('Read 3 sections')
  })
})

const MB = 1024 * 1024

describe('putTimeoutMs', () => {
  it('gives a large file the time it needs on a slow link (Fast 3G is about 94 KB/s up)', () => {
    for (const size of [20 * MB, 25 * MB]) {
      const fast3g = (size / (94 * 1024)) * 1000
      expect(putTimeoutMs(size, LINK_LIFETIME_MS)).toBeGreaterThan(fast3g * 1.3)
    }
  })

  it('never goes below the minimum for small files', () => {
    expect(putTimeoutMs(10_000, LINK_LIFETIME_MS)).toBe(uploadTimeouts.minPutMs)
  })

  it('never outlasts the signed link', () => {
    expect(putTimeoutMs(25 * MB, 60_000)).toBe(60_000)
    expect(putTimeoutMs(25 * MB, -5_000)).toBe(1_000)
  })

  it('measures the link from when the ticket arrived, not by the wall clock', () => {
    expect(linkLeftMs({ receivedAt: 1_000 }, 1_000)).toBe(LINK_LIFETIME_MS)
    expect(linkLeftMs({ receivedAt: 1_000 }, 61_000)).toBe(LINK_LIFETIME_MS - 60_000)
  })
})

describe('UploadPanel on a device whose clock is wrong', () => {
  it.each([15, -15])('uploads normally with the clock %i minutes off', async (minutes) => {
    const real = Date.now
    const skew = minutes * 60_000
    Date.now = () => real() + skew
    server.use(
      http.put('/_sim/storage/*', async () => {
        await delay(1_200) // longer than the 1 s a wrong clock used to leave
        return new HttpResponse(null, { status: 200 })
      }),
      http.get('/api/v1/runs/:id', () => HttpResponse.json({ status: 'Completed', output: { ingested: 4 } })),
    )
    try {
      await uploadFile()
      expect(await screen.findByText(/sections from/, {}, { timeout: 4_000 })).toHaveTextContent('Read 4 sections')
    } finally {
      Date.now = real
    }
  })
})
