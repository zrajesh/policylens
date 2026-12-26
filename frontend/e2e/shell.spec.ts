// Acceptance tests for feature 0.5: app shell and navigation (docs/UI_DESIGN.md section 4).
import { AxeBuilder } from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'

// Every route in the information architecture (section 4.3) and the main heading it shows.
const ROUTES: ReadonlyArray<readonly [path: string, heading: string]> = [
  ['/', 'Understand your health policy'],
  ['/login', 'Sign in'],
  ['/signup', 'Create your account'],
  ['/forgot-password', 'Reset your password'],
  ['/reset-password', 'Set a new password'],
  ['/verify-email', 'Verify your email'],
  ['/onboarding', 'Welcome to PolicyLens'],
  ['/home', 'Home'],
  ['/policies', 'Your policies'],
  ['/policies/sample-policy', 'Policy details'],
  ['/ask', 'Ask about your policy'],
  ['/ask/sample-conversation', 'Conversation'],
  ['/tools/claim', 'Claim readiness check'],
  ['/tools/bill', 'Bill check'],
  ['/tools/compare', 'Compare policies'],
  ['/privacy', 'Privacy center'],
  ['/settings', 'Settings'],
  ['/admin', 'Ops console'],
  ['/admin/reviews', 'Ops console'],
]

// Destinations of the desktop sidebar, in order (section 4.2).
const SIDEBAR: ReadonlyArray<readonly [name: string, path: string, heading: string]> = [
  ['Home', '/home', 'Home'],
  ['Ask', '/ask', 'Ask about your policy'],
  ['Policies', '/policies', 'Your policies'],
  ['Claim readiness', '/tools/claim', 'Claim readiness check'],
  ['Bill check', '/tools/bill', 'Bill check'],
  ['Compare policies', '/tools/compare', 'Compare policies'],
  ['Privacy', '/privacy', 'Privacy center'],
]

const TABS = ['Home', 'Ask', 'Policies', 'Tools', 'Me'] as const

function mainHeading(page: Page) {
  return page.getByRole('main').getByRole('heading', { level: 1 })
}

// Each press depends on where the previous one left focus, so the awaits are sequential.
async function tabUntilFocused(page: Page, name: string, maxPresses = 40) {
  /* oxlint-disable no-await-in-loop */
  for (let i = 0; i < maxPresses; i += 1) {
    await page.keyboard.press('Tab')
    const focused = await page.evaluate(() => {
      const el = document.activeElement
      return el ? (el.getAttribute('aria-label') ?? el.textContent ?? '').trim() : ''
    })
    if (focused === name) return
  }
  /* oxlint-enable no-await-in-loop */
  throw new Error(`Could not reach "${name}" with Tab`)
}

test.describe('routes', () => {
  for (const [path, heading] of ROUTES) {
    test(`${path} shows "${heading}"`, async ({ page }) => {
      await page.goto(path)
      await expect(mainHeading(page)).toHaveText(heading)
      await expect(page).toHaveTitle(`${heading} · PolicyLens`)
    })
  }

  test('an unknown address shows a not-found page with a way home', async ({ page }) => {
    await page.goto('/no-such-page')
    await expect(mainHeading(page)).toHaveText('Page not found')
    await page.getByRole('link', { name: 'Go to Home' }).click()
    await expect(page).toHaveURL(/\/home$/)
  })
})

