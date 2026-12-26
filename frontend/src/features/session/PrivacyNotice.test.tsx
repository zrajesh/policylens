import { render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'
import PrivacyNotice from './PrivacyNotice'

it('says plainly: no account, deleted after 7 days, private to this browser', () => {
  render(<PrivacyNotice />)
  const notice = screen.getByRole('region', { name: 'Your privacy' })
  expect(notice).toHaveTextContent('No account needed.')
  expect(notice).toHaveTextContent('Your files are deleted after 7 days.')
  expect(notice).toHaveTextContent('Your data is private to this browser.')
  expect(notice).toHaveTextContent('Clearing cookies or using another browser starts fresh.')
})
