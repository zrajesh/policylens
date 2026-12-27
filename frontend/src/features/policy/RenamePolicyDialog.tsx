import * as Dialog from '@radix-ui/react-dialog'
import { useState, type ChangeEvent, type FormEvent } from 'react'
import { errorMessage } from '@/lib/api'
import type { Policy } from './api'
import { useRenamePolicy } from './usePolicyMutations'

export const MAX_NAME_LENGTH = 120

export function nameProblem(name: string): string | null {
  const trimmed = name.trim()
  if (!trimmed) return 'Give the policy a name.'
  if (trimmed.length > MAX_NAME_LENGTH) return `Use ${MAX_NAME_LENGTH} characters or fewer.`
  return null
}

type Props = { policy: Policy; open: boolean; onClose: () => void; onCloseAutoFocus?: (event: Event) => void }

export default function RenamePolicyDialog({ policy, open, onClose, onCloseAutoFocus }: Props) {
  const { id, name: current } = policy
  const [name, setName] = useState(current)
  const [problem, setProblem] = useState<string | null>(null)
  const { rename, isPending, error, reset } = useRenamePolicy(id, onClose)

  function handleOpenChange(next: boolean) {
    if (isPending) return // the request is under way; closing would hide its outcome
    if (!next) onClose()
  }

  function handleOpenAutoFocus() {
    setName(current)
    setProblem(null)
    reset()
  }

  function handleChange(event: ChangeEvent<HTMLInputElement>) {
    const { value } = event.currentTarget
    setName(value)
    if (problem) setProblem(nameProblem(value))
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    const found = nameProblem(name)
    setProblem(found)
    if (!found) rename(name.trim())
  }

  return (
    <Dialog.Root open={open} onOpenChange={handleOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/40 data-[state=open]:animate-[fade-in_var(--motion-quick)_var(--ease-standard)]" />
        <Dialog.Content
          onCloseAutoFocus={onCloseAutoFocus}
          onOpenAutoFocus={handleOpenAutoFocus}
          className="fixed top-1/2 left-1/2 z-50 w-[min(28rem,calc(100vw-2rem))] -translate-x-1/2 -translate-y-1/2 rounded-lg border border-border bg-surface-raised p-6 shadow-elev-3 data-[state=open]:animate-[fade-in_var(--motion-quick)_var(--ease-standard)]"
        >
          <Dialog.Title className="text-h3 font-semibold">Rename policy</Dialog.Title>
          <Dialog.Description className="mt-2 text-muted">Only you see this name.</Dialog.Description>
          <form onSubmit={handleSubmit} noValidate className="mt-4 flex flex-col gap-2">
            <label htmlFor="policy-name" className="text-small font-medium">
              Name
            </label>
            <input
              id="policy-name"
              value={name}
              onChange={handleChange}
              onBlur={() => setProblem(nameProblem(name))}
              disabled={isPending}
              aria-invalid={problem !== null}
              aria-describedby={problem ? 'policy-name-error' : undefined}
              autoComplete="off"
              className="min-h-11 w-full rounded-sm border border-border bg-surface px-3 text-text disabled:opacity-60"
            />
            {problem ? (
              <p id="policy-name-error" className="text-small text-not-covered">
                {problem}
              </p>
            ) : null}
            {error ? (
              <p role="alert" className="text-small text-not-covered">
                {errorMessage(error)}
              </p>
            ) : null}
            <div className="mt-4 flex flex-wrap justify-end gap-3">
              <Dialog.Close disabled={isPending} className="min-h-11 rounded-md border border-border px-4 font-medium text-text hover:bg-primary-soft disabled:opacity-60">
                Cancel
              </Dialog.Close>
              <button
                type="submit"
                disabled={isPending}
                className="min-h-11 min-w-24 rounded-md bg-primary px-4 font-medium text-on-primary transition-transform duration-(--motion-instant) active:scale-[0.98] disabled:opacity-60"
              >
                {isPending ? 'Saving…' : 'Save'}
              </button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
