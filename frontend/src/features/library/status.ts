import type { DocumentStatus, LibraryDocument } from './api'

// The reading stages in order (ADR 0009), with the words the library shows for each.
export const STAGES: DocumentStatus[] = ['uploaded', 'scanning', 'parsing', 'indexing']

const LABELS: Record<DocumentStatus, string> = {
  awaiting_upload: 'Uploading',
  uploaded: 'Waiting to be read',
  scanning: 'Checking the file',
  parsing: 'Reading pages',
  indexing: 'Finding sections',
  ready: 'Ready',
  failed: "Couldn't read",
}

export function statusLabel(status: DocumentStatus): string {
  return LABELS[status] ?? 'Processing'
}

export type Tone = 'ready' | 'failed' | 'working'

export function tone(status: DocumentStatus): Tone {
  if (status === 'ready') return 'ready'
  if (status === 'failed') return 'failed'
  return 'working'
}

// 1-based step of a document being read, or null when it isn't being read.
export function step(status: DocumentStatus): number | null {
  const index = STAGES.indexOf(status)
  return index === -1 ? null : index + 1
}

export type PolicyGroup = { policyId: string; name: string; documents: LibraryDocument[] }

// Documents grouped by policy, in the list's order (newest first).
export function byPolicy(items: LibraryDocument[]): PolicyGroup[] {
  const groups = new Map<string, PolicyGroup>()
  for (const item of items) {
    const { policy_id: policyId, policy_name: name } = item
    const group = groups.get(policyId) ?? { policyId, name, documents: [] }
    group.documents.push(item)
    groups.set(policyId, group)
  }
  return [...groups.values()]
}

// What a screen reader hears when a document finishes: only the end of a reading, never each stage.
export function finished(previous: Map<string, DocumentStatus>, items: LibraryDocument[]): string | null {
  for (const { id, status, filename, policy_name: name } of items) {
    const before = previous.get(id)
    if (before === undefined || before === status) continue
    const what = filename ?? name
    if (status === 'ready') return `${what} is ready.`
    if (status === 'failed') return `We couldn't read ${what}.`
  }
  return null
}
