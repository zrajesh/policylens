import { request } from '@/lib/api'

// GET /documents/{id}/file (1.18): a short-lived signed link to one of the session's own PDFs.
export type DocumentFile = { url: string; expires_at: string; filename: string; pages: number | null }

export const documentFilePath = (id: string) => `/api/v1/documents/${encodeURIComponent(id)}/file`

export function fetchDocumentFile(id: string, signal?: AbortSignal): Promise<DocumentFile> {
  return request<DocumentFile>(documentFilePath(id), { signal })
}

/** One citation the viewer can open: the quote, the page it starts on, and its document. */
export type ViewerCitation = { documentId: string; documentName?: string; page: number; quote: string }
