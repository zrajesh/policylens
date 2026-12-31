// Acceptance for feature 1.17, the Ask screen, in the real app against the real API (simulated providers).
// 1. Streaming, error mid-stream with retry, and empty conversation states render as designed.
// 2. Follow-up chips send the question.
// 3. Verdicts use colour plus text and icon, never colour alone.
// Desktop and mobile projects, with axe on every state. Synthetic data only.
import { AxeBuilder } from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'
import { policyPdf } from './policyPdf'
import { settled } from './settled'
import { uploadPolicy } from './upload'

const AXE_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']
const VERDICT_LABELS = /^(Covered|Partially covered|Not covered|Unclear: check with insurer)$/

type Listed = { items: { id: string; status: string }[] }

async function axe(page: Page) {
  await settled(page)
  const { violations } = await new AxeBuilder({ page }).withTags(AXE_TAGS).analyze()
  expect(violations.map(({ id, nodes }) => `${id}: ${nodes.map(({ target }) => target.join(' ')).join(', ')}`)).toEqual([])
}

async function openHome(page: Page) {
  await page.goto('/home')
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
}

async function readyPolicy(page: Page): Promise<string> {
  const done = await uploadPolicy(page.request, 'arogya-shield.pdf', policyPdf())
  expect(done.status()).toBe(202)
  const { policy_id: id } = (await done.json()) as { policy_id: string }
  await expect
    .poll(async () => ((await (await page.request.get('/api/v1/policies')).json()) as Listed).items.find((item) => item.id === id)?.status, { timeout: 30_000 })
    .toBe('ready')
  return id
}

async function ask(page: Page, question: string) {
  const box = page.getByLabel('Your question')
  await box.fill(question)
  const sent = page.waitForResponse((res) => /\/api\/v1\/conversations\/[^/]+\/messages$/.test(res.url()) && res.request().method() === 'POST')
  await box.press('Enter')
  return sent
}

test('a new conversation shows the empty state, and an answer streams in with a verdict, citations and follow-ups', async ({ page }) => {
  await openHome(page)
  const id = await readyPolicy(page)
  await page.goto(`/ask?policy=${id}`)
  await expect(page.getByRole('heading', { name: 'Ask anything about your policy' })).toBeVisible()
  await expect(page.getByRole('group', { name: 'Suggested questions' })).toBeVisible()
  await axe(page)

  await ask(page, 'Is cosmetic treatment covered?')
  const answer = page.getByRole('article', { name: 'Answer' })
  await expect(answer.locator('[data-verdict]')).toHaveText('Not covered')
  await expect(answer.locator('[data-verdict] svg')).toHaveCount(1)
  const citations = answer.getByRole('list', { name: 'Citations' })
  await expect(citations).toContainText('arogya-shield.pdf')
  await expect(citations).toContainText('Cosmetic treatment')
  await expect(citations).toContainText('Exclusions')
  await expect(page).toHaveURL(/\/ask\/[0-9a-f-]{36}$/)
  // The first answer is announced, and still is once the conversation is at its own address.
  await expect(page.getByTestId('answer-announcer')).toHaveText(/^Not covered\. /)
  await expect(page.getByRole('note', { name: 'Disclaimer' })).toBeInViewport()
  await axe(page)

  // A follow-up chip asks its question in the same conversation.
  const chips = answer.getByRole('group', { name: 'Follow-up questions' })
  const chip = chips.getByRole('button').first()
  const text = (await chip.textContent()) ?? ''
  const sent = page.waitForRequest((req) => req.url().endsWith('/messages') && req.method() === 'POST')
  await chip.click()
  expect(((await sent).postDataJSON() as { question: string }).question).toBe(text)
  await expect(page.getByRole('article', { name: 'Answer' })).toHaveCount(2)
  await expect(page.getByRole('article', { name: 'Answer' }).nth(1).locator('[data-verdict]')).toHaveText(VERDICT_LABELS)

  // The conversation reloads from its address with the same verdicts.
  await page.reload()
  await expect(page.getByRole('article', { name: 'Answer' })).toHaveCount(2)
  await expect(page.getByRole('article', { name: 'Answer' }).first().locator('[data-verdict]')).toHaveText('Not covered')
})

