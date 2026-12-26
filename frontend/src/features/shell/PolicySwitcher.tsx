import * as Popover from '@radix-ui/react-popover'
import { Link } from '@tanstack/react-router'
import { ChevronDown } from 'lucide-react'
import { useRef } from 'react'

/** Which policy questions are about (UI_DESIGN.md 4.2). Lists the user's policies once the policies
 * API exists (1.8); until then every question covers all policies. */
export default function PolicySwitcher() {
  const followedLink = useRef(false)
  return (
    <Popover.Root>
      <Popover.Trigger className="inline-flex min-h-11 min-w-0 items-center gap-1 rounded-md border border-border bg-surface px-3 text-small font-medium text-text hover:bg-primary-soft">
        <span className="text-muted max-md:sr-only">Policy:</span>
        <span className="truncate">All policies</span>
        <ChevronDown size={16} aria-hidden="true" className="shrink-0 text-muted" />
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          onCloseAutoFocus={(event) => {
            // After a link, focus belongs to the new page's heading (useRouteFocus), not the trigger.
            if (followedLink.current) event.preventDefault()
            followedLink.current = false
          }}
          align="start"
          sideOffset={8}
          className="z-50 w-64 rounded-lg border border-border bg-surface-raised p-3 shadow-elev-2"
        >
          <p className="text-small text-muted">No policies yet. Add your policy PDF and ask anything about it.</p>
          <Popover.Close asChild>
            <Link onClick={() => (followedLink.current = true)} to="/policies" className="mt-2 inline-flex min-h-11 items-center font-medium text-primary underline-offset-4 hover:underline">
              Add a policy
            </Link>
          </Popover.Close>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}
