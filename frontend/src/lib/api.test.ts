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
