// Acceptance for feature 1.14 (Policy detail), in the real app against the real API.
// 1. Every data surface shows loading, empty, error with retry and data (refetching: unit tests).
// 2. Needs review fields are visually distinct.
// 3. Matches the design at desktop and mobile widths, in both themes (axe, no overflow, layout checks).
import { AxeBuilder } from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'
import { policyPdf } from './policyPdf'
import { settled } from './settled'
import { uploadPolicy } from './upload'

const noop = () => {}
const AXE_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']
const CSRF = { 'X-Requested-With': 'policylens' }

type Listed = { items: { id: string; status: string }[] }

// Opens Home and waits until the app has its session (the gate renders no heading while it starts one).
async function openHome(page: Page) {
  await page.goto('/home')
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
}

async function readyPolicy(page: Page): Promise<string> {
  const done = await uploadPolicy(page.request, 'arogya-shield.pdf', policyPdf({ renewsInDays: 45 }))
  expect(done.status()).toBe(202)
  const { policy_id: id } = (await done.json()) as { policy_id: string }
  await expect
    .poll(async () => ((await (await page.request.get('/api/v1/policies')).json()) as Listed).items.find((item) => item.id === id)?.status, { timeout: 30_000 })
    .toBe('ready')
  return id
}

const summaryPath = (id: string) => `/api/v1/policies/${id}/summary`

test('the summary card shows each key number with a source that opens its clause', async ({ page }) => {
  await openHome(page)
  const id = await readyPolicy(page)
  await page.goto(`/policies/${id}`)

  await expect(page.getByRole('heading', { level: 1, name: 'Arogya Shield Gold' })).toBeVisible()
  const header = page.getByRole('region', { name: 'Policy' })
  await expect(header).toContainText('Synthetic Health Insurance Ltd')

  const card = page.getByRole('region', { name: 'Summary' })
  const tile = (label: string) => card.getByRole('group', { name: label })
  await expect(tile('Sum insured')).toContainText('₹5,00,000')
  await expect(tile('Co-pay')).toContainText('10%')
  await expect(tile('Room rent limit')).toContainText('1% of sum insured per day')
  await expect(tile('Pre-existing disease waiting period')).toContainText('36 months')
  await expect(tile('Deductible')).toContainText('None')

  await tile('Co-pay').getByRole('button', { name: 'Source for Co-pay' }).click()
  const source = page.getByRole('dialog', { name: 'Source for Co-pay' })
  await expect(source).toContainText('A co-payment of 10% applies to every admissible claim.')
  await expect(source).toContainText('Page 1')
  await expect(source).toContainText('5.2')
})

test('a field that needs review looks different from a confident one', async ({ page }) => {
  await openHome(page)
  const id = await readyPolicy(page)
  // Mark co-pay as low confidence in the real response.
  await page.route((url) => url.pathname === summaryPath(id), async (route) => {
    const response = await route.fetch()
    const body = (await response.json()) as { fields: { key: string; confidence: number; needs_review: boolean }[] }
    for (const field of body.fields) if (field.key === 'co_pay') Object.assign(field, { confidence: 0.4, needs_review: true })
    await route.fulfill({ response, json: body })
  })
  await page.goto(`/policies/${id}`)
  const card = page.getByRole('region', { name: 'Summary' })
  const review = card.getByRole('group', { name: 'Co-pay' })
  const confident = card.getByRole('group', { name: 'Sum insured' })
  await expect(review).toContainText('Needs review')
  await expect(confident).not.toContainText('Needs review')
  const style = (tile: typeof review) => tile.locator('[data-value]').evaluate((el) => getComputedStyle(el).textDecorationStyle + ' ' + getComputedStyle(el).textDecorationLine)
  expect(await style(review)).toBe('dotted underline')
  expect(await style(confident)).not.toContain('dotted')
})

test('the summary shows a skeleton while it loads, and an error with a working Retry', async ({ page }) => {
  await openHome(page)
  const id = await readyPolicy(page)
  let release = noop
  const held = new Promise<void>((resolve) => (release = resolve))
  // Fails until Retry is pressed (the app also retries by itself first).
  let failing = true
  await page.route((url) => url.pathname === summaryPath(id), async (route) => {
    await held
    if (failing) {
      await route.fulfill({ status: 500, json: { error: { code: 'internal', message: 'Something went wrong on our side.', request_id: 'req-e2e' } } })
      return
    }
    await route.continue()
  })
  await page.goto(`/policies/${id}`)
  const card = page.getByRole('region', { name: 'Summary' })
  await expect(card.getByText('Loading the summary…')).toBeVisible()
  release()
  await expect(card.getByRole('alert')).toContainText('Something went wrong on our side.')
  failing = false
  await card.getByRole('button', { name: 'Retry' }).click()
  await expect(card.getByRole('group', { name: 'Sum insured' })).toContainText('₹5,00,000')
})

