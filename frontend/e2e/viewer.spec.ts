// Acceptance for feature 1.18, the document viewer, in the real app against the real API (simulated providers).
// 1. A citation opens the correct page with the quote highlighted on the synthetic set at least 95% of the time.
// 2. The viewer is not in the initial bundle.
// 3. Another user's document URL is refused.
// Plus every state of the viewer's data (loading, data, error with a working Retry), its toolbar, and axe
// on desktop and mobile in both themes. Synthetic data only.
import { AxeBuilder } from '@axe-core/playwright'
import { expect, test, type APIRequestContext, type Locator, type Page } from '@playwright/test'
import { longPolicyPdf, SYNTHETIC_QUESTIONS } from './longPolicyPdf'
import { policyPdf } from './policyPdf'
import { settled } from './settled'
import { uploadPolicy } from './upload'

const AXE_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']
const CSRF = { 'X-Requested-With': 'policylens' }
const VIEWER_CHUNK = /\/assets\/(DocumentViewer|pdf)[^/]*\.m?js/

type Listed = { items: { id: string; status: string }[] }
type Citation = { document_id: string; page: number; quote: string }

const normal = (text: string) => text.replace(/\s+/g, ' ').trim().toLowerCase()

async function axe(page: Page) {
  await settled(page)
  const { violations } = await new AxeBuilder({ page }).withTags(AXE_TAGS).analyze()
  expect(violations.map(({ id, nodes }) => `${id}: ${nodes.map(({ target }) => target.join(' ')).join(', ')}`)).toEqual([])
}

async function startSession(page: Page) {
  await page.goto('/home')
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
}

async function readyPolicy(request: APIRequestContext, seed: number): Promise<{ policyId: string; documentId: string }> {
  const done = await uploadPolicy(request, `synthetic-${seed}.pdf`, longPolicyPdf(seed))
  expect(done.status()).toBe(202)
  const { policy_id: policyId, document_id: documentId } = (await done.json()) as { policy_id: string; document_id: string }
  await expect
    .poll(async () => ((await (await request.get('/api/v1/policies')).json()) as Listed).items.find((item) => item.id === policyId)?.status, { timeout: 30_000 })
    .toBe('ready')
  return { policyId, documentId }
}

/** Asks through the API (the Ask screen is 1.17's), returning the conversation and every citation. */
async function askAll(request: APIRequestContext, policyId: string, questions: string[]): Promise<{ id: string; citations: Citation[] }> {
  const made = await request.post('/api/v1/conversations', { headers: CSRF, data: { policy_id: policyId } })
  const { id } = (await made.json()) as { id: string }
  const citations: Citation[] = []
  for (const question of questions) {
    // oxlint-disable-next-line no-await-in-loop -- questions of one conversation are asked in turn
    const sent = await request.post(`/api/v1/conversations/${id}/messages`, { headers: CSRF, data: { question } })
    expect(sent.status()).toBe(200)
    // oxlint-disable-next-line no-await-in-loop -- as above
    const body = await sent.text()
    const answer = body
      .split('\n\n')
      .filter((block) => block.includes('event: answer'))
      .map((block) => JSON.parse(block.split('\n').find((line) => line.startsWith('data:'))!.slice(5)) as { answer: { citations: Citation[] } })[0]
    citations.push(...(answer?.answer.citations ?? []))
  }
  return { id, citations }
}

function viewer(page: Page): Locator {
  return page.getByRole('dialog', { name: 'Document viewer' }).or(page.getByRole('complementary', { name: 'Document viewer' }))
}

async function closeViewer(page: Page) {
  await viewer(page).getByRole('button', { name: 'Close document' }).click()
  await expect(viewer(page)).toBeHidden()
}

/** Waits until the viewer's pages have stopped scrolling (a jump or a smooth scroll has finished). */
async function scrollSettled(page: Page) {
  await page.waitForFunction(() => {
    const box = document.querySelector('section[aria-label="Document pages"]')
    if (!box) return false
    const w = window as unknown as { lastTop?: number; still?: number }
    if (w.lastTop === box.scrollTop) w.still = (w.still ?? 0) + 1
    else w.still = 0
    w.lastTop = box.scrollTop
    return (w.still ?? 0) >= 5
  }, undefined, { polling: 100 })
}

