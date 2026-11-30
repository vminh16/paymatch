import { randomInt, randomUUID } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import type { ApprovalPreview } from '../src/api/decisions'
import type { ApiInvoice, ApiInvoiceSummary } from '../src/api/invoices'
import { expect, test, type Locator, type Page } from '@playwright/test'

// Shared helpers for the baseline specs. Screenshots go to the baseline output folder.
// Screenshots go to e2e/.results/shots (git-ignored); override with E2E_SHOTS_DIR to keep a baseline elsewhere.
export const SHOTS = process.env.E2E_SHOTS_DIR ?? 'e2e/.results/shots'
// Sample sign-ins served by sim-world (GET /sim/identity/demo-accounts); needs the backend up (make up).
export const ACCOUNTS = { owner: 'Nguyễn Thị Lan', accountant: 'Trần Thu Trang', manager: 'Vũ Thành Long' } as const

export const shot = (page: Page, name: string) => page.screenshot({ path: `${SHOTS}/${name}.png` })

// Collects browser console errors and uncaught page errors; call expectNoErrors at the end of a test.
// `allow` lists console lines a test provokes on purpose (e.g. the browser's own log of an expected 401).

export function watchErrors(page: Page, allow: RegExp[] = []) {
  const errors: string[] = []
  // Failed external loads (Google Fonts when the machine is offline or the network flaps) are environment noise, not app errors.
  // HTTP failures are judged by URL below; the browser's own "status of N" console line carries none.
  page.on('console', (m) => m.type() === 'error' && ![/Failed to load resource: net::ERR_/, /Failed to load resource: the server responded/, ...allow].some((r) => r.test(m.text())) && errors.push(`console: ${m.text()}`))
  page.on('pageerror', (e) => errors.push(`pageerror: ${e.message}`))
  page.on('response', (r) => {
    const url = r.url()
    if (r.request().method() === 'GET' && r.status() === 404 && /^\/m\/invoices\/[^/]+\/adjustment-request$/.test(new URL(url).pathname)) return
    if (r.status() >= 400 && ![...allow].some((x) => x.test(`${r.status()} ${url}`))) errors.push(`http ${r.status()} ${url}`)
  })
  return {
    errors,
    expectNone: () => expect(errors, 'browser console errors').toEqual([]),
  }
}

// Landing -> sign-in page. Waits for the intro overlay to finish so the header button is stable.
export async function openSignIn(page: Page) {
  await page.goto('/')
  await expect(page.getByRole('heading', { level: 1 })).toContainText(/CHECK EVERY INVOICE/i, { timeout: 10000 })
  await page.getByRole('button', { name: 'Sign in', exact: true }).first().click()
}

