// Expected values from docs/UI_DESIGN.md section 3.1.
export const LIGHT = {
  '--bg': '#F7F8FA',
  '--surface': '#FFFFFF',
  '--surface-raised': '#FFFFFF',
  '--border': '#E3E7ED',
  '--text': '#0F1720',
  '--text-muted': '#5B6675',
  '--primary': '#0E7C74',
  '--primary-soft': '#E3F4F2',
  '--verdict-covered': '#15803D',
  '--verdict-partial': '#B45309',
  '--verdict-not-covered': '#B91C1C',
  '--verdict-unclear': '#475569',
} as const

export const DARK: Record<keyof typeof LIGHT, string> = {
  '--bg': '#0B0F14',
  '--surface': '#121821',
  '--surface-raised': '#18202B',
  '--border': '#243040',
  '--text': '#E8EDF3',
  '--text-muted': '#93A0B0',
  '--primary': '#2BB3A6',
  '--primary-soft': '#0F2E2C',
  '--verdict-covered': '#4ADE80',
  '--verdict-partial': '#FBBF24',
  '--verdict-not-covered': '#F87171',
  '--verdict-unclear': '#A3B1C2',
}

export function hexToRgb(hex: string): string {
  const value = Number.parseInt(hex.slice(1), 16)
  return `rgb(${(value >> 16) & 255}, ${(value >> 8) & 255}, ${value & 255})`
}
