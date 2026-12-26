import { expect, test } from '@playwright/test'

const answer = {
  answer: 'Cataract surgery is covered up to ₹40,000 per eye.',
  sources: ['sample-policy.pdf'],
  num_contexts: 2,
}

test('ask a question and see the answer, then recover from a server error', async ({ page }) => {
  let failNext = true
  await page.route('**/api/v1/query', (route) =>
    failNext
      ? route.fulfill({
          status: 502,
          json: { error: { code: 'upstream_error', message: 'Could not reach the job queue', request_id: 'r1' } },
        })
      : route.fulfill({ status: 202, json: { event_id: '01JE2EEVENT0001' } }),
  )
  await page.route('**/api/v1/runs/*', (route) => route.fulfill({ json: { status: 'Completed', output: answer } }))

  await page.goto('/ask')
  await page.getByLabel('Your question').fill('Is cataract covered?')
  await page.getByRole('button', { name: 'Ask' }).click()
  await expect(page.getByRole('alert')).toContainText('Could not reach the job queue')

  failNext = false
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect(page.getByText(answer.answer)).toBeVisible()
  await expect(page.getByText('sample-policy.pdf')).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('skip link moves focus to the main content', async ({ page, isMobile }) => {
  test.skip(isMobile, 'keyboard skip link is a desktop interaction')
  await page.goto('/ask')
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  await page.keyboard.press('Tab')
  const skip = page.getByRole('link', { name: 'Skip to content' })
  await expect(skip).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.locator('main')).toBeFocused()
})

test('a failing run-status endpoint ends in a stable error with Retry', async ({ page }) => {
  let failStatus = true
  let eventCount = 0
  let statusCalls = 0
  await page.route('**/api/v1/query', (route) => {
    eventCount += 1
    return route.fulfill({ status: 202, json: { event_id: `01JE2EEVENT00${eventCount}0` } })
  })
  await page.route('**/api/v1/runs/*', (route) => {
    statusCalls += 1
    return failStatus
      ? route.fulfill({ status: 500, json: { error: { code: 'internal_error', message: 'Something went wrong on our side.', request_id: 'r2' } } })
      : route.fulfill({ json: { status: 'Completed', output: answer } })
  })
  await page.clock.install()
  await page.goto('/ask')
  await page.getByLabel('Your question').fill('Is cataract covered?')
  await page.getByRole('button', { name: 'Ask' }).click()
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('Something went wrong on our side.')
  // Polling has stopped: no further status calls over more than one poll interval, and the error stays.
  const callsAtError = statusCalls
  await page.clock.runFor(5000)
  expect(statusCalls).toBe(callsAtError)
  await expect(alert).toBeVisible()
  await expect(page.getByRole('button', { name: 'Ask' })).toBeEnabled()

  failStatus = false
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect(page.getByText(answer.answer)).toBeVisible()
  await expect(alert).toHaveCount(0)
})
