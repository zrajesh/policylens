// A synthetic multi-page policy wording, laid out like the backend's synthetic set
// (tests/policy_document.py): numbered clauses wrapped at 92 characters, 46 lines a page, sections
// starting part-way down a page, so clauses often run across a page break. Seeded, so the same seed
// gives the same wording (plus a unique reference, so two uploads are never duplicates).
// Synthetic data only: no real insurer, person or policy.
import { syntheticPdfPages } from './pdf'

const LINES_PER_PAGE = 46
const LINE_WIDTH = 92

export const TOPICS: Record<string, string[]> = {
  Definitions: ['Hospital', 'Sum Insured', 'Room Rent', 'Pre-existing Disease', 'Day Care Treatment', 'Co-payment'],
  Coverage: ['in-patient care', 'pre-hospitalisation', 'post-hospitalisation', 'ambulance', 'day care', 'AYUSH'],
  Exclusions: ['cosmetic treatment', 'self-inflicted injury', 'experimental therapy', 'dental care', 'obesity'],
  'Waiting Periods': ['initial thirty days', 'specified illnesses', 'pre-existing diseases', 'maternity'],
  'Claims Procedure': ['cashless claims', 'reimbursement claims', 'documents required', 'claim intimation'],
  'Schedule of Benefits': ['room rent limits', 'co-payment', 'sub-limits', 'renewal'],
}

const FILLER =
  'The insurer will pay reasonable and customary charges incurred during the policy period, subject to the ' +
  'terms, conditions, limits and exclusions of this policy and to the sum insured shown in the schedule. ' +
  'Any amount payable is reduced by deductibles and co-payments that apply to the insured person.'

// A small deterministic generator (mulberry32).
function random(seed: number): () => number {
  let state = seed >>> 0
  return () => {
    state = (state + 0x6d2b79f5) >>> 0
    let t = state
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

function wrap(text: string, width: number): string[] {
  const lines: string[] = []
  let line = ''
  for (const word of text.split(' ')) {
    if (line && line.length + 1 + word.length > width) {
      lines.push(line)
      line = word
    } else {
      line = line ? `${line} ${word}` : word
    }
  }
  if (line) lines.push(line)
  return lines
}

function clauseText(next: () => number, section: string, topic: string): string {
  const sentences = [
    `This clause sets out how ${topic} is treated under the ${section.toLowerCase()} of the policy.`,
    FILLER,
    `Where ${topic} applies, the limit is ${(1 + Math.floor(next() * 9)) * 5000} rupees per policy year.`,
  ]
  for (let i = sentences.length - 1; i > 0; i -= 1) {
    const j = Math.floor(next() * (i + 1))
    ;[sentences[i], sentences[j]] = [sentences[j] as string, sentences[i] as string]
  }
  const times = next() < 0.5 ? 1 : 2
  return Array.from({ length: times }, () => sentences.join(' ')).join(' ')
}

export function longPolicyPdf(seed: number, targetPages = 6): Buffer {
  const next = random(seed)
  const lines = ['Synthetic Health Shield - Policy Wording', `Reference SYN-${Math.random().toString(36).slice(2, 12).toUpperCase()} (synthetic test document)`, '']
  const sections = Object.keys(TOPICS)
  const clausesPerSection = Math.max(3, Math.floor((targetPages * LINES_PER_PAGE * 13) / (sections.length * 110)))
  sections.forEach((section, n) => {
    const number = n + 1
    lines.push('', `Section ${number}: ${section}`, '')
    const topics = TOPICS[section] ?? []
    for (let index = 1; index <= clausesPerSection; index += 1) {
      const topic = topics[(index - 1) % topics.length] ?? section
      const text =
        section === 'Definitions' && index <= topics.length
          ? `"${topic}" means the ${topic.toLowerCase()} as described in this policy. ${FILLER}`
          : clauseText(next, section, topic)
      const head = topic.charAt(0).toUpperCase() + topic.slice(1)
      lines.push(...wrap(`${number}.${index} ${head}. ${text}`, LINE_WIDTH))
    }
  })
  const pages: string[][] = []
  for (let i = 0; i < lines.length && pages.length < targetPages; i += LINES_PER_PAGE) pages.push(lines.slice(i, i + LINES_PER_PAGE))
  return syntheticPdfPages(pages)
}

// Every topic of the synthetic set as a question, plus a few everyday ones.
export const SYNTHETIC_QUESTIONS = [
  ...Object.values(TOPICS).flatMap((topics) => topics.map((topic) => `Is ${topic} covered?`)),
  'What is the room rent limit?',
  'Is there a co-payment on claims?',
  'How do I make a cashless claim?',
  'What documents are needed for reimbursement?',
]
