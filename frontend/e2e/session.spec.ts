// Acceptance tests for feature 1.0: anonymous sessions, against the real API (see playwright.config.ts).
// 1. Opening the app with no cookie creates a session and the app works without any sign-in screen.
// 3. The token never appears in URLs or client storage.
// 4. "Delete my data" removes everything for the session immediately.
// 6. The UI says plainly: no account needed, files are deleted after 7 days, data is private to this browser.
import { AxeBuilder } from '@axe-core/playwright'
import { expect, test, type BrowserContext, type Page } from '@playwright/test'
import { syntheticPdf } from './pdf'

const CSRF = { 'X-Requested-With': 'policylens' }
const AXE_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']
const SIGN_IN = /sign in|sign up|log in|create (an |your )?account/i
const ACCOUNT_PAGES = ['/login', '/signup', '/forgot-password', '/reset-password', '/verify-email', '/onboarding']

function mainHeading(page: Page) {
  return page.getByRole('main').getByRole('heading', { level: 1 })
}

async function sessionToken(context: BrowserContext): Promise<string> {
  await expect
    .poll(async () => (await context.cookies()).find(({ name }) => name === 'pl_session')?.value ?? '')
    .not.toBe('')
  const cookie = (await context.cookies()).find(({ name }) => name === 'pl_session')
  return cookie?.value ?? ''
}

async function expectNotice(page: Page) {
  const notice = page.getByRole('region', { name: 'Your privacy' })
  await expect(notice).toContainText('No account needed')
  await expect(notice).toContainText(/files are deleted after 7 days/i)
  await expect(notice).toContainText(/private to this browser/i)
}

test('a first visit with no cookies starts a session and opens the app with no sign-in screen', async ({ page, context }) => {
  expect(await context.cookies()).toEqual([])
  await page.goto('/')
  await expect(page).toHaveURL(/\/home$/)
  await expect(mainHeading(page)).toHaveText('Home')
  const token = await sessionToken(context)
  const cookie = (await context.cookies()).find(({ name }) => name === 'pl_session')
  expect(cookie).toMatchObject({ httpOnly: true, secure: true, sameSite: 'Lax', path: '/api' })
  expect(token.length).toBeGreaterThanOrEqual(43)

  await expect(page.getByRole('link', { name: SIGN_IN })).toHaveCount(0)
  await expect(page.getByRole('button', { name: SIGN_IN })).toHaveCount(0)
  await expect(page.locator('input[type="password"]')).toHaveCount(0)

  // The app works: asking goes through with nothing but the session.
  const asked = await page.request.post('/api/v1/query', {
    headers: CSRF,
    data: { question: 'Is cataract surgery covered?', top_k: 3 },
  })
  expect(asked.status()).toBe(202)
})

for (const path of ACCOUNT_PAGES) {
  test(`${path} is not part of the MVP and leads to Home`, async ({ page }) => {
    await page.goto(path)
    await expect(page).toHaveURL(/\/home$/)
    await expect(mainHeading(page)).toHaveText('Home')
    await expect(page.getByRole('link', { name: SIGN_IN })).toHaveCount(0)
  })
}

test('the token never reaches page script, storage or a URL', async ({ page, context }) => {
  const urls: string[] = []
  page.on('request', (request) => urls.push(request.url()))
  await page.goto('/home')
  const token = await sessionToken(context)
  await page.goto('/privacy')
  await expect(mainHeading(page)).toHaveText('Privacy center')
  const exposed = await page.evaluate(() => ({
    cookie: document.cookie,
    local: JSON.stringify({ ...window.localStorage }),
    session: JSON.stringify({ ...window.sessionStorage }),
    url: window.location.href,
  }))
  expect(exposed.cookie).not.toContain('pl_session')
  for (const value of Object.values(exposed)) expect(value).not.toContain(token)
  for (const url of urls) expect(url).not.toContain(token)
})

test('Home, Privacy and Settings say plainly how the data is kept', async ({ page }) => {
  await page.goto('/home')
  await expectNotice(page)
  const home = await new AxeBuilder({ page }).withTags(AXE_TAGS).analyze()
  expect(home.violations).toEqual([])
  await page.goto('/privacy')
  await expectNotice(page)
  await page.goto('/settings')
  await expectNotice(page)
})

test('Delete my data removes everything and starts a fresh session', async ({ page, context, request }) => {
  await page.goto('/privacy')
  await expect(mainHeading(page)).toHaveText('Privacy center')
  const before = await sessionToken(context)
  const uploaded = await page.request.post('/api/v1/upload', {
    headers: CSRF,
    multipart: { file: { name: 'policy.pdf', mimeType: 'application/pdf', buffer: syntheticPdf('Room rent is capped at 1 percent.') } },
  })
  expect(uploaded.status()).toBe(202)

  await page.getByRole('button', { name: 'Delete my data' }).click()
  const dialog = page.getByRole('dialog', { name: /delete/i })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeFocused()
  const withDialog = await new AxeBuilder({ page }).withTags(AXE_TAGS).analyze()
  expect(withDialog.violations).toEqual([])
  await dialog.getByRole('button', { name: 'Delete everything' }).click()

  await expect(page.getByRole('status').filter({ hasText: 'Your data was deleted.' })).toBeVisible()
  await expect(dialog).toBeHidden()
  await expect.poll(async () => sessionToken(context)).not.toBe(before)
  const fresh = await page.request.get('/api/v1/session')
  expect(fresh.status()).toBe(200)
  expect((await fresh.json()).policy_count).toBe(0)
  // The old token no longer opens anything.
  const old = await request.get('/api/v1/session', { headers: { Cookie: `pl_session=${before}` } })
  expect(old.status()).toBe(401)
})

test("a second browser can't see the first one's data", async ({ page, context, browser }) => {
  await page.goto('/home')
  await sessionToken(context)
  const uploaded = await page.request.post('/api/v1/upload', {
    headers: CSRF,
    multipart: {
      file: { name: 'policy.pdf', mimeType: 'application/pdf', buffer: syntheticPdf('Cataract surgery is covered up to 40000 rupees.') },
    },
  })
  expect(uploaded.status()).toBe(202)
  const { event_id: eventId } = (await uploaded.json()) as { event_id: string }
  expect((await page.request.get(`/api/v1/runs/${eventId}`)).status()).toBe(200)

  const { baseURL } = test.info().project.use
  const other = await browser.newContext({ baseURL })
  try {
    const otherPage = await other.newPage()
    await otherPage.goto('/home')
    await sessionToken(other)
    expect((await otherPage.request.get(`/api/v1/runs/${eventId}`)).status()).toBe(404)
    const info = await otherPage.request.get('/api/v1/session')
    expect((await info.json()).policy_count).toBe(0)
    const asked = await otherPage.request.post('/api/v1/query', {
      headers: CSRF,
      data: { question: 'Is cataract surgery covered?', top_k: 5 },
    })
    expect(asked.status()).toBe(202)
    const { event_id: theirs } = (await asked.json()) as { event_id: string }
    const run = await otherPage.request.get(`/api/v1/runs/${theirs}`)
    expect((await run.json()).output).toMatchObject({ num_contexts: 0, sources: [] })
  } finally {
    await other.close()
  }
})
