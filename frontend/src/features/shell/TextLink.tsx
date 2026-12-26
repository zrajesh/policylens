import { Link, type LinkProps } from '@tanstack/react-router'
import type { ReactNode } from 'react'

/** An inline link in page copy, with a 44 px touch target. */
export default function TextLink({ to, children }: { to: LinkProps['to']; children: ReactNode }) {
  return (
    <Link to={to} className="inline-flex min-h-11 items-center font-medium text-primary underline-offset-4 hover:underline">
      {children}
    </Link>
  )
}
