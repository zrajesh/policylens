import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { server } from '@/mocks/server'
import { ApiError, errorMessage, request } from './api'

describe('request', () => {
  it('returns parsed JSON', async () => {
    server.use(http.get('/api/v1/thing', () => HttpResponse.json({ ok: true })))
    await expect(request('/api/v1/thing')).resolves.toEqual({ ok: true })
  })

  it('turns the error envelope into an ApiError', async () => {
    server.use(
      http.get('/api/v1/thing', () =>
        HttpResponse.json({ error: { code: 'not_found', message: 'Nope', request_id: 'r1' } }, { status: 404 }),
      ),
    )
    const error = await request('/api/v1/thing').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 404, code: 'not_found', message: 'Nope', requestId: 'r1' })
  })

  it('handles a non-JSON error body with the header request id', async () => {
    server.use(
      http.get('/api/v1/thing', () => new HttpResponse('bad gateway', { status: 502, headers: { 'X-Request-ID': 'r2' } })),
    )
    await expect(request('/api/v1/thing')).rejects.toMatchObject({ status: 502, code: 'error', requestId: 'r2' })
  })

  it('reports a network failure plainly', async () => {
    server.use(http.get('/api/v1/thing', () => HttpResponse.error()))
    await expect(request('/api/v1/thing')).rejects.toMatchObject({ status: 0, code: 'network_error' })
  })
})

it('errorMessage falls back for non-errors', () => {
  expect(errorMessage('x')).toBe('Something went wrong.')
  expect(errorMessage(new Error('boom'))).toBe('boom')
})

describe('request and the session cookie', () => {
  it('always sends X-Requested-With and same-origin credentials, keeping caller headers', async () => {
    let seen: Request | null = null
    server.use(
      http.post('/api/v1/thing', ({ request: incoming }) => {
        seen = incoming
        return HttpResponse.json({ ok: true })
      }),
    )
    await request('/api/v1/thing', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })
    const sent = seen as Request | null
    expect(sent?.headers.get('X-Requested-With')).toBe('policylens')
    expect(sent?.headers.get('Content-Type')).toBe('application/json')
    expect(sent?.credentials).toBe('same-origin')
  })

  it('returns nothing for 204 No Content', async () => {
    server.use(http.delete('/api/v1/thing', () => new HttpResponse(null, { status: 204 })))
    await expect(request('/api/v1/thing', { method: 'DELETE' })).resolves.toBeUndefined()
  })
})
