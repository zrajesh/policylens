import { useEffect, useState } from 'react'

const THRESHOLD_PX = 8
const TOP_ZONE_PX = 56

/** True after the page scrolls down past the top zone, false again as soon as it scrolls up. */
export default function useHideOnScroll(): boolean {
  const [hidden, setHidden] = useState(false)

  useEffect(() => {
    let last = window.scrollY
    function onScroll() {
      const y = window.scrollY
      const delta = y - last
      if (Math.abs(delta) < THRESHOLD_PX) return
      setHidden(delta > 0 && y > TOP_ZONE_PX)
      last = y
    }
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [])

  return hidden
}
