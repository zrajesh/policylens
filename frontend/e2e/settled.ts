import type { Page } from '@playwright/test'

// Waits until every finite animation (cross-fades, popover entrances) has finished, so an axe scan
// reads the colours a person sees at rest, not a half-faded frame. Endless ones (shimmer) are ignored.
export async function settled(page: Page): Promise<void> {
  await page.waitForFunction(() =>
    document
      .getAnimations()
      .filter((animation) => animation.effect?.getTiming().iterations !== Infinity)
      .every((animation) => animation.playState === 'finished'),
  )
}
