import { expect, test, type Page } from '@playwright/test'
import { DARK, LIGHT, hexToRgb } from './tokens'

async function readTokens(page: Page, names: string[]): Promise<Record<string, string>> {
  return page.evaluate((tokenNames) => {
    const styles = getComputedStyle(document.documentElement)
    return Object.fromEntries(tokenNames.map((name) => [name, styles.getPropertyValue(name).trim().toUpperCase()]))
  }, names)
}

async function bodyBackground(page: Page): Promise<string> {
  return page.evaluate(() => getComputedStyle(document.body).backgroundColor)
}

test.describe('themes', () => {
  test('follows a light system setting with the design tokens', async ({ page }) => {
    await page.emulateMedia({ colorScheme: 'light' })
    await page.goto('/')
    expect(await readTokens(page, Object.keys(LIGHT))).toEqual(LIGHT)
    expect(await bodyBackground(page)).toBe(hexToRgb(LIGHT['--bg']))
  })

  test('follows a dark system setting with the design tokens', async ({ page }) => {
    await page.emulateMedia({ colorScheme: 'dark' })
    await page.goto('/')
    expect(await readTokens(page, Object.keys(DARK))).toEqual(DARK)
    expect(await bodyBackground(page)).toBe(hexToRgb(DARK['--bg']))
  })

  test('can be switched and the choice survives a reload', async ({ page }) => {
    await page.emulateMedia({ colorScheme: 'light' })
    await page.goto('/')
    const theme = page.getByRole('radiogroup', { name: 'Theme' })
    await theme.getByRole('radio', { name: 'Dark' }).click()
    await expect(theme.getByRole('radio', { name: 'Dark' })).toBeChecked()
    await expect.poll(() => bodyBackground(page)).toBe(hexToRgb(DARK['--bg']))

    await page.reload()
    await expect(page.getByRole('radio', { name: 'Dark' })).toBeChecked()
    expect(await bodyBackground(page)).toBe(hexToRgb(DARK['--bg']))

    await page.getByRole('radio', { name: 'System' }).click()
    await expect.poll(() => bodyBackground(page)).toBe(hexToRgb(LIGHT['--bg']))
    await page.emulateMedia({ colorScheme: 'dark' })
    await expect.poll(() => bodyBackground(page)).toBe(hexToRgb(DARK['--bg']))
  })

  test('theme switch works by keyboard', async ({ page }) => {
    await page.emulateMedia({ colorScheme: 'light' })
    await page.goto('/')
    await page.getByRole('radio', { name: 'Light' }).focus()
    await page.keyboard.press('ArrowRight')
    await page.keyboard.press('Space')
    await expect(page.getByRole('radio', { name: 'Dark' })).toBeChecked()
    await expect.poll(() => bodyBackground(page)).toBe(hexToRgb(DARK['--bg']))
  })
})
