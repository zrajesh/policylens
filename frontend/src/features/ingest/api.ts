import { request } from '@/lib/api'
import type { EventAccepted } from '@/lib/runs'

export type IngestOutput = { ingested?: number }

export function uploadPdf(file: File): Promise<EventAccepted> {
  const form = new FormData()
  form.append('file', file)
  return request<EventAccepted>('/api/v1/upload', { method: 'POST', body: form })
}
