import { afterEach, describe, expect, it, vi } from 'vitest'
import { STORAGE_KEY, applyPreference, readPreference, resolveTheme, savePreference } from './theme'

function memoryStorage(initial: Record<string, string> = {}) {
  const data = new Map(Object.entries(initial))
  return {
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => void data.set(key, value),
    removeItem: (key: string) => void data.delete(key),
    data,
  }
}

const throwing = {
  getItem: () => {
    throw new Error('blocked')
  },
  setItem: () => {
    throw new Error('blocked')
  },
  removeItem: () => {
    throw new Error('blocked')
  },
}

afterEach(() => {
  delete document.documentElement.dataset.theme
})

describe('readPreference', () => {
  it('defaults to system', () => expect(readPreference(memoryStorage())).toBe('system'))
  it('reads a saved choice', () => expect(readPreference(memoryStorage({ [STORAGE_KEY]: 'dark' }))).toBe('dark'))
  it('ignores junk', () => expect(readPreference(memoryStorage({ [STORAGE_KEY]: 'purple' }))).toBe('system'))
  it('survives blocked storage', () => expect(readPreference(throwing)).toBe('system'))
})

describe('savePreference', () => {
  it('stores light and dark, and clears for system', () => {
    const storage = memoryStorage()
    savePreference('dark', storage)
    expect(storage.data.get(STORAGE_KEY)).toBe('dark')
    savePreference('system', storage)
    expect(storage.data.has(STORAGE_KEY)).toBe(false)
  })
  it('does not throw when storage is blocked', () => {
    expect(() => savePreference('light', throwing)).not.toThrow()
  })
})

describe('applyPreference', () => {
  it('pins and unpins the theme on the root element', () => {
    applyPreference('dark')
    expect(document.documentElement.dataset.theme).toBe('dark')
    applyPreference('system')
    expect(document.documentElement.dataset.theme).toBeUndefined()
  })
})

describe('resolveTheme', () => {
  it.each([
    ['system', true, 'dark'],
    ['system', false, 'light'],
    ['light', true, 'light'],
    ['dark', false, 'dark'],
  ] as const)('%s with system dark=%s is %s', (preference, prefersDark, expected) => {
    expect(resolveTheme(preference, prefersDark)).toBe(expected)
  })
})

it('falls back when matchMedia is missing', async () => {
  vi.stubGlobal('matchMedia', undefined)
  const { systemPrefersDark } = await import('./theme')
  expect(systemPrefersDark()).toBe(false)
  vi.unstubAllGlobals()
})