test.describe('keyboard navigation (desktop)', () => {
  test.skip(({ isMobile }) => isMobile, 'sidebar navigation is the desktop layout')

  for (const [name, path, heading] of SIDEBAR) {
    test(`sidebar "${name}" is reachable with Tab and Enter, and focus moves to its heading`, async ({ page }) => {
      await page.setViewportSize({ width: 1280, height: 800 })
      await page.goto('/settings')
      await expect(mainHeading(page)).toHaveText('Settings')
      await tabUntilFocused(page, name)
      await page.keyboard.press('Enter')
      await expect(page).toHaveURL(new RegExp(`${path}$`))
      await expect(mainHeading(page)).toHaveText(heading)
      await expect(mainHeading(page)).toBeFocused()
    })
  }

  test('the user menu opens by keyboard and leads to Settings', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto('/home')
    await page.getByRole('button', { name: 'Account' }).focus()
    await page.keyboard.press('Enter')
    await expect(page.getByRole('button', { name: 'Account' })).toHaveAttribute('aria-expanded', 'true')
    await page.keyboard.press('Tab')
    await expect(page.getByRole('link', { name: 'Settings' })).toBeFocused()
    await page.keyboard.press('Enter')
    await expect(mainHeading(page)).toHaveText('Settings')
    await expect(mainHeading(page)).toBeFocused()
  })

  test('the command palette opens with Ctrl K, filters, and runs a command with Enter', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto('/home')
    await expect(mainHeading(page)).toBeVisible()
    await page.keyboard.press('Control+k')
    const palette = page.getByRole('dialog', { name: 'Command palette' })
    await expect(palette).toBeVisible()
    await expect(palette.getByRole('combobox')).toBeFocused()
    await page.keyboard.type('compare')
    await expect(palette.getByRole('option')).toHaveCount(1)
    await page.keyboard.press('Enter')
    await expect(palette).toBeHidden()
    await expect(page).toHaveURL(/\/tools\/compare$/)
    await expect(mainHeading(page)).toBeFocused()
  })

  test('Escape closes the command palette and returns focus to where it was', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto('/home')
    const search = page.getByRole('button', { name: /Search/ })
    await search.focus()
    await page.keyboard.press('Enter')
    await expect(page.getByRole('dialog', { name: 'Command palette' })).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(page.getByRole('dialog', { name: 'Command palette' })).toBeHidden()
    await expect(search).toBeFocused()
  })

  test('a palette command for the page already open returns focus to where it was', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto('/home')
    const search = page.getByRole('button', { name: /Search/ })
    await search.focus()
    await page.keyboard.press('Enter')
    const palette = page.getByRole('dialog', { name: 'Command palette' })
    await expect(palette).toBeVisible()
    await page.keyboard.type('home')
    await page.keyboard.press('Enter')
    await expect(palette).toBeHidden()
    await expect(search).toBeFocused()
  })

  test('links from the public pages lead into the auth routes by keyboard', async ({ page }) => {
    await page.goto('/')
    await page.getByRole('link', { name: 'Sign in' }).first().focus()
    await page.keyboard.press('Enter')
    await expect(mainHeading(page)).toHaveText('Sign in')
    await expect(mainHeading(page)).toBeFocused()
    await page.getByRole('link', { name: 'Forgot password?' }).focus()
    await page.keyboard.press('Enter')
    await expect(mainHeading(page)).toHaveText('Reset your password')
    await expect(mainHeading(page)).toBeFocused()
  })

  test('the first page load does not move focus away from the skip link', async ({ page }) => {
    await page.goto('/home')
    await expect(mainHeading(page)).toBeVisible()
    await page.keyboard.press('Tab')
    await expect(page.getByRole('link', { name: 'Skip to content' })).toBeFocused()
  })
})

