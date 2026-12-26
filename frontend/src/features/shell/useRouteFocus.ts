import { useRouter } from '@tanstack/react-router'
import { useEffect } from 'react'

/** After a navigation to a new page, focus its main heading so screen readers announce it and
 * keyboard users continue from the top of the content. The first page load leaves focus alone. */
export default function useRouteFocus(): void {
  const router = useRouter()

  useEffect(
    () =>
      router.subscribe('onRendered', (event) => {
        const { fromLocation, toLocation } = event
        if (!fromLocation || fromLocation.pathname === toLocation.pathname) return
        // The router restores or resets scroll itself; focusing must not scroll.
        requestAnimationFrame(() => document.querySelector<HTMLElement>('#main h1')?.focus({ preventScroll: true }))
      }),
    [router],
  )
}
