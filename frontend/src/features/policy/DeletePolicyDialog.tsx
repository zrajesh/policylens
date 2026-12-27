import * as Dialog from '@radix-ui/react-dialog'
import { useRef } from 'react'
import { errorMessage } from '@/lib/api'
import type { Policy } from './api'
import { useDeletePolicy } from './usePolicyMutations'

type Props = { policy: Policy; open: boolean; onClose: () => void; onCloseAutoFocus?: (event: Event) => void }

export default function DeletePolicyDialog({ policy, open, onClose, onCloseAutoFocus }: Props) {
  const { id, name } = policy
  const cancelRef = useRef<HTMLButtonElement>(null)
  const { confirm, isPending, error, reset } = useDeletePolicy(id)

  function handleOpenChange(next: boolean) {
    if (isPending) return
    if (!next) onClose()
  }

  return (
    <Dialog.Root open={open} onOpenChange={handleOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/40 data-[state=open]:animate-[fade-in_var(--motion-quick)_var(--ease-standard)]" />
        <Dialog.Content
          onCloseAutoFocus={onCloseAutoFocus}
          role="alertdialog"
          onOpenAutoFocus={(event) => {
            // The safe choice takes focus first.
            event.preventDefault()
            reset()
            cancelRef.current?.focus()
          }}
          className="fixed top-1/2 left-1/2 z-50 w-[min(28rem,calc(100vw-2rem))] -translate-x-1/2 -translate-y-1/2 rounded-lg border border-border bg-surface-raised p-6 shadow-elev-3 data-[state=open]:animate-[fade-in_var(--motion-quick)_var(--ease-standard)]"
        >
          <Dialog.Title className="text-h3 font-semibold">Delete this policy?</Dialog.Title>
          <Dialog.Description className="mt-2 text-muted">
            This permanently deletes “{name}”, its documents, its summary and the answers that drew on it. This can't be undone.
          </Dialog.Description>
          {error ? (
            <p role="alert" className="mt-4 text-small text-not-covered">
              {errorMessage(error)}
            </p>
          ) : null}
          <div className="mt-6 flex flex-wrap justify-end gap-3">
            <Dialog.Close ref={cancelRef} disabled={isPending} className="min-h-11 rounded-md border border-border px-4 font-medium text-text hover:bg-primary-soft disabled:opacity-60">
              Cancel
            </Dialog.Close>
            <button
              type="button"
              onClick={confirm}
              disabled={isPending}
              className="min-h-11 min-w-32 rounded-md bg-not-covered px-4 font-medium text-on-primary transition-transform duration-(--motion-instant) active:scale-[0.98] disabled:opacity-60"
            >
              {isPending ? 'Deleting…' : 'Delete policy'}
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