test.describe('layout at each breakpoint (section 4.1)', () => {
  test.skip(({ isMobile }) => isMobile, 'breakpoints are set explicitly on the desktop project')

  test('sm (< 640 px): single column with the bottom tab bar and no sidebar', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/home')
    const tabs = page.getByRole('navigation', { name: 'Tabs' })
    await expect(tabs).toBeVisible()
    await expect(tabs.getByRole('link')).toHaveText([...TABS])
    await expect(page.getByRole('navigation', { name: 'Main' })).toBeHidden()
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
    expect(overflow).toBeLessThanOrEqual(0)
  })

  test('md (640–1023 px): a 64 px side rail that can be expanded', async ({ page }) => {
    await page.setViewportSize({ width: 800, height: 900 })
    await page.goto('/home')
    await expect(page.getByRole('navigation', { name: 'Tabs' })).toBeHidden()
    const sidebar = page.getByRole('complementary', { name: 'Sidebar' })
    await expect(sidebar).toBeVisible()
    expect((await sidebar.boundingBox())?.width).toBe(64)
    const toggle = page.getByRole('button', { name: 'Expand sidebar' })
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await toggle.click()
    await expect(page.getByRole('button', { name: 'Collapse sidebar' })).toHaveAttribute('aria-expanded', 'true')
    await expect.poll(async () => (await sidebar.boundingBox())?.width ?? 0).toBeGreaterThan(200)
    await expect(page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Policies', exact: true })).toBeVisible()
  })

  for (const { width, height } of [
    { width: 844, height: 390 },
    { width: 640, height: 400 },
  ]) {
    test(`on a short ${width}x${height} screen every rail link can be scrolled into view uncovered`, async ({ page }) => {
      await page.setViewportSize({ width, height })
      await page.goto('/home')
      const area = page.locator('#sidebar-nav')
      const links = area.getByRole('link')
      const count = await links.count()
      expect(count).toBeGreaterThan(3)
      // Scrolled into view, each link sits wholly inside the sidebar's nav area, so nothing covers it.
      // Sequential on purpose: each link is scrolled into view before it is measured.
      /* oxlint-disable no-await-in-loop */
      for (let i = 0; i < count; i += 1) {
        const link = links.nth(i)
        await link.scrollIntoViewIfNeeded()
        const box = await link.boundingBox()
        const bounds = await area.boundingBox()
        if (!box || !bounds) throw new Error('missing box')
        expect(box.y).toBeGreaterThanOrEqual(bounds.y - 1)
        expect(box.y + box.height).toBeLessThanOrEqual(bounds.y + bounds.height + 1)
      }
      /* oxlint-enable no-await-in-loop */
    })
  }

  test('rail tooltips show beside their link', async ({ page }) => {
    await page.setViewportSize({ width: 800, height: 900 })
    await page.goto('/home')
    const link = page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Policies', exact: true })
    await link.hover()
    const tip = link.locator('span[aria-hidden="true"]').last()
    await expect(tip).toHaveCSS('opacity', '1')
    const linkBox = await link.boundingBox()
    const tipBox = await tip.boundingBox()
    expect(tipBox && linkBox && tipBox.x >= linkBox.x + linkBox.width).toBeTruthy()
    expect(tipBox && linkBox && Math.abs(tipBox.y + tipBox.height / 2 - (linkBox.y + linkBox.height / 2)) < 2).toBeTruthy()
  })

  test('lg (1024–1439 px): sidebar and main, the sidebar collapses to a 64 px rail', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto('/home')
    const sidebar = page.getByRole('complementary', { name: 'Sidebar' })
    await expect(sidebar).toBeVisible()
    const box = await sidebar.boundingBox()
    const mainBox = await page.getByRole('main').boundingBox()
    expect(box?.width ?? 0).toBeGreaterThan(200)
    expect(mainBox?.x ?? 0).toBeGreaterThanOrEqual((box?.x ?? 0) + (box?.width ?? 0))
    await page.getByRole('button', { name: 'Collapse sidebar' }).click()
    await expect.poll(async () => (await sidebar.boundingBox())?.width ?? 0).toBe(64)
    await expect(page.getByRole('navigation', { name: 'Tabs' })).toBeHidden()
  })

  test('lg: the document viewer is not docked beside the conversation', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto('/ask/sample-conversation')
    await expect(mainHeading(page)).toHaveText('Conversation')
    await expect(page.getByRole('complementary', { name: 'Document viewer' })).toBeHidden()
  })

  test('xl (≥ 1440 px): sidebar, main and document viewer side by side', async ({ page }) => {
    await page.setViewportSize({ width: 1500, height: 900 })
    await page.goto('/ask/sample-conversation')
    const sidebar = await page.getByRole('complementary', { name: 'Sidebar' }).boundingBox()
    const main = await page.getByRole('main').boundingBox()
    const viewer = page.getByRole('complementary', { name: 'Document viewer' })
    await expect(viewer).toBeVisible()
    const viewerBox = await viewer.boundingBox()
    expect(sidebar && main && viewerBox).toBeTruthy()
    if (!sidebar || !main || !viewerBox) return
    expect(main.x).toBeGreaterThanOrEqual(sidebar.x + sidebar.width)
    expect(viewerBox.x).toBeGreaterThanOrEqual(main.x + main.width - 1)
  })

  test('the top bar has the policy switcher, search and theme toggle', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto('/home')
    const banner = page.getByRole('banner')
    await expect(banner.getByRole('button', { name: /Policy:/ })).toBeVisible()
    await expect(banner.getByRole('button', { name: /Search/ })).toBeVisible()
    await expect(banner.getByRole('radiogroup', { name: 'Theme' })).toBeVisible()
  })

  test('the sidebar has the Ask button, recent conversations and the user menu', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto('/home')
    const sidebar = page.getByRole('complementary', { name: 'Sidebar' })
    await expect(sidebar.getByRole('link', { name: 'PolicyLens home' })).toBeVisible()
    await expect(sidebar.getByRole('heading', { name: 'Recent conversations' })).toBeVisible()
    await expect(sidebar.getByRole('button', { name: 'Account' })).toBeVisible()
  })
})

