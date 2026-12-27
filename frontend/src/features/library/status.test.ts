import { describe, expect, it } from 'vitest'
import type { LibraryDocument } from './api'
import { byPolicy, finished, statusLabel, step } from './status'
import { parseFrame } from './stream'

function doc(id: string, policyId: string, status: LibraryDocument['status']): LibraryDocument {
  return {
    id,
    policy_id: policyId,
    policy_name: `Policy ${policyId}`,
    filename: `${id}.pdf`,
    status,
    error: null,
    retryable: false,
    pages: null,
    created_at: '2026-12-27T10:00:00+00:00',
    updated_at: '2026-12-27T10:00:00+00:00',
  }
}

describe('parseFrame', () => {
  it('reads the event name, joined data lines and the retry delay, and skips comments', () => {
    expect(parseFrame(': keep-alive\nevent: documents\ndata: {"items":\ndata: []}\nretry: 2500')).toEqual({
      event: 'documents',
      data: '{"items":\n[]}',
      retry: 2500,
    })
  })

  it('defaults to a message event and ignores a malformed retry', () => {
    expect(parseFrame('data:x\nretry: soon')).toEqual({ event: 'message', data: 'x', retry: null })
  })
})

describe('status helpers', () => {
  it('numbers the reading stages and labels every status', () => {
    expect(['uploaded', 'scanning', 'parsing', 'indexing', 'ready', 'failed'].map((s) => step(s as LibraryDocument['status']))).toEqual([
      1,
      2,
      3,
      4,
      null,
      null,
    ])
    expect(statusLabel('awaiting_upload')).toBe('Uploading')
    expect(statusLabel('failed')).toBe("Couldn't read")
  })

  it('groups documents by policy in list order', () => {
    const groups = byPolicy([doc('a', '1', 'ready'), doc('b', '2', 'parsing'), doc('c', '1', 'failed')])
    expect(groups.map(({ policyId, documents }) => [policyId, documents.map(({ id }) => id)])).toEqual([
      ['1', ['a', 'c']],
      ['2', ['b']],
    ])
  })

  it('announces only a reading that just ended', () => {
    const before = new Map([
      ['a', 'parsing'],
      ['b', 'ready'],
    ] as const)
    expect(finished(new Map(before), [doc('a', '1', 'indexing'), doc('b', '1', 'ready')])).toBeNull()
    expect(finished(new Map(before), [doc('a', '1', 'ready')])).toBe('a.pdf is ready.')
    expect(finished(new Map(before), [doc('a', '1', 'failed')])).toBe("We couldn't read a.pdf.")
    expect(finished(new Map(before), [doc('new', '1', 'ready')])).toBeNull()
  })
})
