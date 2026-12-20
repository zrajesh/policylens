import { useCallback, useState, useSyncExternalStore } from 'react'
import {
  applyPreference,
  readPreference,
  resolveTheme,
  savePreference,
  subscribeToSystemTheme,
  systemPrefersDark,
  type ResolvedTheme,
  type ThemePreference,
} from './theme'

type UseTheme = {
  preference: ThemePreference
  resolved: ResolvedTheme
  setPreference: (next: ThemePreference) => void
}

export default function useTheme(): UseTheme {
  const [preference, setState] = useState<ThemePreference>(readPreference)
  const prefersDark = useSyncExternalStore(subscribeToSystemTheme, systemPrefersDark, () => false)

  const setPreference = useCallback((next: ThemePreference) => {
    setState(next)
    savePreference(next)
    applyPreference(next)
  }, [])

  return { preference, resolved: resolveTheme(preference, prefersDark), setPreference }
}
