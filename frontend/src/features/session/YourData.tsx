import * as Dialog from '@radix-ui/react-dialog'
import { useQuery } from '@tanstack/react-query'
import { useId, useRef, useState } from 'react'
import { errorMessage } from '@/lib/api'
import { sessionQuery } from './api'
import useDeleteMyData from './useDeleteMyData'

const DATE = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'long', year: 'numeric' })
const DANGER =
  'min-h-11 rounded-md px-4 font-medium transition-transform duration-(--motion-instant) active:scale-[0.98] disabled:opacity-60'

/** "Delete my data" (feature 1.0): what this browser keeps, until when, and a confirmed purge. */
export default function YourData() {
  const headingId = useId()
  const { data: session } = useQuery(sessionQuery)
  const [open, setOpen] = useState(false)
  const [announcement, setAnnouncement] = useState('')
  const cancelRef = useRef<HTMLButtonElement>(null)
  const { confirm, isPending, error, reset } = useDeleteMyData(() => {
    setOpen(false)
    setAnnouncement('Your data was deleted.')
  })

  function handleOpenChange(next: boolean) {
    if (isPending) return // the request is under way; closing would hide its outcome
    if (next) {
      reset()
      setAnnouncement('')
    }
    setOpen(next)
  }

  const until = session ? DATE.format(new Date(session.expires_at)) : null

  return (
    <section aria-labelledby={headingId} className="rounded-lg border border-border bg-surface p-5 shadow-elev-1">
      <h2 id={headingId} className="text-h3 font-semibold">
        Your data
      </h2>
      <p className="mt-2 text-muted">
        {until
          ? `Everything you add in this browser is deleted on ${until}. You can delete it now instead.`
          : 'Everything you add in this browser is deleted after 7 days. You can delete it now instead.'}
      </p>
      <Dialog.Root open={open} onOpenChange={handleOpenChange}>
        <Dialog.Trigger className={`${DANGER} mt-4 border border-not-covered text-not-covered hover:bg-primary-soft`}>
          Delete my data
        </Dialog.Trigger>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-black/40 data-[state=open]:animate-[fade-in_var(--motion-quick)_var(--ease-standard)]" />
          <Dialog.Content
            onOpenAutoFocus={(event) => {
              // The safe choice takes focus in a destructive dialog.
              event.preventDefault()
              cancelRef.current?.focus()
            }}
            className="fixed top-1/2 left-1/2 z-50 w-[min(28rem,calc(100vw-2rem))] -translate-x-1/2 -translate-y-1/2 rounded-lg border border-border bg-surface-raised p-6 shadow-elev-3 data-[state=open]:animate-[fade-in_var(--motion-quick)_var(--ease-standard)]"
          >
            <Dialog.Title className="text-h3 font-semibold">Delete all your data?</Dialog.Title>
            <Dialog.Description className="mt-2 text-muted">
              This permanently deletes your policies, conversations and extracted data. This can't be undone.
            </Dialog.Description>
            {error && !isPending ? (
              <div role="alert" className="mt-4 flex flex-wrap items-center gap-2 text-small text-not-covered">
                <span aria-hidden="true">⚠</span>
                <span>{errorMessage(error)}</span>
                <button type="button" onClick={confirm} className="min-h-11 px-2 font-medium text-primary underline">
                  Retry
                </button>
              </div>
            ) : null}
            <div className="mt-6 flex flex-wrap justify-end gap-3">
              <Dialog.Close
                ref={cancelRef}
                disabled={isPending}
                className="min-h-11 rounded-md border border-border px-4 font-medium text-text hover:bg-primary-soft disabled:opacity-60"
              >
                Cancel
              </Dialog.Close>
              <button
                type="button"
                onClick={confirm}
                disabled={isPending}
                aria-disabled={isPending}
                className={`${DANGER} bg-not-covered text-on-primary`}
              >
                {isPending ? 'Deleting…' : 'Delete everything'}
              </button>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
      <output aria-live="polite" className="mt-3 block text-small font-medium">
        {announcement}
      </output>
    </section>
  )
}
