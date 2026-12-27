// Acceptance for feature 1.14 (Home), in the real app against the real API.
// 1. Every data surface shows loading, empty, error with retry and data (refetching: unit tests).
// 2. Needs review fields are visually distinct (see policy.spec.ts for the summary card).
// 3. Matches the design at desktop and mobile widths, in both themes (axe, no overflow, layout checks).
import { AxeBuilder } from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'
import { policyPdf } from './policyPdf'
import { settled } from './settled'
import { uploadPolicy } from './upload'

const noop = () => {}
const AXE_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']
const POLICIES = '/api/v1/policies'

async function noHorizontalOverflow(page: Page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  expect(overflow).toBeLessThanOrEqual(0)
}

// Opens Home and waits until the app has its session (the gate renders no heading while it starts one).
async function openHome(page: Page) {
  await page.goto('/home')
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
}

async function readyPolicy(page: Page, renewsInDays = 30) {
  const done = await uploadPolicy(page.request, 'arogya-shield.pdf', policyPdf({ renewsInDays }))
  expect(done.status()).toBe(202)
  // The reading runs in the API process; wait until the summary is there.
  await expect
    .poll(async () => {
      const list = (await (await page.request.get(POLICIES)).json()) as { items: { status: string }[] }
      return list.items.map(({ status }) => status)
    }, { timeout: 30_000 })
    .toEqual(['ready'])
}

test('a new session sees the empty Home with a way to add a first policy', async ({ page }) => {
  await page.goto('/home')
  const policies = page.getByRole('region', { name: 'Your policies' })
  await expect(policies.getByText('Add your first policy')).toBeVisible()
  await policies.getByRole('link', { name: 'Add your first policy' }).click()
  await expect(page).toHaveURL(/\/policies$/)
})

test('Home shows a ready policy card with its key numbers, a heads-up that cites its clause, and opens the policy', async ({ page }) => {
  await openHome(page)
  await readyPolicy(page, 30)
  await page.reload()
  const policies = page.getByRole('region', { name: 'Your policies' })
  const card = policies.getByRole('link', { name: /Arogya Shield Gold/ })
  await expect(card).toBeVisible()
  await expect(card).toContainText('Synthetic Health Insurance Ltd')
  await expect(card).toContainText('₹5,00,000')
  await expect(card).toContainText('Renews in 30 days')
  await expect(card).toContainText('Ready')

  const headsUp = page.getByRole('region', { name: 'Heads-up' })
  await expect(headsUp).toContainText('Renewal in 30 days')
  await headsUp.getByRole('button', { name: /Source/ }).first().click()
  await expect(page.getByRole('dialog')).toContainText('Page 1')

  await page.keyboard.press('Escape')
  await card.click()
  await expect(page).toHaveURL(/\/policies\/[0-9a-f-]{36}$/)
  await expect(page.getByRole('heading', { level: 1, name: 'Arogya Shield Gold' })).toBeVisible()
})

test('Home shows a skeleton while policies load', async ({ page }) => {
  let release = noop
  const held = new Promise<void>((resolve) => (release = resolve))
  await page.route((url) => url.pathname === POLICIES, async (route) => {
    await held
    await route.continue()
  })
  await page.goto('/home')
  const policies = page.getByRole('region', { name: 'Your policies' })
  await expect(policies.getByText('Loading your policies…')).toBeVisible()
  release()
  await expect(policies.getByText('Add your first policy')).toBeVisible()
})

test('Home shows an error with a working Retry when policies fail to load', async ({ page }) => {
  // Fails until Retry is pressed (the app also retries by itself first).
  let failing = true
  await page.route((url) => url.pathname === POLICIES, async (route) => {
    if (failing) {
      await route.fulfill({ status: 500, json: { error: { code: 'internal', message: 'Something went wrong on our side.', request_id: 'req-e2e' } } })
      return
    }
    await route.continue()
  })
  await page.goto('/home')
  const policies = page.getByRole('region', { name: 'Your policies' })
  await expect(policies.getByRole('alert')).toContainText('Something went wrong on our side.')
  failing = false
  const listed = page.waitForResponse((res) => new URL(res.url()).pathname === POLICIES && res.ok())
  await policies.getByRole('button', { name: 'Retry' }).click()
  await listed
  await expect(policies.getByText('Add your first policy')).toBeVisible()
})

test('the Ask bar sends the question to Ask', async ({ page }) => {
  await page.goto('/home')
  const bar = page.getByRole('search', { name: 'Ask about your policy' })
  await bar.getByRole('textbox', { name: 'Your question' }).fill('Is cataract surgery covered?')
  await bar.getByRole('button', { name: 'Ask' }).click()
  // Ask asks it straight away (1.17).
  await expect(page).toHaveURL(/\/ask/)
  await expect(page.getByRole('log', { name: 'Conversation' })).toContainText('Is cataract surgery covered?')
})

for (const scheme of ['light', 'dark'] as const) {
  test(`Home with a policy has no accessibility violations and fits the screen (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme })
    await openHome(page)
    await readyPolicy(page, 20)
    await page.reload()
    await expect(page.getByRole('region', { name: 'Your policies' }).getByRole('link', { name: /Arogya Shield Gold/ })).toBeVisible()
    await expect(page.getByRole('region', { name: 'Heads-up' })).toContainText('Renewal in 20 days')
    await noHorizontalOverflow(page)
    await settled(page)
    const scan = await new AxeBuilder({ page }).withTags(AXE_TAGS).analyze()
    expect(scan.violations).toEqual([])
  })
}
