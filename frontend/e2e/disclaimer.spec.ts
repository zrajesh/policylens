// Acceptance for feature 1.19: the disclaimer is always visible on Ask, at desktop and mobile widths:
// on arrival, after scrolling to the bottom of a long page, and while and after asking.
import { expect, test, type Page } from '@playwright/test'

const DISCLAIMER = 'Informational only. Confirm with your insurer before treatment.'

async function inView(page: Page) {
  const note = page.getByRole('note', { name: 'Disclaimer' })
  await expect(note).toHaveText(DISCLAIMER)
  await expect(note).toBeInViewport()
}

test('the disclaimer stays in view on Ask', async ({ page }) => {
  await page.goto('/ask')
  await expect(page.getByRole('heading', { level: 1, name: 'Ask about your policy' })).toBeVisible()
  await inView(page)

  // Make the Ask page long (as a long conversation would), then scroll to the end: the note is still in view.
  await page.evaluate(() => {
    const filler = document.createElement('div')
    filler.style.height = '3000px'
    document.querySelector('#main h1')?.parentElement?.append(filler)
  })
  await page.mouse.wheel(0, 4000)
  await page.waitForFunction(() => window.scrollY > 1000)
  await inView(page)
  await page.mouse.wheel(0, -200)
  await inView(page)

  await page.getByLabel('Your question').fill('Is cataract surgery covered?')
  await page.getByRole('button', { name: 'Ask' }).click()
  await inView(page)
})
