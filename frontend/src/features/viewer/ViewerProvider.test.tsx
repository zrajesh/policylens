import { useNavigate } from '@tanstack/react-router'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { AnswerContract } from '@/features/ask/api'
import { collectCitations } from '@/features/ask/conversationCitations'
import Transcript from '@/features/ask/Transcript'
import type { Turn } from '@/features/ask/turns'
import { renderRoute } from '@/test/router'
import ViewerProvider, { type ViewerRequest } from './ViewerProvider'

// The real viewer needs pdf.js and a canvas; here it shows which citation it was asked to open.
vi.mock('./DocumentViewer', () => ({
  default: ({ request, onClose, onIndexChange }: { request: ViewerRequest; onClose: () => void; onIndexChange: (i: number) => void }) => (
    <div>
      <p>
        Showing {request.index + 1} of {request.citations.length}: {request.citations[request.index]?.quote}
      </p>
      <button type="button" onClick={() => onIndexChange(request.index + 1)}>
        Next citation
      </button>
      <button type="button" onClick={onClose}>
        Close document
      </button>
    </div>
  ),
}))

const DOC = 'd1'
const answer = (quotes: string[], extra: Partial<AnswerContract> = {}): AnswerContract => ({
  verdict: 'covered',
  summary: 'Summary.',
  conditions: [],
  citations: quotes.map((quote, i) => ({ document_id: DOC, page: i + 1, section: 'Coverage', clause_id: `2.${i + 1}`, quote })),
  follow_ups: [],
  confidence: 0.8,
  disclaimer: 'Informational only.',
  ...extra,
})
const turn = (key: string, contract: AnswerContract): Turn => ({ key, question: `Q ${key}`, state: 'done', stage: null, sections: [], text: '', answer: contract, error: '', help: false })

const TURNS = [turn('a', answer(['First quote here.', 'Second quote here.'])), turn('b', answer(['Third quote here.']))]
const NAMES = new Map([[DOC, 'shield.pdf']])

function Screen() {
  const navigate = useNavigate()
  return (
    <ViewerProvider>
      <button type="button" onClick={() => void navigate({ to: '/home' })}>
        Go home
      </button>
      <Transcript turns={TURNS} documentNames={NAMES} busy={false} refreshing={false} onFollowUp={() => {}} onRetry={() => {}} onStop={() => {}} />
    </ViewerProvider>
  )
}

const open = () => renderRoute(Screen, { pattern: '/ask/$conversationId', url: '/ask/c1' })

describe('opening citations in the viewer', () => {
  it('opens the chosen citation within the whole conversation, and walks on from it', async () => {
    await open()
    const cards = await screen.findAllByRole('button', { name: /^Open citation/ })
    expect(cards).toHaveLength(3)
    // The card's name starts with what it does and includes what it shows.
    expect(cards[2]).toHaveAccessibleName(/^Open citation 1 in the document:\s*shield\.pdf\s*Page 1.*Coverage.*Clause 2\.1\s*Third quote here\.$/)
    await userEvent.click(cards[2]!)
    const viewer = await screen.findByRole('dialog', { name: 'Document viewer' })
    expect(await within(viewer).findByText('Showing 3 of 3: Third quote here.')).toBeInTheDocument()
  })

  it('moves to the next citation, and closing gives focus back to the card', async () => {
    await open()
    const [first] = await screen.findAllByRole('button', { name: /^Open citation/ })
    await userEvent.click(first!)
    const viewer = await screen.findByRole('dialog', { name: 'Document viewer' })
    await userEvent.click(await within(viewer).findByRole('button', { name: 'Next citation' }))
    expect(within(viewer).getByText('Showing 2 of 3: Second quote here.')).toBeInTheDocument()
    await userEvent.click(within(viewer).getByRole('button', { name: 'Close document' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await waitFor(() => expect(first).toHaveFocus())
  })

  it('Escape closes the viewer', async () => {
    await open()
    await userEvent.click((await screen.findAllByRole('button', { name: /^Open citation/ }))[0]!)
    await screen.findByRole('dialog', { name: 'Document viewer' })
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('a new screen closes the viewer', async () => {
    const { router } = await open()
    await userEvent.click((await screen.findAllByRole('button', { name: /^Open citation/ }))[0]!)
    await screen.findByRole('dialog', { name: 'Document viewer' })
    await router.navigate({ to: '/home' })
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })
})

describe('collectCitations', () => {
  it('lists every answer citation in order with where each answer starts, skipping emergencies and missing answers', () => {
    const one = answer(['One quote here.'])
    const sos = answer(['Never shown.'], { safety: 'emergency' })
    const two = answer(['Two quote here.', 'Three quote here.'])
    const { all, offsets } = collectCitations([one, null, sos, two], NAMES)
    expect(all.map((c) => c.quote)).toEqual(['One quote here.', 'Two quote here.', 'Three quote here.'])
    expect(all[0]).toEqual({ documentId: DOC, documentName: 'shield.pdf', page: 1, quote: 'One quote here.' })
    expect(offsets.get(one)).toBe(0)
    expect(offsets.get(two)).toBe(1)
    expect(offsets.has(sos)).toBe(false)
    expect(collectCitations([answer(['X quote here.'])], new Map()).all[0]?.documentName).toBe('Your policy')
  })
})
