import { Link, useRouterState } from '@tanstack/react-router'
import { useEffect, useRef, useState } from 'react'
import { TABS, isTabCurrent } from './navigation'
import useHideOnScroll from './useHideOnScroll'

/** Mobile navigation below 640 px (UI_DESIGN.md 4.2). Slides away on scroll down and back on scroll
 * up; with reduced motion it fades instead. Never hidden while it holds focus. */
export default function TabBar() {
  const scrolledAway = useHideOnScroll()
  const holdsFocus = useHoldsFocus()
  const hidden = scrolledAway && !holdsFocus.value
  const pathname = useRouterState({ select: (state) => state.location.pathname })

  return (
    <nav
      aria-label="Tabs"
      data-hidden={hidden ? 'true' : 'false'}
      ref={holdsFocus.ref}
      className="fixed inset-x-0 bottom-0 z-30 border-t border-border bg-surface pb-[env(safe-area-inset-bottom)] transition-[transform,opacity] duration-(--motion-standard) ease-standard data-[hidden=true]:pointer-events-none data-[hidden=true]:translate-y-full data-[hidden=true]:opacity-0 motion-reduce:data-[hidden=true]:translate-y-0 sm:hidden"
    >
      <ul className="grid grid-cols-5">
        {TABS.map((tab) => {
          const { label, to, icon: Icon } = tab
          const current = isTabCurrent(pathname, tab)
          return (
            <li key={label}>
              <Link
                to={to}
                aria-current={current ? 'page' : undefined}
                className={`flex min-h-14 flex-col items-center justify-center gap-0.5 text-caption font-medium ${current ? 'text-primary' : 'text-muted'}`}
              >
                <Icon size={22} aria-hidden="true" />
                {label}
              </Link>
            </li>
          )
        })}
      </ul>
    </nav>
  )
}

/** Whether focus is inside the element, so the bar can show itself while a keyboard user is on it. */
function useHoldsFocus() {
  const ref = useRef<HTMLElement>(null)
  const [value, setValue] = useState(false)

  useEffect(() => {
    const { current: el } = ref
    if (!el) return
    const update = () => setValue(el.matches(':focus-within'))
    const onFocusOut = (event: FocusEvent) => {
      const { relatedTarget } = event
      setValue(relatedTarget instanceof Node && el.contains(relatedTarget))
    }
    el.addEventListener('focusin', update)
    el.addEventListener('focusout', onFocusOut)
    return () => {
      el.removeEventListener('focusin', update)
      el.removeEventListener('focusout', onFocusOut)
    }
  }, [])

  return { ref, value }
}
