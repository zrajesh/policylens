import { request } from '@/lib/api'
import type { UploadAccepted } from '@/lib/runs'

export type IngestOutput = { ingested?: number }

export function uploadPdf(file: File): Promise<UploadAccepted> {
  const form = new FormData()
  form.append('file', file)
  return request<UploadAccepted>('/api/v1/upload', { method: 'POST', body: form })
}
