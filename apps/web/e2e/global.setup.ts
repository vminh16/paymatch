import { test as setup } from '@playwright/test'
import { resetDemo, signIn } from './baseline-helpers'

// Start every serial run with the seeded tenant. Financial cases can also restore their own fixtures.
setup('reset the demo tenant before the serial run', async ({ page }) => {
  await signIn(page)
  await resetDemo(page)
})
