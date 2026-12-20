import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it } from 'vitest'
import ThemeSwitch from './ThemeSwitch'
import { STORAGE_KEY } from './theme'

afterEach(() => {
  localStorage.clear()
  delete document.documentElement.dataset.theme
})

it('starts on System and pins the chosen theme', async () => {
  const user = userEvent.setup()
  render(<ThemeSwitch />)
  expect(screen.getByRole('radio', { name: 'System' })).toBeChecked()

  await user.click(screen.getByRole('radio', { name: 'Dark' }))
  expect(screen.getByRole('radio', { name: 'Dark' })).toBeChecked()
  expect(document.documentElement.dataset.theme).toBe('dark')
  expect(localStorage.getItem(STORAGE_KEY)).toBe('dark')

  await user.click(screen.getByRole('radio', { name: 'System' }))
  expect(document.documentElement.dataset.theme).toBeUndefined()
  expect(localStorage.getItem(STORAGE_KEY)).toBeNull()
})

it('restores a saved choice', () => {
  localStorage.setItem(STORAGE_KEY, 'light')
  render(<ThemeSwitch />)
  expect(screen.getByRole('radio', { name: 'Light' })).toBeChecked()
})
