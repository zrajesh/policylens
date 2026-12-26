import { describe, expect, it } from 'vitest'
import { TABS, isTabCurrent, isWithin } from './navigation'

function tab(label: string) {
  const found = TABS.find((candidate) => candidate.label === label)
  if (!found) throw new Error(`no tab ${label}`)
  return found
}

describe('isWithin', () => {
  it('matches the path itself and paths below it', () => {
    expect(isWithin('/ask', '/ask')).toBe(true)
    expect(isWithin('/ask/abc', '/ask')).toBe(true)
  })

  it('does not match a path that only shares a prefix', () => {
    expect(isWithin('/asking', '/ask')).toBe(false)
    expect(isWithin('/', '/ask')).toBe(false)
  })
})

describe('isTabCurrent', () => {
  it.each([
    ['/home', 'Home'],
    ['/ask', 'Ask'],
    ['/ask/c-1', 'Ask'],
    ['/policies/p-1', 'Policies'],
    ['/tools/claim', 'Tools'],
    ['/tools/compare', 'Tools'],
    ['/settings', 'Me'],
    ['/privacy', 'Me'],
  ])('%s marks %s as the current tab, and only it', (pathname, label) => {
    const current = TABS.filter((candidate) => isTabCurrent(pathname, candidate)).map(({ label: name }) => name)
    expect(current).toEqual([label])
  })

  it('marks no tab on a page outside the tabs', () => {
    expect(TABS.some((candidate) => isTabCurrent('/admin', candidate))).toBe(false)
    expect(isTabCurrent('/homework', tab('Home'))).toBe(false)
  })
})
