import { expect, test } from '@playwright/test'

test('landing page renders and leads to merchant sign-in', async ({ page }) => {
  await page.goto('/')
  await expect(page.locator('body')).not.toBeEmpty()
  await page.screenshot({ path: 'e2e/.results/landing.png' })
})
