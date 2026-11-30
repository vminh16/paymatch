import { test as setup } from '@playwright/test'
import { resetDemo, signIn } from './baseline-helpers'

// The one place a run resets the demo: every spec then sends its own template onto a clean tenant.
setup('reset the demo tenant before the serial run', async ({ page }) => {
  await signIn(page)
  await resetDemo(page)
})
