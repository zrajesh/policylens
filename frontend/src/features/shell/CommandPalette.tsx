import * as Dialog from '@radix-ui/react-dialog'
import { useNavigate, useRouterState } from '@tanstack/react-router'
import { Search } from 'lucide-react'
import { useId, useRef, useState, type KeyboardEvent } from 'react'
import { filterCommands, type Command } from './commands'

type CommandPaletteProps = { open: boolean; onOpenChange: (open: boolean) => void }

/** ⌘K / Ctrl K (UI_DESIGN.md 4.2). A combobox over the command list: arrows move, Enter runs,
 * Escape closes and returns focus to where it was. */
export default function CommandPalette({ open, onOpenChange }: CommandPaletteProps) {
  // Where focus was before opening; it goes back there unless a command moved to a new page,
  // where focus belongs to the new heading (useRouteFocus).
  const returnTo = useRef<HTMLElement | null>(null)
  const navigated = useRef(false)

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/40 data-[state=open]:animate-[fade-in_var(--motion-quick)_var(--ease-standard)]" />
        <Dialog.Content
          aria-label="Command palette"
          aria-describedby={undefined}
          onOpenAutoFocus={() => {
            navigated.current = false
            returnTo.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
          }}
          onCloseAutoFocus={(event) => {
            event.preventDefault()
            if (!navigated.current) returnTo.current?.focus()
          }}
          className="fixed top-[12vh] left-1/2 z-50 w-[min(36rem,calc(100vw-2rem))] -translate-x-1/2 rounded-lg border border-border bg-surface-raised shadow-elev-3 data-[state=open]:animate-[fade-in_var(--motion-quick)_var(--ease-standard)]"
        >
          <Dialog.Title className="sr-only">Command palette</Dialog.Title>
          {open ? (
            <PaletteBody
              onDone={(movesPage) => {
                navigated.current = movesPage
                onOpenChange(false)
              }}
            />
          ) : null}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

/* Options of the WAI-ARIA combobox pattern: keyboard selection happens in the input
   (aria-activedescendant), so these elements take roles and a click shortcut, not focus. */
/* oxlint-disable jsx-a11y/no-noninteractive-element-to-interactive-role, jsx-a11y/prefer-tag-over-role, jsx-a11y/click-events-have-key-events */
function PaletteBody({ onDone }: { onDone: (movesPage: boolean) => void }) {
  const navigate = useNavigate()
  const pathname = useRouterState({ select: (state) => state.location.pathname })
  const listId = useId()
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const results = filterCommands(query)
  const current = Math.min(active, Math.max(results.length - 1, 0))

  function run(command: Command | undefined) {
    if (!command) return
    const { to } = command
    // A command for the page already open moves nowhere, so focus goes back to where it was.
    onDone(to !== pathname)
    void navigate({ to })
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    const { key } = event
    if (key === 'ArrowDown' || key === 'ArrowUp') {
      event.preventDefault()
      if (results.length === 0) return
      const step = key === 'ArrowDown' ? 1 : -1
      setActive((current + step + results.length) % results.length)
    } else if (key === 'Enter') {
      event.preventDefault()
      run(results[current])
    }
  }

  return (
    <>
      <div className="flex items-center gap-2 border-b border-border px-4">
        <Search size={18} aria-hidden="true" className="shrink-0 text-muted" />
        <input
          role="combobox"
          aria-label="Search commands"
          aria-expanded="true"
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={results.length ? `${listId}-${current}` : undefined}
          value={query}
          onChange={(event) => {
            const { value } = event.target
            setQuery(value)
            setActive(0)
          }}
          onKeyDown={handleKeyDown}
          placeholder="Type a command or search"
          className="min-h-14 w-full bg-transparent text-body text-text placeholder:text-muted focus:outline-none focus-visible:shadow-none focus-visible:outline-none"
        />
      </div>
      <ul id={listId} role="listbox" aria-label="Commands" className="max-h-80 overflow-y-auto p-2">
        {results.map((command, index) => {
          const { id, label } = command
          const selected = index === current
          return (
            <li
              key={id}
              id={`${listId}-${index}`}
              role="option"
              aria-selected={selected}
              onPointerMove={() => setActive(index)}
              onClick={() => run(command)}
              className={`flex min-h-11 cursor-pointer items-center rounded-md px-3 text-small ${selected ? 'bg-primary-soft text-text' : 'text-text'}`}
            >
              {label}
            </li>
          )
        })}
      </ul>
      {results.length === 0 ? <p className="px-5 pb-4 text-small text-muted">No matching commands.</p> : null}
    </>
  )
}
/* oxlint-enable jsx-a11y/no-noninteractive-element-to-interactive-role, jsx-a11y/prefer-tag-over-role, jsx-a11y/click-events-have-key-events */