export async function signIn(page: Page, who: keyof typeof ACCOUNTS = 'owner') {
  await openSignIn(page)
  await page.getByRole('button', { name: `Sign in as ${ACCOUNTS[who]}` }).click()
  await expect(page.getByRole('navigation', { name: 'Điều hướng chính' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Kế toán trưởng', level: 1 })).toBeVisible()
}

// Opens a rail panel on hover (as a mouse user does) and returns its locator.
// The panel is the aside next to the nav (the right pane is the aside with its own header). Hover is retried because
// the previous panel may still be fading out when the pointer moves on.
export async function railPanel(page: Page, name: string) {
  const nav = page.getByRole('navigation', { name: 'Điều hướng chính' })
  const panel = nav.locator('xpath=..').locator(`aside[aria-label="${name}"]`)
  await expect(async () => {
    // Hover only opens on pointer entry, so each retry must leave the rail first.
    await page.mouse.move(700, 400)
    await nav.getByRole('button', { name, exact: true }).hover()
    await expect(panel).toBeVisible({ timeout: 1000 })
  }).toPass({ timeout: 8000 })
  return panel
}

// Prefer the immutable invoice id; legacy numbered scenarios must match exactly one row.
export async function openInvoice(page: Page, vendor: string, number: string | null, invoiceId?: string) {
  if (!number && !invoiceId) throw new Error('Unnumbered invoices require an invoice id')
  const panel = await railPanel(page, 'Hóa đơn')
  const row = invoiceId ? panel.locator(`button[data-invoice-id="${invoiceId}"]`) : panel.getByRole('button').filter({ hasText: vendor }).filter({ hasText: number ?? '' })
  await expect(row).toHaveCount(1)
  await row.click()
  const pane = rightPane(page, 'Hóa đơn')
  if (number) await expect(pane.getByText(number).first()).toBeVisible()
  else {
    await expect(pane).toBeVisible()
  }
  return pane
}

export const rightPane = (page: Page, title: string) => page.locator(`aside[aria-label="${title}"]:has(> header)`)

type InvestigationActivity = { bots: string[]; finished: string[]; running: boolean }

export async function expectLiveInvestigation(page: Page) {
  const number = String(randomInt(10_000_000, 100_000_000))
  const name = '1C26TSV_00005511.xml'
  const xml = await readFile(new URL(`../src/demo/samples/${name}`, import.meta.url), 'utf8')
  expect(xml).toContain('<SHDon>00005511</SHDon>')
  const jwt = await page.evaluate(() => JSON.parse(sessionStorage.getItem('paymatch.session')!).session_jwt as string)
  const upload = await page.request.post('/m/invoices:upload', {
    headers: { Authorization: `Bearer ${jwt}`, 'Idempotency-Key': randomUUID() },
    multipart: {
      file: { name, mimeType: 'application/xml', buffer: Buffer.from(xml.replace('<SHDon>00005511</SHDon>', `<SHDon>${number}</SHDon>`)) },
    },
  })
  expect(upload.status()).toBe(202)

  // Record transient rows before the refreshed invoice replaces the investigation section.
  const activity = await page.evaluateHandle(() => {
    const bots = new Set<string>()
    const finished = new Set<string>()
    let running = false
    const observer = new MutationObserver(() => {
      const avatars = document.querySelectorAll('aside[aria-label="Hóa đơn"]:has(> header) [aria-live="polite"] svg[role="img"]')
      for (const avatar of avatars) {
        const name = avatar.getAttribute('aria-label')
        const row = avatar.parentElement
        if (!name || !row) continue
        bots.add(name)
        if (row.textContent?.endsWith('…')) running = true
        if (row.querySelector('[aria-label="Không có vấn đề"], [aria-label="Có điểm cần xem"]')) finished.add(name)
      }
    })
    observer.observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['aria-label'] })
    return { observer, read: (): InvestigationActivity => ({ bots: [...bots], finished: [...finished], running }) }
  })

  const panel = await railPanel(page, 'Hóa đơn')
  await panel.getByRole('button').filter({ hasText: number }).click()
  const pane = rightPane(page, 'Hóa đơn')
  await expect(pane.locator('[aria-live="polite"]')).toBeVisible()
  await shot(page, '20-investigation-running')
  const invoiceHeader = pane.locator(':scope > header + div > div').first()
  await expect(invoiceHeader.getByText(/^(Xanh|Vàng|Đỏ)$/)).toBeVisible({ timeout: 600_000 })
  const observed = await activity.evaluate(({ observer, read }) => {
    observer.disconnect()
    return read()
  })
  await activity.dispose()
  expect(observed.bots.length).toBeGreaterThan(0)
  expect(observed.running).toBe(true)
  expect(observed.finished.sort()).toEqual(observed.bots.sort())
}

// Step-up form: demo mode prints the OTP under the input ("Môi trường thử: mã là 123456").
export async function stepUp(page: Page, scope = page.locator('body')) {
  const hint = scope.getByText(/Môi trường thử: mã là/)
  await expect(hint).toBeVisible()
  const otp = (await hint.innerText()).match(/\d{6}/)![0]
  await scope.getByLabel('Mã OTP gửi tới số của chủ chuỗi').fill(otp)
  await scope.getByRole('button', { name: 'Xác nhận' }).click()
}

export const clock = (page: Page) => page.getByRole('button', { name: 'Bảng điều khiển demo' })

// The signed-in session's JWT, for reading the same merchant API the page reads.
export async function apiGet<T>(page: Page, path: string): Promise<T> {
  const jwt = await page.evaluate(() => JSON.parse(sessionStorage.getItem('paymatch.session')!).session_jwt as string)
  const res = await page.request.get(path, { headers: { Authorization: `Bearer ${jwt}` } })
  expect(res.ok(), `${path} -> ${res.status()}`).toBeTruthy()
  return res.json()
}

export async function openPendingInvoice(page: Page, action: 'approve' | 'reject', severity?: ApiInvoiceSummary['severity']) {
  const { items } = await apiGet<{ items: ApiInvoiceSummary[] }>(page, '/m/invoices?limit=200')
  const pending = items.filter((item) => item.status === 'pending_approval' && (!severity || item.severity === severity))
  // Leave green invoices for the dedicated green approval spec when other candidates are available.
  pending.sort((a, b) => Number(a.severity === 'green') - Number(b.severity === 'green'))
  for (const item of pending) {
    const path = `/m/invoices/${item.invoice_id}`
    const invoice = await apiGet<ApiInvoice>(page, path)
    if (invoice.status !== 'pending_approval' || !invoice.allowed_actions.includes(action)) continue
    const preview = action === 'approve' ? await apiGet<ApprovalPreview>(page, `${path}/approval-preview`) : null
    if (preview?.gate_decision === 'DENY' || preview?.channel === 'escrow') continue
    return { invoice, path, pane: await openInvoice(page, invoice.vendor_name ?? 'Người bán chưa có trong danh bạ', invoice.number, invoice.invoice_id), preview }
  }
  test.skip(true, 'no pending_approval invoice in the demo data: reseed with make up')
  throw new Error('No suitable pending_approval invoice')
}

export async function openApprovalPreview(pane: Locator, preview: ApprovalPreview) {
  await pane.getByRole('button', { name: /^Duyệt / }).click()
  if (preview.verification_required) {
    await pane.getByLabel('Người bán xác nhận đúng tài khoản và số tiền').check()
  }
}
