import * as RadioGroup from '@radix-ui/react-radio-group'
import { Monitor, Moon, Sun, type LucideIcon } from 'lucide-react'
import { THEME_OPTIONS, isThemePreference, type ThemePreference } from './theme'
import useTheme from './useTheme'

const LABELS: Record<ThemePreference, string> = { light: 'Light', dark: 'Dark', system: 'System' }
const ICONS: Record<ThemePreference, LucideIcon> = { light: Sun, dark: Moon, system: Monitor }

export default function ThemeSwitch() {
  const { preference, setPreference } = useTheme()

  function handleChange(value: string) {
    if (isThemePreference(value)) setPreference(value)
  }

  return (
    <RadioGroup.Root
      aria-label="Theme"
      value={preference}
      onValueChange={handleChange}
      orientation="horizontal"
      loop
      className="inline-flex rounded-md border border-border bg-surface p-0.5"
    >
      {THEME_OPTIONS.map((option) => {
        const Icon = ICONS[option]
        return (
          <RadioGroup.Item
            key={option}
            value={option}
            className="min-h-11 min-w-11 rounded-sm px-2 md:px-3 text-small font-medium text-muted transition-[color,background-color] duration-(--motion-instant) ease-standard hover:text-text data-[state=checked]:bg-primary-soft data-[state=checked]:text-text"
          >
            {/* Narrow screens show icons; the label stays as the accessible name. */}
            <Icon size={18} aria-hidden="true" className="mx-auto md:hidden" />
            <span className="max-md:sr-only">{LABELS[option]}</span>
          </RadioGroup.Item>
        )
      })}
    </RadioGroup.Root>
  )
}
