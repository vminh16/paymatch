import { expect, test } from '@playwright/test'
import { ACCOUNTS, SAMPLE_ACCOUNTS, openSignIn, shot, signIn, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })
test.describe.configure({ timeout: 90_000 })

// Baseline: public landing, sign-in (three sample accounts), session, sign-out.
test('landing: intro, hero, language switch, sections', async ({ page }) => {
  const err = watchErrors(page)
  await page.goto('/')
  // Intro overlay (brand dot grows into the mark): mid-animation frames.
  await page.waitForTimeout(350)
  await shot(page, '01-landing-intro-350ms')
  await page.waitForTimeout(900)
  await shot(page, '01-landing-intro-1250ms')
  await expect(page.getByRole('heading', { level: 1 })).toContainText(/CHECK EVERY INVOICE/i, { timeout: 8000 })
  await page.waitForTimeout(1500)
  await shot(page, '01-landing-hero')
  await expect(page.getByText('Meet your accounting team')).toBeVisible()

  // Language switch EN -> VI changes copy but not structure.
  await page.getByText('VI', { exact: true }).first().click()
  await expect(page.getByRole('button', { name: 'Đăng nhập', exact: true }).first()).toBeVisible()
  await shot(page, '01-landing-vi')
  await page.getByText('EN', { exact: true }).first().click()
  await expect(page.getByRole('button', { name: 'Sign in', exact: true }).first()).toBeVisible()

  // Hero demo auto-advances through its scenario tabs (about 1.1 s per step).
  const selected = () => page.getByRole('tablist', { name: 'Demo' }).getByRole('tab', { selected: true }).innerText()
  const first = await selected()
  await expect.poll(selected, { timeout: 20000, intervals: [500] }).not.toBe(first)
  await page.mouse.wheel(0, 1400)
  await page.waitForTimeout(800)
  await shot(page, '01-landing-scrolled')
  err.expectNone()
})

test('sign-in: wrong password, console tab, quick sign-in', async ({ page }) => {
  const err = watchErrors(page, [/^401 .*merchant-logins/])
  await openSignIn(page)
  await expect(page.getByRole('heading', { name: 'Sign in to PayMatch' })).toBeVisible()
  await shot(page, '02-signin')

  await page.getByLabel('Phone number').fill('0901000001')
  await page.getByLabel('Password').fill('wrong')
  await page.getByRole('button', { name: 'Sign in', exact: true }).last().click()
  await expect(page.getByRole('alert')).toHaveText('Wrong phone number or password.')
  await shot(page, '02-signin-error')

  // Typing the right credentials by hand works as well as the quick buttons.
  await page.getByLabel('Password').fill('demo1234')
  await page.getByRole('button', { name: 'Sign in', exact: true }).last().click()
  await expect(page.getByRole('heading', { name: 'Kế toán trưởng', level: 1 })).toBeVisible()
  err.expectNone()
})

// Decision 6C: the sample list offers only the two chain owners; the other seed accounts sign in by phone.
test('sign-in: sample accounts are exactly Lan and Cường', async ({ page }) => {
  await openSignIn(page)
  const samples = page.getByRole('button', { name: /^Sign in as / })
  await expect(samples).toHaveCount(SAMPLE_ACCOUNTS.length)
  for (const name of SAMPLE_ACCOUNTS) await expect(page.getByRole('button', { name: `Sign in as ${name}` })).toBeVisible()
})

test('sign-in: console tab explains the console is a separate app', async ({ page }) => {
  await openSignIn(page)
  await page.getByText('MoMo console', { exact: true }).click()
  // Dev builds set VITE_CONSOLE_URL (.env.development), so the tab links to the separate console app.
  await expect(page.getByRole('link', { name: 'Open the console' })).toHaveAttribute('href', /localhost:5174/)
  await shot(page, '02-signin-console-tab')
})

for (const [key, name] of Object.entries(ACCOUNTS)) {
  test(`sign-in as ${key} reaches the workspace, then signs out`, async ({ page }) => {
    const err = watchErrors(page)
    await signIn(page, key as keyof typeof ACCOUNTS)
    await shot(page, `02-workspace-${key}`)
    // D-ROLES: every role currently sees the owner's workspace (no role limits in the sandbox).
    await expect(page.getByRole('navigation', { name: 'Điều hướng chính' }).getByRole('button', { name: 'Hàng chờ duyệt' })).toBeVisible()

    // Session survives a reload within the tab (sessionStorage), but sandbox data resets to seed.
    await page.reload()
    await expect(page.getByRole('heading', { name: 'Kế toán trưởng', level: 1 })).toBeVisible()

    await page.getByRole('button', { name: 'Tài khoản' }).click()
    await expect(page.getByRole('menu', { name: 'Tài khoản' })).toContainText(name)
    await shot(page, `02-account-menu-${key}`)
    await page.getByRole('menuitem', { name: 'Đăng xuất' }).click()
    await expect(page.getByRole('heading', { level: 1 })).toContainText(/CHECK EVERY INVOICE/i, { timeout: 8000 })
    // Signed out: reloading stays on the landing page.
    await page.reload()
    await expect(page.getByRole('heading', { level: 1 })).toContainText(/CHECK EVERY INVOICE/i, { timeout: 10000 })
    err.expectNone()
  })
}
