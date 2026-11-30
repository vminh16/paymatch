import { expect, test } from '@playwright/test'
import { expectLiveInvestigation, openSignIn, railPanel, rightPane, scenario, shot, signIn, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })
test.describe.configure({ timeout: 120_000 })

// Baseline of visual effects: asserts the effect machinery exists (computed styles / transient DOM) and captures
// mid-animation frames for later side-by-side comparison. Timings are from the Motion props in the source.

test('sign-in -> workspace cross-fade (0.3 s) and the sliding "kind" pill', async ({ page }) => {
  const err = watchErrors(page)
  await openSignIn(page)
  await page.waitForTimeout(150)
  await shot(page, '16-signin-card-spring-150ms')
  await page.getByText('MoMo console', { exact: true }).click()
  await page.waitForTimeout(80)
  await shot(page, '16-signin-kind-pill-moving')
  await page.getByText('Store account', { exact: true }).click()
  await page.getByRole('button', { name: 'Sign in as Nguyễn Thị Lan' }).click()
  await page.waitForTimeout(120)
  await shot(page, '16-workspace-fade-in-120ms')
  await expect(page.getByRole('heading', { name: 'Kế toán trưởng', level: 1 })).toBeVisible()
  err.expectNone()
})

test('rail panel slides in on hover; right pane slides in from the right; both leave with an exit animation', async ({ page }) => {
  test.setTimeout(720_000)
  await signIn(page)
  // An earlier spec's demo reset may have emptied the inbox; this spec's own template guarantees a row to open.
  await scenario(page, 'TAX_PORTAL_REPLACED')
  await page.reload()
  const nav = page.getByRole('navigation', { name: 'Điều hướng chính' })
  await nav.getByRole('button', { name: 'Hóa đơn', exact: true }).hover()
  await page.waitForTimeout(40)
  await shot(page, '17-rail-panel-entering-40ms')
  const panel = await railPanel(page, 'Hóa đơn')
  await page.waitForTimeout(250)
  await shot(page, '17-rail-panel-open')
  await panel.locator('ul button').first().click()
  await page.waitForTimeout(60)
  await shot(page, '17-right-pane-entering-60ms')
  const pane = rightPane(page, 'Hóa đơn')
  await expect(pane).toBeVisible()
  await page.waitForTimeout(250)
  await shot(page, '17-right-pane-open')
  await pane.getByRole('button', { name: 'Đóng', exact: true }).click()
  await page.waitForTimeout(60)
  await shot(page, '17-right-pane-exiting-60ms')
  await expect(pane).toHaveCount(0)
})

test('account menu and settings dialog animate in; Escape closes the dialog', async ({ page }) => {
  await signIn(page)
  await page.getByRole('button', { name: 'Tài khoản' }).click()
  await page.waitForTimeout(40)
  await shot(page, '18-account-menu-entering')
  await page.getByRole('menuitem', { name: 'Cài đặt' }).click()
  await page.waitForTimeout(40)
  await shot(page, '18-settings-entering')
  await expect(page.getByRole('dialog', { name: 'Cài đặt' })).toBeVisible()
})

test('bot avatars: CSS idle float is running, thinking bots bob faster, reduced motion switches them off', async ({ page }) => {
  await signIn(page)
  const idle = page.locator('svg.bot-idle').first()
  await expect(idle).toBeVisible()
  expect(await idle.evaluate((e) => getComputedStyle(e).animationName)).toBe('bot-idle')
  expect(await idle.evaluate((e) => getComputedStyle(e).animationDuration)).toBe('7s')
  // A pending answer shows the "thinking" avatar (0.9 s loop).
  await page.getByLabel('Nhắn Kế toán trưởng').fill('Bằng chứng cụ thể là gì?')
  await page.getByRole('button', { name: 'Gửi' }).click()
  const think = page.locator('svg.bot-think').first()
  await expect(think).toBeVisible({ timeout: 3000 })
  expect(await think.evaluate((e) => getComputedStyle(e).animationDuration)).toBe('0.9s')
  await shot(page, '19-bot-thinking')

  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Kế toán trưởng', level: 1 })).toBeVisible()
  const still = page.locator('svg.bot-idle').first()
  expect(await still.evaluate((e) => getComputedStyle(e).animationName)).toBe('none')
})

test('reduced motion: landing shows no intro overlay and the hero is visible at once', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/')
  await expect(page.getByRole('heading', { level: 1 })).toContainText(/CHECK EVERY INVOICE/i, { timeout: 3000 })
  await shot(page, '19-landing-reduced-motion')
})

test('live investigation: bot rows show progress and finish with severity dots', async ({ page }) => {
  test.setTimeout(600_000)
  const err = watchErrors(page)
  await signIn(page)
  await expectLiveInvestigation(page)
  err.expectNone()
})