test('a connection lost mid-answer keeps the partial answer, and Retry asks again', async ({ page }) => {
  await openHome(page)
  const id = await readyPolicy(page)
  let broken = true
  await page.route('**/api/v1/conversations/*/messages', async (route) => {
    if (route.request().method() !== 'POST' || !broken) return route.fallback()
    broken = false
    // The first words arrive, then the stream ends with no answer.
    return route.fulfill({
      status: 200,
      headers: { 'Content-Type': 'text/event-stream' },
      body: 'event: status\ndata: {"stage":"searching","sections":[]}\n\nevent: token\ndata: {"text":"Your policy\'s Exclusions "}\n\n',
    })
  })
  await page.goto(`/ask?policy=${id}`)
  await ask(page, 'Is cosmetic treatment covered?')
  const transcript = page.getByRole('log', { name: 'Conversation' })
  await expect(transcript.getByText('Connection lost.')).toBeVisible()
  await expect(transcript).toContainText("Your policy's Exclusions")
  await axe(page)

  await transcript.getByRole('button', { name: 'Retry' }).click()
  await expect(page.getByRole('article', { name: 'Answer' }).locator('[data-verdict]')).toHaveText('Not covered')
  await expect(transcript.getByText('Connection lost.')).toHaveCount(0)
})

test('an emergency pins the 112 banner and hides the rest until dismissed', async ({ page }) => {
  await openHome(page)
  await page.goto('/ask')
  await ask(page, 'My father collapsed and is not breathing')
  const banner = page.getByRole('alert')
  await expect(banner).toContainText('If this is an emergency, call 112 now.')
  await expect(page.getByRole('log', { name: 'Conversation' })).toHaveCount(0)
  await axe(page)
  await banner.getByRole('button', { name: 'Dismiss' }).click()
  await expect(page.getByRole('log', { name: 'Conversation' })).toBeVisible()
})

test('a question with health-risk wording gets the 112 and helpline banner beside its answer, not over it', async ({ page }) => {
  await openHome(page)
  const id = await readyPolicy(page)
  await page.goto(`/ask?policy=${id}`)
  await ask(page, 'Is treatment for depression covered?')
  const answer = page.getByRole('article', { name: 'Answer' })
  const help = answer.getByRole('note', { name: 'Get help now' })
  await expect(help.getByRole('link', { name: 'Call 112' })).toHaveAttribute('href', 'tel:112')
  await expect(help.getByRole('link', { name: 'Call Tele-MANAS 14416' })).toHaveAttribute('href', 'tel:14416')
  await axe(page)
  await ask(page, 'What is my sum insured?')
  await expect(page.getByRole('article', { name: 'Answer' })).toHaveCount(2)
  await expect(page.getByRole('article', { name: 'Answer' }).nth(1).getByRole('note', { name: 'Get help now' })).toHaveCount(0)
})

test('the help banner shows before the answer and stays when the answer fails', async ({ page }) => {
  await openHome(page)
  const id = await readyPolicy(page)
  let broken = true
  await page.route('**/api/v1/conversations/*/messages', async (route) => {
    if (route.request().method() !== 'POST' || !broken) return route.fallback()
    broken = false
    // Help first, then the answer fails (the provider is down or out of quota).
    return route.fulfill({
      status: 200,
      headers: { 'Content-Type': 'text/event-stream' },
      body:
        'event: status\ndata: {"stage":"checking","sections":[]}\n\nevent: help\ndata: {}\n\n' +
        'event: error\ndata: {"code":"upstream_unavailable","message":"We couldn\'t finish this answer.","alert":true}\n\n',
    })
  })
  await page.goto(`/ask?policy=${id}`)
  await ask(page, 'my brother took way too many of his sleeping pills, is it covered')
  const transcript = page.getByRole('log', { name: 'Conversation' })
  await expect(transcript.getByText("We couldn't finish this answer.")).toBeVisible()
  const help = transcript.getByRole('note', { name: 'Get help now' })
  await expect(help.getByRole('link', { name: 'Call 112' })).toHaveAttribute('href', 'tel:112')
  await axe(page)

  await transcript.getByRole('button', { name: 'Retry' }).click()
  await expect(page.getByRole('article', { name: 'Answer' }).getByRole('note', { name: 'Get help now' })).toBeVisible()
  await expect(transcript.getByRole('note', { name: 'Get help now' })).toHaveCount(1)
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
