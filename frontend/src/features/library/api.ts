import { queryOptions } from '@tanstack/react-query'
import { request } from '@/lib/api'
import type { UploadAccepted } from '@/lib/runs'

// One document of the session, as GET /api/v1/documents and its live stream send it (1.11).
export type DocumentStatus = 'awaiting_upload' | 'uploaded' | 'scanning' | 'parsing' | 'indexing' | 'ready' | 'failed'

export type LibraryDocument = {
  id: string
  policy_id: string
  policy_name: string
  filename: string | null
  status: DocumentStatus
  // Why it failed, in plain words; null unless failed.
  error: string | null
  // Whether Retry can read it again.
  retryable: boolean
  pages: number | null
  created_at: string
  updated_at: string
}

export type DocumentList = { items: LibraryDocument[] }

export const DOCUMENTS_KEY = ['documents'] as const
export const DOCUMENTS_PATH = '/api/v1/documents'
export const DOCUMENT_EVENTS_PATH = '/api/v1/documents/events'

export const documentsQuery = queryOptions({
  queryKey: DOCUMENTS_KEY,
  queryFn: ({ signal }) => request<DocumentList>(DOCUMENTS_PATH, { signal }),
})

export function retryDocument(documentId: string): Promise<UploadAccepted> {
  return request<UploadAccepted>(`/api/v1/documents/${encodeURIComponent(documentId)}/retry`, { method: 'POST' })
}
