import { useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'

export type Tab<Id extends string> = { id: Id; label: string }

type Props<Id extends string> = {
  label: string
  tabs: readonly Tab<Id>[]
  selected: Id
  onSelect: (id: Id) => void
  children: ReactNode
}

/** WAI-ARIA tabs with automatic activation off: arrows, Home and End move focus, Enter or Space
 * selects. The indicator slides with transform only (UI_DESIGN.md 3.4); the panel cross-fades. */
export default function Tabs<Id extends string>({ label, tabs, selected, onSelect, children }: Props<Id>) {
  const refs = useRef(new Map<Id, HTMLButtonElement>())
  const [indicator, setIndicator] = useState({ left: 0, width: 0 })

  useLayoutEffect(() => {
    const measure = () => {
      const button = refs.current.get(selected)
      if (button) setIndicator({ left: button.offsetLeft, width: button.offsetWidth })
    }
    measure()
    window.addEventListener('resize', measure)
    return () => window.removeEventListener('resize', measure)
  }, [selected])

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const { key } = event
    const ids = tabs.map(({ id }) => id)
    const focused = ids.findIndex((id) => refs.current.get(id) === document.activeElement)
    if (focused === -1) return
    const next = { ArrowRight: focused + 1, ArrowLeft: focused - 1, Home: 0, End: ids.length - 1 }[key]
    if (next === undefined) return
    event.preventDefault()
    const id = ids[(next + ids.length) % ids.length]
    if (id !== undefined) refs.current.get(id)?.focus()
  }

  return (
    <div className="flex flex-col gap-5">
      <div className="relative -mx-4 overflow-x-auto px-4 md:mx-0 md:px-0">
        {/* The tabs take focus, not the list (WAI-ARIA tabs pattern). */}
        {/* oxlint-disable-next-line jsx-a11y/interactive-supports-focus */}
        <div role="tablist" aria-label={label} onKeyDown={handleKeyDown} className="relative flex min-w-max gap-1 border-b border-border">
          {tabs.map(({ id, label: name }) => {
            const active = id === selected
            return (
              <button
                key={id}
                ref={(node) => {
                  if (node) refs.current.set(id, node)
                  else refs.current.delete(id)
                }}
                type="button"
                role="tab"
                id={`tab-${id}`}
                aria-selected={active}
                aria-controls={`panel-${id}`}
                tabIndex={active ? 0 : -1}
                onClick={() => onSelect(id)}
                className={`min-h-11 rounded-t-sm px-3 text-small font-medium transition-colors duration-(--motion-instant) ${active ? 'text-text' : 'text-muted hover:text-text'}`}
              >
                {name}
              </button>
            )
          })}
          <span
            aria-hidden="true"
            className="tab-indicator absolute bottom-0 left-0 h-0.5 w-px origin-left bg-primary"
            style={{ transform: `translateX(${indicator.left}px) scaleX(${indicator.width})` }}
          />
        </div>
      </div>
      <div key={selected} role="tabpanel" id={`panel-${selected}`} aria-labelledby={`tab-${selected}`} tabIndex={0} className="tab-panel focus-visible:outline-none">
        {children}
      </div>
    </div>
  )
}