/** The page the toolbar names, once scrolling has settled. */
async function pageLabel(page: Page): Promise<string | null> {
  await scrollSettled(page)
  return viewer(page).getByText(/^Page \d+ of \d+$/).textContent()
}

/** Whether the quote's first highlighted mark is inside the visible part of the pages. */
async function quoteOnScreen(page: Page): Promise<boolean> {
  return viewer(page)
    .locator('mark[data-citation-highlight]')
    .first()
    .evaluate((mark) => {
      const box = mark.closest('section')!.getBoundingClientRect()
      const rect = mark.getBoundingClientRect()
      return rect.top >= box.top - 1 && rect.bottom <= box.bottom + 1
    })
}

/** The highlighted text on screen, and the page it sits on. */
async function highlight(page: Page): Promise<{ page: number; text: string }> {
  const marks = viewer(page).locator('mark[data-citation-highlight]')
  await expect(marks.first()).toBeVisible({ timeout: 15_000 })
  const first = marks.first()
  const onPage = Number(await first.evaluate((mark) => mark.closest('[data-page-number]')?.getAttribute('data-page-number')))
  const text = (await marks.allTextContents()).join(' ')
  return { page: onPage, text }
}

test.describe('citations open in the viewer', () => {
  test('a citation opens its page with the quote highlighted, in both themes, and the toolbar works', async ({ page }) => {
    await startSession(page)
    const { policyId } = await readyPolicy(page.request, 3)
    const { id, citations } = await askAll(page.request, policyId, ['Is cosmetic treatment covered?', 'Is maternity covered?'])
    expect(citations.length).toBeGreaterThanOrEqual(2)
    await page.goto(`/ask/${id}`)
    const cards = page.getByRole('button', { name: /^Open citation/ })
    await expect(cards).toHaveCount(citations.length)

    await cards.first().click()
    const panel = viewer(page)
    await expect(panel).toBeVisible()
    const [first, second] = citations as [Citation, Citation]
    const shown = await highlight(page)
    expect(shown.page).toBe(first.page)
    expect(normal(first.quote)).toContain(normal(shown.text))
    expect(normal(shown.text).length).toBeGreaterThan(normal(first.quote).length * 0.8)
    await expect(panel.getByText(new RegExp(`^Page ${first.page} of \\d+$`))).toBeVisible()
    await axe(page)

    // Next and previous citation move between the answer's citations.
    await panel.getByRole('button', { name: 'Next citation' }).click()
    await expect.poll(async () => (await highlight(page)).page).toBe(second.page)
    expect(normal(second.quote)).toContain(normal((await highlight(page)).text))
    await panel.getByRole('button', { name: 'Previous citation' }).click()
    await expect.poll(async () => (await highlight(page)).page).toBe(first.page)

    // Zoom changes the page size; search finds text in the document.
    const pageBox = panel.locator(`[data-page-number="${first.page}"]`)
    const before = (await pageBox.boundingBox())?.width ?? 0
    await scrollSettled(page)
    await expect.poll(() => quoteOnScreen(page)).toBe(true)
    await panel.getByRole('button', { name: 'Zoom in' }).click()
    await expect.poll(async () => (await pageBox.boundingBox())?.width ?? 0).toBeGreaterThan(before)
    // Zooming keeps the place (evaluation 2): the quote stays on screen and the label on its page.
    await expect.poll(() => quoteOnScreen(page)).toBe(true)
    expect(await pageLabel(page)).toBe(`Page ${first.page} of ${await panel.getByText(/^Page \d+ of \d+$/).textContent().then((t) => t?.split(' of ')[1])}`)
    await panel.getByRole('button', { name: 'Zoom out' }).click()
    await expect.poll(async () => Math.round((await pageBox.boundingBox())?.width ?? 0)).toBe(Math.round(before))

    await panel.getByRole('searchbox', { name: 'Search in document' }).fill('ambulance')
    await panel.getByRole('searchbox', { name: 'Search in document' }).press('Enter')
    await expect(panel.locator('mark[data-search-highlight]').first()).toBeVisible()
    await expect(panel.getByText(/^\d+ of \d+ matches$/)).toBeVisible()

    // Open the original: a fresh signed link to the stored PDF, in a new tab.
    // Headless Chromium downloads a PDF rather than showing it, so wait for the new tab's request.
    const popup = page.waitForEvent('popup')
    const fetched = page.context().waitForEvent('request', (req) => /\/_sim\/storage\/documents\//.test(req.url()))
    await panel.getByRole('button', { name: 'Open original' }).click()
    const tab = await popup
    await fetched
    await tab.close()

    // Escape closes the viewer and gives focus back to the citation.
    await page.keyboard.press('Escape')
    await expect(panel).toBeHidden()
    await expect(cards.first()).toBeFocused()

    await page.emulateMedia({ colorScheme: 'dark' })
    await page.evaluate(() => document.documentElement.setAttribute('data-theme', 'dark'))
    await cards.nth(1).click()
    await expect.poll(async () => (await highlight(page)).page).toBe(second.page)
    await axe(page)
    await closeViewer(page)
  })

  test('the synthetic set: at least 95% of citations open on the right page with the quote highlighted', async ({ browser }, info) => {
    test.skip(info.project.name === 'mobile', 'measured once, on desktop; the mobile sheet uses the same viewer')
    test.setTimeout(300_000)
    let opened = 0
    let right = 0
    const misses: string[] = []
    const labels: string[] = []
    for (const seed of [3, 11]) {
      // A session per policy: one session may ask 60 questions an hour.
      // oxlint-disable-next-line no-await-in-loop -- one policy at a time keeps the run predictable
      const context = await browser.newContext({ viewport: { width: 1280, height: 800 } })
      try {
        // oxlint-disable-next-line no-await-in-loop -- as above
        const page = await context.newPage()
        // oxlint-disable-next-line no-await-in-loop -- as above
        await startSession(page)
        // oxlint-disable-next-line no-await-in-loop -- as above
        const { policyId } = await readyPolicy(page.request, seed)
        // oxlint-disable-next-line no-await-in-loop -- as above
        const { id, citations } = await askAll(page.request, policyId, SYNTHETIC_QUESTIONS)
        // oxlint-disable-next-line no-await-in-loop -- as above
        await page.goto(`/ask/${id}`)
        const cards = page.getByRole('button', { name: /^Open citation/ })
        // oxlint-disable-next-line no-await-in-loop -- as above
        await expect(cards).toHaveCount(citations.length)
        for (const [index, citation] of citations.entries()) {
          opened += 1
          // oxlint-disable-next-line no-await-in-loop -- each citation is opened and checked in turn
          await cards.nth(index).click()
          // oxlint-disable-next-line no-await-in-loop -- as above
          const shown = await highlight(page).catch(() => ({ page: 0, text: '' }))
          const quote = normal(citation.quote)
          const text = normal(shown.text)
          // oxlint-disable-next-line no-await-in-loop -- as above
          const onScreen = shown.page > 0 && (await scrollSettled(page).then(() => quoteOnScreen(page)))
          if (onScreen && shown.page === citation.page && text.length > 0 && quote.includes(text) && text.length >= quote.length * 0.8) right += 1
          else misses.push(`${citation.page} → ${shown.page}: ${quote.slice(0, 50)}`)
          // The toolbar names the page on screen (evaluation 1 found it one page behind).
          // oxlint-disable-next-line no-await-in-loop -- as above
          const label = await expect
            .poll(() => pageLabel(page), { timeout: 10_000 })
            .toMatch(new RegExp(`^Page ${citation.page} of `))
            .then(() => null, () => `${citation.page}: wrong label`)
          if (label) labels.push(label)
          // oxlint-disable-next-line no-await-in-loop -- as above
          await closeViewer(page)
        }
      } finally {
        // oxlint-disable-next-line no-await-in-loop -- as above
        await context.close()
      }
    }
    expect(opened).toBeGreaterThanOrEqual(40)
    expect(right / opened, misses.join('\n')).toBeGreaterThanOrEqual(0.95)
    expect(labels).toEqual([])
  })
})

test('the viewer is not in the initial bundle: it loads only when a citation is opened', async ({ page }) => {
  const scripts: string[] = []
  page.on('request', (req) => {
    if (req.resourceType() === 'script' || VIEWER_CHUNK.test(req.url())) scripts.push(req.url())
  })
  await startSession(page)
  const { policyId } = await readyPolicy(page.request, 3)
  const { id } = await askAll(page.request, policyId, ['Is cosmetic treatment covered?'])
  await page.goto(`/ask/${id}`)
  const card = page.getByRole('button', { name: /^Open citation/ }).first()
  await expect(card).toBeVisible()
  expect(scripts.filter((url) => VIEWER_CHUNK.test(url))).toEqual([])

  const chunk = page.waitForRequest((req) => VIEWER_CHUNK.test(req.url()))
  await card.click()
  await chunk
  await highlight(page)
})

test("another user's document URL is refused", async ({ page, browser }) => {
  await startSession(page)
  const { policyId, documentId } = await readyPolicy(page.request, 3)
  const mine = await page.request.get(`/api/v1/documents/${documentId}/file`)
  expect(mine.status()).toBe(200)

  const other = await browser.newContext()
  try {
    const theirs = await other.newPage()
    await startSession(theirs)
    const refused = await theirs.request.get(`/api/v1/documents/${documentId}/file`)
    expect(refused.status()).toBe(404)
    // The conversation that cites it is not theirs either.
    const { id } = await askAll(page.request, policyId, ['Is cosmetic treatment covered?'])
    await theirs.goto(`/ask/${id}`)
    await expect(theirs.getByRole('button', { name: /^Open citation/ })).toHaveCount(0)
  } finally {
    await other.close()
  }
})

test('the viewer shows loading, then an error with a Retry that works', async ({ page }) => {
  await startSession(page)
  const { policyId } = await readyPolicy(page.request, 3)
  const { id } = await askAll(page.request, policyId, ['Is cosmetic treatment covered?'])

  let failing = true
  const gate: { open?: () => void } = {}
  const held = new Promise<void>((resolve) => {
    gate.open = resolve
  })
  await page.route('**/api/v1/documents/*/file', async (route) => {
    await held
    if (failing) await route.fulfill({ status: 500, json: { error: { code: 'internal', message: 'Something went wrong.' } } })
    else await route.continue()
  })
  await page.goto(`/ask/${id}`)
  await page.getByRole('button', { name: /^Open citation/ }).first().click()
  const panel = viewer(page)
  await expect(panel.getByRole('status', { name: 'Loading document' })).toBeVisible()
  await axe(page)
  gate.open?.()

  await expect(panel.getByRole('alert')).toContainText(/couldn.t open this document/i, { timeout: 20_000 })
  await axe(page)
  failing = false
  const retried = page.waitForResponse((res) => res.url().includes('/file') && res.status() === 200)
  await panel.getByRole('button', { name: 'Retry' }).click()
  await retried
  await highlight(page)
})

test('from 1440 px the viewer docks beside the conversation, and Escape closes it', async ({ page }, info) => {
  test.skip(info.project.name === 'mobile', 'the docked layout needs a 1440 px wide screen')
  await page.setViewportSize({ width: 1440, height: 900 })
  await startSession(page)
  const { policyId } = await readyPolicy(page.request, 3)
  const { id, citations } = await askAll(page.request, policyId, ['Is maternity covered?'])
  await page.goto(`/ask/${id}`)
  const card = page.getByRole('button', { name: /^Open citation/ }).first()
  await card.click()
  const docked = page.getByRole('complementary', { name: 'Document viewer' })
  await expect(docked.locator('mark[data-citation-highlight]').first()).toBeVisible()
  expect((await highlight(page)).page).toBe(citations[0]?.page)
  // Docked, not a dialog: the conversation stays usable beside it.
  await expect(page.getByRole('dialog', { name: 'Document viewer' })).toHaveCount(0)
  await expect(page.getByLabel('Your question')).toBeEditable()
  await axe(page)
  await page.keyboard.press('Escape')
  await expect(docked.getByText('Choose a citation in the answer')).toBeVisible()
  await expect(card).toBeFocused()
})

test("a key number's Source opens the viewer at its clause", async ({ page }) => {
  await startSession(page)
  const done = await uploadPolicy(page.request, 'arogya-shield.pdf', policyPdf())
  const { policy_id: id } = (await done.json()) as { policy_id: string }
  await expect
    .poll(async () => ((await (await page.request.get('/api/v1/policies')).json()) as Listed).items.find((item) => item.id === id)?.status, { timeout: 30_000 })
    .toBe('ready')
  await page.goto(`/policies/${id}`)
  const source = page.getByRole('button', { name: 'Source for Sum insured' }).first()
  await source.click()
  await page.getByRole('button', { name: 'Open in document' }).click()
  const shown = await highlight(page)
  expect(shown.page).toBe(1)
  expect(normal(shown.text)).toContain('5,00,000')
  await closeViewer(page)
  await expect(source).toBeFocused()
})

test('on a phone the viewer is a bottom sheet that opens at half height and expands', async ({ page }, info) => {
  test.skip(info.project.name !== 'mobile', 'the bottom sheet is the phone layout')
  await startSession(page)
  const { policyId } = await readyPolicy(page.request, 3)
  const { id } = await askAll(page.request, policyId, ['Is maternity covered?'])
  await page.goto(`/ask/${id}`)
  await page.getByRole('button', { name: /^Open citation/ }).first().click()
  const sheet = viewer(page)
  await highlight(page)
  const height = page.viewportSize()?.height ?? 0
  await expect.poll(async () => Math.round(((await sheet.boundingBox())?.height ?? 0) / height * 100)).toBe(50)
  await sheet.getByRole('button', { name: 'Expand document' }).click()
  await expect.poll(async () => Math.round(((await sheet.boundingBox())?.height ?? 0) / height * 100)).toBe(95)
  await sheet.getByRole('button', { name: 'Shrink document' }).click()
  await expect.poll(async () => Math.round(((await sheet.boundingBox())?.height ?? 0) / height * 100)).toBe(50)
  await axe(page)
})

test('the first citation opened right after the conversation loads lands on its page, every time', async ({ page }, info) => {
  // Evaluation 1: a jump made before the pages had their real size left the viewer on page 1, unhighlighted.
  test.setTimeout(180_000)
  test.skip(info.project.name === 'mobile', 'desktop; the race does not depend on the layout')
  // A slower device, like the mid-range phone the budgets are set for.
  const cdp = await page.context().newCDPSession(page)
  await cdp.send('Emulation.setCPUThrottlingRate', { rate: 4 })
  await startSession(page)
  const { policyId } = await readyPolicy(page.request, 11)
  const { id, citations } = await askAll(page.request, policyId, ['Is maternity covered?', 'Is dental care covered?', 'How do I make a cashless claim?', 'Is renewal covered?'])
  expect(citations.length).toBeGreaterThanOrEqual(4)
  for (const [index, citation] of [...citations.entries(), ...citations.entries(), ...citations.entries()]) {
    // oxlint-disable-next-line no-await-in-loop -- a fresh load before each open
    await page.goto(`/ask/${id}`)
    // oxlint-disable-next-line no-await-in-loop -- as above
    await page.getByRole('button', { name: /^Open citation/ }).nth(index).click()
    // oxlint-disable-next-line no-await-in-loop -- as above
    const shown = await highlight(page)
    expect(shown.page).toBe(citation.page)
    // oxlint-disable-next-line no-await-in-loop -- as above
    // oxlint-disable-next-line no-await-in-loop -- as above
    await expect.poll(() => pageLabel(page), { timeout: 15_000 }).toMatch(new RegExp(`^Page ${citation.page} of \\d+$`))
  }
})

test("if the viewer's code can't be fetched, the viewer says so and the app stays usable", async ({ page }) => {
  await startSession(page)
  const { policyId } = await readyPolicy(page.request, 3)
  const { id } = await askAll(page.request, policyId, ['Is maternity covered?'])
  await page.route(/\/assets\/DocumentViewer[^/]*\.js$/, (route) => route.fulfill({ status: 404, body: 'gone' }))
  await page.goto(`/ask/${id}`)
  await page.getByRole('button', { name: /^Open citation/ }).first().click()
  await expect(viewer(page).getByRole('alert')).toContainText("couldn't load the document viewer")
  await expect(viewer(page).getByRole('button', { name: 'Retry' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByLabel('Your question')).toBeVisible()
})
