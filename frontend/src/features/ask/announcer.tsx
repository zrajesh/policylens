import { useSyncExternalStore } from 'react'

// The Ask screen's polite live region (UI_DESIGN.md 8) lives in the app shell, above both Ask routes,
// so the first answer of a new conversation is still announced after the screen moves to its address.
let text = ''
const listeners = new Set<() => void>()

export function announce(next: string) {
  text = next
  for (const listener of listeners) listener()
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export default function AnswerAnnouncer() {
  const current = useSyncExternalStore(subscribe, () => text)
  return (
    <div data-testid="answer-announcer" aria-live="polite" className="sr-only">
      {current}
    </div>
  )
}
