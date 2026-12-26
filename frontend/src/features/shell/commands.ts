// Commands offered by the command palette (UI_DESIGN.md 4.2). Policies and conversations join the
// list when their APIs exist (1.8, 1.16).
export type Command = { id: string; label: string; to: string; keywords: string }

export const COMMANDS: readonly Command[] = [
  { id: 'ask', label: 'Ask a question', to: '/ask', keywords: 'new conversation question chat' },
  { id: 'home', label: 'Go to Home', to: '/home', keywords: 'dashboard start' },
  { id: 'policies', label: 'Go to Policies', to: '/policies', keywords: 'library upload documents' },
  { id: 'claim', label: 'Claim readiness check', to: '/tools/claim', keywords: 'tool documents ready' },
  { id: 'bill', label: 'Bill check', to: '/tools/bill', keywords: 'tool hospital invoice' },
  { id: 'compare', label: 'Compare policies', to: '/tools/compare', keywords: 'tool side by side' },
  { id: 'privacy', label: 'Privacy center', to: '/privacy', keywords: 'data delete export consent' },
  { id: 'settings', label: 'Settings', to: '/settings', keywords: 'profile language theme notifications' },
]

/** Commands whose label or keywords contain every word typed, in their original order. */
export function filterCommands(query: string, commands: readonly Command[] = COMMANDS): readonly Command[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean)
  if (words.length === 0) return commands
  return commands.filter(({ label, keywords }) => {
    const haystack = `${label} ${keywords}`.toLowerCase()
    return words.every((word) => haystack.includes(word))
  })
}
