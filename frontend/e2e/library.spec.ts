// Acceptance for feature 1.11, processing status, in the real app against the real API.
// 1. Status updates appear live without refresh.
// 2. Failed documents show the reason and Retry works.
// 3. The library shows loading, empty, error with retry and data states (refetching: unit tests).
import { AxeBuilder } from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import { syntheticPdf } from './pdf'
import { uploadPolicy } from './upload'

const AXE_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']

function unique(text: string): Buffer {
  return syntheticPdf(`${text} Copy ${Math.random().toString(36).slice(2, 10)}.`)
}

// A PDF with no text at all: the parser finds nothing to read, so the document fails with a reason.
function blank(): Buffer {
  return Buffer.concat([syntheticPdf(''), Buffer.from(`% ${Math.random().toString(36).slice(2)}\n`)])
}

test('a policy added elsewhere appears in the library and reaches Ready without a reload', async ({ page }) => {
  let navigations = 0
  let lists = 0
  page.on('framenavigated', (frame) => {
    if (frame === page.mainFrame()) navigations += 1
  })
  page.on('request', (req) => {
    if (new URL(req.url()).pathname === '/api/v1/documents') lists += 1
  })
  const streamOpen = page.waitForResponse((res) => new URL(res.url()).pathname === '/api/v1/documents/events')
  await page.goto('/policies')
  const library = page.getByRole('region', { name: 'Your library' })
  await expect(library.getByText('No policies yet. Add your policy PDF and ask anything about it.')).toBeVisible()
  await streamOpen
  const before = navigations

  // Another tab (same session) adds a policy; this page never reloads.
  const done = await uploadPolicy(page.request, 'star-health.pdf', unique('Cataract surgery is covered up to 40000 rupees per eye.'))
  expect(done.status()).toBe(202)
  const item = library.getByRole('listitem', { name: /star-health/ })
  await expect(item).toContainText('Ready', { timeout: 15_000 })
  await expect(item).toContainText('star-health.pdf')
  expect(navigations).toBe(before)
  expect(lists).toBe(1)

  const scan = await new AxeBuilder({ page }).withTags(AXE_TAGS).analyze()
  expect(scan.violations).toEqual([])
})

test('an upload from this page shows in the library as Ready', async ({ page }) => {
  await page.goto('/policies')
  await page.getByLabel('Policy PDF', { exact: true }).setInputFiles({ name: 'floater.pdf', mimeType: 'application/pdf', buffer: unique('Room rent is capped at 1 percent.') })
  await page.getByRole('button', { name: 'Read policy' }).click()
  const item = page.getByRole('region', { name: 'Your library' }).getByRole('listitem', { name: /floater/ })
  await expect(item).toContainText('Ready', { timeout: 30_000 })
})

test('a document that could not be read shows why, and Retry reads it again', async ({ page }) => {
  await page.goto('/policies')
  const library = page.getByRole('region', { name: 'Your library' })
  await expect(library.getByText(/No policies yet/)).toBeVisible()
  const done = await uploadPolicy(page.request, 'scan.pdf', blank())
  expect(done.status()).toBe(202)
  const item = library.getByRole('listitem', { name: /scan/ })
  await expect(item).toContainText("Couldn't read", { timeout: 15_000 })
  await expect(item.getByText("We couldn't read this file. It may be scanned at low quality. Try a clearer copy.")).toBeVisible()

  const retried = page.waitForResponse((res) => /\/api\/v1\/documents\/[^/]+\/retry$/.test(new URL(res.url()).pathname))
  await item.getByRole('button', { name: 'Retry reading scan.pdf' }).click()
  expect((await retried).status()).toBe(202)
  // The same blank file fails again: it was read again, and the reason is shown again.
  await expect(item).toContainText("Couldn't read", { timeout: 15_000 })
  await expect(item.getByRole('button', { name: 'Retry reading scan.pdf' })).toBeEnabled()

  const scan = await new AxeBuilder({ page }).withTags(AXE_TAGS).analyze()
  expect(scan.violations).toEqual([])
})

test('the library shows a skeleton while it loads, and an error with a working Retry', async ({ page }) => {
  let release: (() => void) | undefined
  const held = new Promise<void>((resolve) => {
    release = resolve
  })
  let fail = true
  await page.route('**/api/v1/documents', async (route) => {
    await held
    if (fail) await route.fulfill({ status: 500, json: { error: { code: 'internal_error', message: 'Something went wrong on our side.', request_id: 'req-e2e' } } })
    else await route.fallback()
  })
  await page.goto('/policies')
  const library = page.getByRole('region', { name: 'Your library' })
  await expect(library).toHaveAttribute('aria-busy', 'true')
  await expect(library.getByText('Loading your policies…')).toBeVisible()
  release?.()
  const alert = library.getByRole('alert')
  await expect(alert).toContainText('Something went wrong on our side.', { timeout: 15_000 })
  fail = false
  await alert.getByRole('button', { name: 'Retry' }).click()
  await expect(library.getByText(/No policies yet/)).toBeVisible()
  await expect(library).not.toHaveAttribute('aria-busy', 'true')
})
