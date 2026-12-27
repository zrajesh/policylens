// Acceptance for feature 1.9, direct upload to storage, in the real app against the real API.
// The file goes from the browser to the storage link, never through /api/v1.
import { AxeBuilder } from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import { syntheticPdf } from './pdf'

const AXE_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']

function unique(text: string): Buffer {
  return syntheticPdf(`${text} Copy ${Math.random().toString(36).slice(2, 10)}.`)
}

test('a policy PDF uploads straight to storage and is read', async ({ page }) => {
  const apiBodies: number[] = []
  const storagePuts: string[] = []
  page.on('request', (req) => {
    const { pathname } = new URL(req.url())
    const size = req.postDataBuffer()?.length ?? 0
    if (pathname.startsWith('/api/v1/')) apiBodies.push(size)
    if (req.method() === 'PUT') storagePuts.push(pathname)
  })
  const file = unique('Cataract surgery is covered up to 40000 rupees per eye.')
  await page.goto('/policies')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Your policies')
  await page.getByLabel('Policy PDF', { exact: true }).setInputFiles({ name: 'star-health.pdf', mimeType: 'application/pdf', buffer: file })
  await page.getByRole('button', { name: 'Read policy' }).click()
  await expect(page.getByText(/sections? from star-health\.pdf/)).toBeVisible({ timeout: 30_000 })

  // One PUT, to storage; the API saw only small JSON bodies. "ready" below shows every byte arrived.
  expect(storagePuts).toHaveLength(1)
  expect(storagePuts[0]).not.toMatch(/^\/api\//)
  expect(Math.max(...apiBodies)).toBeLessThan(2048)
  const listed = await page.request.get('/api/v1/policies')
  expect(((await listed.json()) as { items: { name: string; status: string }[] }).items).toEqual([
    expect.objectContaining({ name: 'star-health', status: 'ready' }),
  ])
  const scan = await new AxeBuilder({ page }).withTags(AXE_TAGS).analyze()
  expect(scan.violations).toEqual([])
})

test('a file that is not a PDF is refused with a clear reason and uses no slot', async ({ page }) => {
  await page.goto('/policies')
  await page.getByLabel('Policy PDF', { exact: true }).setInputFiles({ name: 'notes.txt', mimeType: 'text/plain', buffer: Buffer.from('hello') })
  await page.getByRole('button', { name: 'Read policy' }).click()
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('Only PDF files can be added')
  await expect(alert.getByRole('button', { name: 'Retry' })).toHaveCount(0)
  const session = await page.request.get('/api/v1/session')
  expect(((await session.json()) as { policy_count: number }).policy_count).toBe(0)
})

test('the same file twice is reported as a duplicate', async ({ page }) => {
  const file = unique('Room rent is capped at 1 percent of the sum insured.')
  await page.goto('/policies')
  const input = page.getByLabel('Policy PDF', { exact: true })
  await input.setInputFiles({ name: 'wording.pdf', mimeType: 'application/pdf', buffer: file })
  await page.getByRole('button', { name: 'Read policy' }).click()
  await expect(page.getByText(/sections? from wording\.pdf/)).toBeVisible({ timeout: 30_000 })
  await input.setInputFiles({ name: 'wording copy.pdf', mimeType: 'application/pdf', buffer: file })
  await page.getByRole('button', { name: 'Read policy' }).click()
  await expect(page.getByRole('alert')).toContainText("You've already added this file")
  const session = await page.request.get('/api/v1/session')
  expect(((await session.json()) as { policy_count: number }).policy_count).toBe(1)
})

test('a failed upload to storage can be retried', async ({ page }) => {
  let failPut = true
  await page.route('**/_sim/storage/**', (route) =>
    failPut && route.request().method() === 'PUT' ? route.abort('connectionreset') : route.continue(),
  )
  await page.goto('/policies')
  await page.getByLabel('Policy PDF', { exact: true }).setInputFiles({
    name: 'retry.pdf',
    mimeType: 'application/pdf',
    buffer: unique('Ambulance cover up to 2000 rupees.'),
  })
  await page.getByRole('button', { name: 'Read policy' }).click()
  await expect(page.getByRole('alert')).toContainText("We couldn't upload the file")
  failPut = false
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect(page.getByText(/sections? from retry\.pdf/)).toBeVisible({ timeout: 30_000 })
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('dropping offline during the upload, again and again, never uses up the policy slots', async ({ page, context }) => {
  let drops = 0
  await page.route('**/_sim/storage/**', async (route) => {
    if (route.request().method() === 'PUT' && drops < 3) {
      drops += 1
      await context.setOffline(true) // the cleanup that follows fails too
      await route.abort('internetdisconnected')
      return
    }
    await route.continue()
  })
  await page.goto('/policies')
  await page.getByLabel('Policy PDF', { exact: true }).setInputFiles({
    name: 'flaky.pdf',
    mimeType: 'application/pdf',
    buffer: unique('Day care procedures are covered.'),
  })
  await page.getByRole('button', { name: 'Read policy' }).click()
  async function backOnlineAndRetry() {
    await expect(page.getByRole('alert')).toContainText("We couldn't upload the file")
    await context.setOffline(false)
    await page.getByRole('button', { name: 'Retry' }).click()
  }
  await backOnlineAndRetry()
  await backOnlineAndRetry()
  await backOnlineAndRetry()
  await expect(page.getByText(/sections? from flaky\.pdf/)).toBeVisible({ timeout: 30_000 })
  const session = await page.request.get('/api/v1/session')
  expect(((await session.json()) as { policy_count: number }).policy_count).toBe(1)
  const listed = await page.request.get('/api/v1/policies')
  expect(((await listed.json()) as { items: unknown[] }).items).toHaveLength(1)
})

test('a lost complete response never deletes the kept policy, and Retry finishes the upload', async ({ page, context }) => {
  let lose = true
  await page.route('**/api/v1/documents/*/complete', async (route) => {
    if (!lose) return route.continue()
    lose = false
    await route.fetch() // the server keeps the file...
    await context.setOffline(true) // ...but the answer never arrives, and the cleanup can't run either
    return route.abort('internetdisconnected')
  })
  await page.goto('/policies')
  await page.getByLabel('Policy PDF', { exact: true }).setInputFiles({
    name: 'net.pdf',
    mimeType: 'application/pdf',
    buffer: unique('Organ donor expenses are covered.'),
  })
  await page.getByRole('button', { name: 'Read policy' }).click()
  await expect(page.getByRole('alert')).toBeVisible()
  await context.setOffline(false)
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect(page.getByText(/(Added|sections? from) net\.pdf/)).toBeVisible({ timeout: 30_000 })
  const listed = await page.request.get('/api/v1/policies')
  expect(((await listed.json()) as { items: { name: string }[] }).items).toEqual([expect.objectContaining({ name: 'net' })])
})

test('after a lost complete response, choosing a different file never touches the policy that kept the first', async ({ page, context }) => {
  let lose = true
  await page.route('**/api/v1/documents/*/complete', async (route) => {
    if (!lose) return route.continue()
    lose = false
    await route.fetch() // the server keeps the first file...
    await context.setOffline(true) // ...but the answer never arrives
    return route.abort('internetdisconnected')
  })
  await page.goto('/policies')
  const input = page.getByLabel('Policy PDF', { exact: true })
  await input.setInputFiles({ name: 'first.pdf', mimeType: 'application/pdf', buffer: unique('Ambulance cover up to 2000 rupees.') })
  await page.getByRole('button', { name: 'Read policy' }).click()
  await expect(page.getByRole('alert')).toBeVisible()
  await context.setOffline(false)

  // A file that isn't a PDF: refused, and the first policy stays.
  await input.setInputFiles({ name: 'notes.txt', mimeType: 'text/plain', buffer: Buffer.from('plain text') })
  await page.getByRole('button', { name: 'Read policy' }).click()
  await expect(page.getByRole('alert')).toContainText('PDF')
  // Another PDF: a policy of its own, not merged into the first.
  await input.setInputFiles({ name: 'second.pdf', mimeType: 'application/pdf', buffer: unique('Day care procedures are covered.') })
  await page.getByRole('button', { name: 'Read policy' }).click()
  await expect(page.getByText(/(Added|sections? from) second\.pdf/)).toBeVisible({ timeout: 30_000 })

  const listed = await page.request.get('/api/v1/policies')
  const names = ((await listed.json()) as { items: { name: string }[] }).items.map(({ name }) => name).toSorted()
  expect(names).toEqual(['first', 'second'])
})

test('an upload in progress can be cancelled, and Retry carries on without another policy', async ({ page }) => {
  let hold = true
  await page.route('**/_sim/storage/**', async (route) => {
    if (hold) return // never answers until cancelled
    return route.continue()
  })
  await page.goto('/policies')
  await page.getByLabel('Policy PDF', { exact: true }).setInputFiles({
    name: 'slow.pdf',
    mimeType: 'application/pdf',
    buffer: unique('Maternity cover after 24 months.'),
  })
  // Cancel only once the file is on its way to storage: the policy exists and the browser knows it,
  // so the test is about cancelling an upload, not about a create call still in flight.
  const putSent = page.waitForRequest((req) => req.method() === 'PUT' && new URL(req.url()).pathname.startsWith('/_sim/storage/'))
  await page.getByRole('button', { name: 'Read policy' }).click()
  await putSent
  await page.getByRole('button', { name: 'Cancel' }).click()
  await expect(page.getByRole('alert')).toContainText('Upload cancelled')
  hold = false
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect(page.getByText(/(Added|sections? from) slow\.pdf/)).toBeVisible({ timeout: 30_000 })
  const listed = await page.request.get('/api/v1/policies')
  expect(((await listed.json()) as { items: unknown[] }).items).toHaveLength(1)
})

test('Cancel ends an attempt at once while an API call is stalled, and Retry finishes it', async ({ page }) => {
  let hold = true
  await page.route('**/api/v1/documents/*/complete', async (route) => {
    if (hold) return // the API never answers until cancelled
    return route.continue()
  })
  await page.goto('/policies')
  await page.getByLabel('Policy PDF', { exact: true }).setInputFiles({
    name: 'stalled.pdf',
    mimeType: 'application/pdf',
    buffer: unique('Ambulance cover up to 3000 rupees.'),
  })
  await page.getByRole('button', { name: 'Read policy' }).click()
  const cancel = page.getByRole('button', { name: 'Cancel' })
  await expect(cancel).toBeVisible()
  // Give the PUT time to finish, so the attempt is waiting on complete.
  await page.waitForRequest('**/api/v1/documents/*/complete')
  const pressed = Date.now()
  await cancel.click()
  await expect(page.getByRole('alert')).toContainText('Upload cancelled', { timeout: 3_000 })
  expect(Date.now() - pressed).toBeLessThan(3_000)
  hold = false
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect(page.getByText(/(Added|sections? from) stalled\.pdf/)).toBeVisible({ timeout: 30_000 })
  const listed = await page.request.get('/api/v1/policies')
  expect(((await listed.json()) as { items: unknown[] }).items).toHaveLength(1)
})
