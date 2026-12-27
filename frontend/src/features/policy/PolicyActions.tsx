import * as DropdownMenu from '@radix-ui/react-dropdown-menu'
import { MoreHorizontal, Pencil, Trash2 } from 'lucide-react'
import { useRef, useState } from 'react'
import type { Policy } from './api'
import DeletePolicyDialog from './DeletePolicyDialog'
import RenamePolicyDialog from './RenamePolicyDialog'

type Open = 'rename' | 'delete' | null

/** The policy header's overflow menu: rename and delete (replace comes with versions, after the MVP). */
export default function PolicyActions({ policy }: { policy: Policy }) {
  const [open, setOpen] = useState<Open>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const close = () => setOpen(null)
  // A dialog opened from the menu hands focus back to the menu button when it closes.
  const returnFocus = (event: Event) => {
    event.preventDefault()
    triggerRef.current?.focus()
  }
  return (
    <>
      <DropdownMenu.Root modal={false}>
        <DropdownMenu.Trigger
          ref={triggerRef}
          aria-label="Policy actions"
          className="inline-flex size-11 shrink-0 items-center justify-center rounded-md border border-border bg-surface text-text hover:bg-primary-soft"
        >
          <MoreHorizontal size={20} aria-hidden="true" />
        </DropdownMenu.Trigger>
        <DropdownMenu.Portal>
          <DropdownMenu.Content
            align="end"
            sideOffset={6}
            className="z-50 min-w-44 rounded-lg border border-border bg-surface-raised p-1 shadow-elev-2 data-[state=open]:animate-[fade-in_var(--motion-quick)_var(--ease-standard)]"
          >
            <DropdownMenu.Item
              onSelect={() => setOpen('rename')}
              className="flex min-h-11 cursor-default items-center gap-2 rounded-sm px-3 text-small outline-none data-highlighted:bg-primary-soft"
            >
              <Pencil size={16} aria-hidden="true" />
              Rename
            </DropdownMenu.Item>
            <DropdownMenu.Item
              onSelect={() => setOpen('delete')}
              className="flex min-h-11 cursor-default items-center gap-2 rounded-sm px-3 text-small text-not-covered outline-none data-highlighted:bg-primary-soft"
            >
              <Trash2 size={16} aria-hidden="true" />
              Delete
            </DropdownMenu.Item>
          </DropdownMenu.Content>
        </DropdownMenu.Portal>
      </DropdownMenu.Root>
      <RenamePolicyDialog policy={policy} open={open === 'rename'} onClose={close} onCloseAutoFocus={returnFocus} />
      <DeletePolicyDialog policy={policy} open={open === 'delete'} onClose={close} onCloseAutoFocus={returnFocus} />
    </>
  )
}