test('a policy still being read says so instead of an empty card', async ({ page }) => {
  await openHome(page)
  const made = await page.request.post('/api/v1/policies', { headers: CSRF, data: { name: 'Family floater' } })
  const { id } = (await made.json()) as { id: string }
  await page.goto(`/policies/${id}`)
  await expect(page.getByRole('heading', { level: 1, name: 'Family floater' })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Summary' })).toContainText("We're still reading this policy")
})

test("a policy that isn't there, or isn't yours, shows a not-found message", async ({ page }) => {
  await page.goto('/policies/00000000-0000-4000-8000-000000000000')
  await expect(page.getByRole('heading', { level: 1, name: "We couldn't find this policy" })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Go to your policies' })).toBeVisible()
})

test('tabs show coverage, exclusions (searchable), waiting periods and documents', async ({ page }) => {
  await openHome(page)
  const id = await readyPolicy(page)
  await page.goto(`/policies/${id}`)
  const tabs = page.getByRole('tablist', { name: 'Policy sections' })
  await expect(tabs.getByRole('tab')).toHaveText(['Overview', 'Coverage', 'Exclusions', 'Waiting periods', 'Documents'])

  await tabs.getByRole('tab', { name: 'Exclusions' }).click()
  const exclusions = page.getByRole('tabpanel', { name: 'Exclusions' })
  await expect(exclusions.getByRole('listitem')).toHaveCount(5)
  await exclusions.getByRole('searchbox', { name: 'Search exclusions' }).fill('dental')
  await expect(exclusions.getByRole('listitem')).toHaveCount(1)
  await expect(exclusions.getByRole('listitem')).toContainText('Dental care')

  // Arrow keys move between tabs.
  await tabs.getByRole('tab', { name: 'Exclusions' }).focus()
  await page.keyboard.press('ArrowRight')
  await expect(tabs.getByRole('tab', { name: 'Waiting periods' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('tabpanel', { name: 'Waiting periods' })).toContainText('36 months')

  await tabs.getByRole('tab', { name: 'Documents' }).click()
  await expect(page.getByRole('tabpanel', { name: 'Documents' })).toContainText('arogya-shield.pdf')
  await expect(page.getByRole('tabpanel', { name: 'Documents' })).toContainText('Ready')
})

test('the policy can be renamed and deleted from its menu', async ({ page }) => {
  await openHome(page)
  const id = await readyPolicy(page)
  await page.goto(`/policies/${id}`)
  await page.getByRole('button', { name: 'Policy actions' }).click()
  await page.getByRole('menuitem', { name: 'Rename' }).click()
  const rename = page.getByRole('dialog', { name: 'Rename policy' })
  const name = rename.getByRole('textbox', { name: 'Name' })
  await name.fill('   ')
  await rename.getByRole('button', { name: 'Save' }).click()
  await expect(rename).toContainText('Give the policy a name.')
  await name.fill('My family cover')
  await rename.getByRole('button', { name: 'Save' }).click()
  await expect(rename).toBeHidden()
  await expect(page.getByRole('region', { name: 'Policy' })).toContainText('My family cover')

  await page.getByRole('button', { name: 'Policy actions' }).click()
  await page.getByRole('menuitem', { name: 'Delete' }).click()
  const confirm = page.getByRole('alertdialog', { name: 'Delete this policy?' })
  await confirm.getByRole('button', { name: 'Delete policy' }).click()
  await expect(page).toHaveURL(/\/policies$/)
  const gone = await page.request.get(`/api/v1/policies/${id}`)
  expect(gone.status()).toBe(404)
})

for (const scheme of ['light', 'dark'] as const) {
  test(`the policy detail has no accessibility violations and fits the screen (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme })
    await openHome(page)
    const id = await readyPolicy(page)
    await page.goto(`/policies/${id}`)
    const card = page.getByRole('region', { name: 'Summary' })
    await expect(card.getByRole('group', { name: 'Sum insured' })).toBeVisible()
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    expect(overflow).toBeLessThanOrEqual(0)
    // Key numbers sit in a grid: two or more per row from tablet width, one per row on a phone.
    const columns = await card.locator('[data-tiles]').evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(' ').length)
    const width = page.viewportSize()?.width ?? 0
    expect(columns).toBe(width >= 640 ? (width >= 1024 ? 3 : 2) : 1)
    for (const tab of ['Overview', 'Exclusions', 'Documents']) {
      // One tab after another: each scan reads the panel that is open.
      // oxlint-disable-next-line no-await-in-loop
      await page.getByRole('tab', { name: tab }).click()
      // oxlint-disable-next-line no-await-in-loop
      await settled(page)
      // oxlint-disable-next-line no-await-in-loop
      const scan = await new AxeBuilder({ page }).withTags(AXE_TAGS).analyze()
      expect(scan.violations).toEqual([])
    }
  })
}
