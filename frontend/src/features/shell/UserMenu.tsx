import * as Popover from '@radix-ui/react-popover'
import { Link } from '@tanstack/react-router'
import { CircleUser } from 'lucide-react'
import { useRef, useState } from 'react'

const ITEM =
  'flex min-h-11 items-center rounded-sm px-3 text-small font-medium text-text hover:bg-primary-soft'

/** Account menu at the bottom of the sidebar. Sign out joins it with the auth screens (1.6). */
export default function UserMenu({ expanded }: { expanded: boolean }) {
  const [open, setOpen] = useState(false)
  const followedLink = useRef(false)

  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger className="flex min-h-11 w-full items-center gap-3 rounded-md px-3 text-small font-medium text-muted hover:bg-primary-soft hover:text-text">
        <CircleUser size={20} aria-hidden="true" className="shrink-0" />
        <span className={expanded ? 'truncate' : 'sr-only'}>Account</span>
      </Popover.Trigger>
      {/* Not portalled, and focus stays on the trigger, so Tab moves straight into the menu. */}
      <Popover.Content
          onCloseAutoFocus={(event) => {
            // After a link, focus belongs to the new page's heading (useRouteFocus), not the trigger.
            if (followedLink.current) event.preventDefault()
            followedLink.current = false
          }}
        side={expanded ? 'top' : 'right'}
        align="start"
        sideOffset={8}
        onOpenAutoFocus={(event) => event.preventDefault()}
        className="z-50 w-56 rounded-lg border border-border bg-surface-raised p-1 shadow-elev-2"
      >
        <nav aria-label="Account">
          <Popover.Close asChild>
            <Link onClick={() => (followedLink.current = true)} to="/settings" className={ITEM}>
              Settings
            </Link>
          </Popover.Close>
          <Popover.Close asChild>
            <Link onClick={() => (followedLink.current = true)} to="/privacy" className={ITEM}>
              Privacy center
            </Link>
          </Popover.Close>
        </nav>
      </Popover.Content>
    </Popover.Root>
  )
}