test.describe('mobile tab bar', () => {
  test('marks the current tab and navigates', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/home')
    const tabs = page.getByRole('navigation', { name: 'Tabs' })
    await expect(tabs.getByRole('link', { name: 'Home', exact: true })).toHaveAttribute('aria-current', 'page')
    await tabs.getByRole('link', { name: 'Tools', exact: true }).click()
    await expect(page).toHaveURL(/\/tools\/claim$/)
    await expect(tabs.getByRole('link', { name: 'Tools', exact: true })).toHaveAttribute('aria-current', 'page')
    await tabs.getByRole('link', { name: 'Me', exact: true }).click()
    await expect(mainHeading(page)).toHaveText('Settings')
    await expect(mainHeading(page)).toBeFocused()
  })

  test('hides on scroll down and returns on scroll up', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 600 })
    await page.goto('/home')
    const tabs = page.getByRole('navigation', { name: 'Tabs' })
    await expect(tabs).toBeInViewport()
    await page.evaluate(() => {
      document.getElementById('main')?.append(Object.assign(document.createElement('div'), { style: 'height:3000px' }))
    })
    await page.mouse.wheel(0, 600)
    await expect(tabs).toHaveAttribute('data-hidden', 'true')
    await expect(tabs).not.toBeInViewport()
    await page.mouse.wheel(0, -200)
    await expect(tabs).toHaveAttribute('data-hidden', 'false')
    await expect(tabs).toBeInViewport()
  })

  for (const reducedMotion of ['no-preference', 'reduce'] as const) {
    test(`comes back fully visible while it holds keyboard focus (${reducedMotion})`, async ({ page }) => {
      await page.emulateMedia({ reducedMotion })
      await page.setViewportSize({ width: 375, height: 700 })
      await page.goto('/home')
      const tabs = page.getByRole('navigation', { name: 'Tabs' })
      await page.evaluate(() => {
        document.getElementById('main')?.append(Object.assign(document.createElement('div'), { style: 'height:3000px' }))
      })
      await page.mouse.wheel(0, 600)
      await expect(tabs).toHaveAttribute('data-hidden', 'true')
      await page.keyboard.press('Shift+Tab')
      await expect(tabs.getByRole('link', { name: 'Me', exact: true })).toBeFocused()
      await expect(tabs).toHaveAttribute('data-hidden', 'false')
      await expect(tabs).toBeInViewport({ ratio: 1 })
      await expect(tabs).toHaveCSS('opacity', '1')
      await expect(tabs).toHaveCSS('pointer-events', 'auto')
    })
  }

  test('with reduced motion the tab bar fades instead of sliding', async ({ page }) => {
    await page.emulateMedia({ reducedMotion: 'reduce' })
    await page.setViewportSize({ width: 390, height: 600 })
    await page.goto('/home')
    const property = await page
      .getByRole('navigation', { name: 'Tabs' })
      .evaluate((el) => getComputedStyle(el).transitionProperty)
    expect(property).toBe('opacity')
  })
})

test.describe('accessibility of the shell', () => {
  for (const colorScheme of ['light', 'dark'] as const) {
    for (const path of ['/', '/home', '/ask/sample-conversation', '/login', '/no-such-page']) {
      test(`${path} has no axe violations in the ${colorScheme} theme`, async ({ page }) => {
        await page.emulateMedia({ colorScheme })
        await page.goto(path)
        await expect(mainHeading(page)).toBeVisible()
        const results = await new AxeBuilder({ page })
          .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
          .analyze()
        expect(results.violations).toEqual([])
      })
    }
  }

  test('the command palette has no axe violations', async ({ page }) => {
    await page.goto('/home')
    await expect(mainHeading(page)).toBeVisible()
    await page.getByRole('button', { name: /Search/ }).click()
    await expect(page.getByRole('dialog', { name: 'Command palette' })).toBeVisible()
    const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze()
    expect(results.violations).toEqual([])
  })
})
