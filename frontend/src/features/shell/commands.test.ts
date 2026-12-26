import { describe, expect, it } from 'vitest'
import { COMMANDS, filterCommands } from './commands'

function labels(query: string) {
  return filterCommands(query).map(({ label }) => label)
}

describe('filterCommands', () => {
  it('lists every command for an empty or blank query', () => {
    expect(filterCommands('')).toBe(COMMANDS)
    expect(filterCommands('   ')).toBe(COMMANDS)
  })

  it('matches labels case-insensitively', () => {
    expect(labels('COMPARE')).toEqual(['Compare policies'])
  })

  it('matches keywords as well as labels', () => {
    expect(labels('invoice')).toEqual(['Bill check'])
    expect(labels('theme')).toEqual(['Settings'])
  })

  it('needs every word to match, in any order', () => {
    expect(labels('policies go')).toEqual(['Go to Policies'])
    expect(labels('go nowhere')).toEqual([])
  })

  it('keeps the original order of commands', () => {
    expect(labels('tool')).toEqual(['Claim readiness check', 'Bill check', 'Compare policies'])
  })

  it('points every command at a route of the app', () => {
    for (const { to } of COMMANDS) expect(to).toMatch(/^\/(ask|home|policies|tools\/(claim|bill|compare)|privacy|settings)$/)
  })
})
