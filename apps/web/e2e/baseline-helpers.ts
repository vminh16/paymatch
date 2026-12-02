// E2E data rules (T12b): the config runs every spec serially (workers=1, fullyParallel=false). global.setup.ts resets the
// demo before the run. The financial specs also restore the demo state around tests that use the
// business clock or the daily auto-pay budget. Each spec
// sends its OWN sim-world template (no two specs share one), because sending a template again returns the same invoice,
// and follows only the invoice ids that send returned.
import { randomInt, randomUUID } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import type { ApprovalPreview } from '../src/api/decisions'
import type { ApiInvoice, ApiInvoiceSummary } from '../src/api/invoices'
import { expect, type Locator, type Page } from '@playwright/test'

// Shared helpers for the baseline specs. Screenshots go to the baseline output folder.
// Screenshots go to e2e/.results/shots (git-ignored); override with E2E_SHOTS_DIR to keep a baseline elsewhere.
export const SHOTS = process.env.E2E_SHOTS_DIR ?? 'e2e/.results/shots'
// Seed accounts (sim-world identity.json). The sign-in page lists only the two chain owners (decision 6C);
// the accountant and the store manager sign in by typing their phone number and the demo password.
export const ACCOUNTS = { owner: 'Nguyễn Thị Lan', accountant: 'Trần Thu Trang', manager: 'Vũ Thành Long', cuong: 'Lê Quốc Cường' } as const
const TYPED_SIGN_IN: Partial<Record<keyof typeof ACCOUNTS, string>> = { accountant: '0901000002', manager: '0901000019' }
export const DEMO_PASSWORD = 'demo1234'
export const SAMPLE_ACCOUNTS = ['Nguyễn Thị Lan', 'Lê Quốc Cường']
export const consoleUrl = process.env.CONSOLE_API_URL ?? 'http://localhost:8002'

export async function consoleAuth(page: Page) {
  // Trần Minh Quân, the demo risk analyst from sim-world identity.json.
  const sso = await page.request.post('/sim/identity/staff-tokens', { data: { staff_id: 'stf_01M88AJW8RJ1TCEHH0JBCXPD34' } })
  await expect(sso).toBeOK()
  const session = await page.request.post(`${consoleUrl}/console/auth/session`, { data: { sso_token: (await sso.json()).sso_token } })
  await expect(session).toBeOK()
  return { Authorization: `Bearer ${(await session.json()).staff_jwt}` }
}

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

export async function signIn(page: Page, who: keyof typeof ACCOUNTS = 'owner', { keepTour = false } = {}) {
  await openSignIn(page)
  const phone = TYPED_SIGN_IN[who]
  if (phone) {
    await page.getByLabel('Phone number').fill(phone)
    await page.getByLabel('Password').fill(DEMO_PASSWORD)
    await page.getByRole('button', { name: 'Sign in', exact: true }).last().click()
  } else await page.getByRole('button', { name: `Sign in as ${ACCOUNTS[who]}` }).click()
  await expect(page.getByRole('navigation', { name: 'Điều hướng chính' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Kế toán trưởng', level: 1 })).toBeVisible()
  const tour = page.getByRole('region', { name: 'Hướng dẫn sử dụng' })
  if (!keepTour && await tour.isVisible().catch(() => false)) {
    await tour.getByRole('button', { name: 'Để sau' }).click()
    await expect(tour).toBeHidden()
  }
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
  // The upload bypassed the app; in collection mode no job event refreshes the list, so reload like a returning user.
  await page.reload()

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
  // Open the invoice with the observer attached before starting work, so effects specs still see every bot.
  await analyseNewInvoices(page)
  await expect(pane.locator('[aria-live="polite"]').first()).toBeVisible()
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
export async function stepUp(page: Page, scope = page.locator('body'), checkWrongCode = false) {
  const hint = scope.getByText(/Môi trường thử: mã là/)
  await expect(hint).toBeVisible()
  const otp = (await hint.innerText()).match(/\d{6}/)![0]
  const input = scope.getByLabel('Mã OTP gửi tới số của chủ chuỗi')
  const confirm = scope.getByRole('button', { name: 'Xác nhận', exact: true })
  if (checkWrongCode) {
    const rejected = page.waitForResponse((response) => /\/sim\/identity\/step-up-challenges\/[^/]+:verify$/.test(new URL(response.url()).pathname))
    await input.fill(otp === '000000' ? '111111' : '000000')
    await confirm.click()
    expect((await rejected).status()).toBe(403)
    await expect(scope.getByRole('alert')).toHaveText('Xác thực chưa được chấp nhận. Hãy xác thực lại.')
  }
  await input.fill(otp)
  await confirm.click()
}

export const clock = (page: Page) => page.getByRole('button', { name: 'Bảng điều khiển demo', exact: true })

// Read the same merchant resources and use the same JWT as the signed-in page.
export async function apiRead(page: Page, path: string) {
  const jwt = await jwtOf(page)
  const res = await page.request.get(path, { headers: { Authorization: `Bearer ${jwt}` } })
  expect(res.ok(), `${path} -> ${res.status()}`).toBeTruthy()
  return res
}

export async function apiGet<T>(page: Page, path: string): Promise<T> {
  return (await apiRead(page, path)).json()
}

// The first invoice the spec's own scenario delivered that waits for the owner and allows the action. Follows only the ids
// that send returned, so another spec's data is never picked up.
export async function openPendingInvoice(page: Page, templateId: string, action: 'approve' | 'reject', severity?: ApiInvoiceSummary['severity']) {
  const sent = await scenario(page, templateId)
  for (const item of sent) {
    if (item.status !== 'pending_approval' || (severity && item.severity !== severity)) continue
    const path = `/m/invoices/${item.invoice_id}`
    const invoice = await apiGet<ApiInvoice>(page, path)
    if (invoice.status !== 'pending_approval' || !invoice.allowed_actions.includes(action)) continue
    const preview = action === 'approve' ? await apiGet<ApprovalPreview>(page, `${path}/approval-preview`) : null
    if (preview?.gate_decision === 'DENY' || preview?.channel === 'escrow') continue
    return { invoice, path, pane: await openInvoice(page, invoice.vendor_name ?? 'Người bán chưa có trong danh bạ', invoice.number, invoice.invoice_id), preview }
  }
  const got = sent.map((i) => `${i.number || i.invoice_id}: ${i.status}/${i.severity ?? 'chưa màu'}`).join(', ')
  throw new Error(`${templateId}: no ${severity ?? ''} pending_approval invoice allows ${action}; the live agent produced [${got}]`)
}

export async function openApprovalPreview(pane: Locator, preview: ApprovalPreview) {
  await pane.getByRole('button', { name: /^Duyệt / }).click()
  if (preview.verification_required) {
    await pane.getByLabel('Người bán xác nhận đúng tài khoản và số tiền').check()
  }
}

const jwtOf = (page: Page) => page.evaluate(() => JSON.parse(sessionStorage.getItem('paymatch.session')!).session_jwt as string)

// Sends a sim-world scenario the way the demo dock does and waits until every invoice it delivered has finished the live
// investigation. Sending again is idempotent in sim-world: an invoice that already landed is returned as it is now.
export async function scenario(page: Page, templateId: string): Promise<ApiInvoiceSummary[]> {
  const sent = await page.request.post('/sim/scenario/invoices:send', { data: { template_id: templateId } })
  expect(sent.ok(), `send ${templateId} -> ${sent.status()}`).toBeTruthy()
  const body = await sent.json() as { message_id?: string | null; bill_id?: string | null; extra_message_ids?: string[] }
  const refs = [body.message_id ?? body.bill_id, ...(body.extra_message_ids ?? [])].filter((r): r is string => !!r)
  expect(refs.length, `${templateId} delivered a document`).toBeGreaterThan(0)
  const readMatches = () => Promise.all(refs.map((ref) => apiGet<{ items: ApiInvoiceSummary[] }>(page, `/m/invoices?source_ref=${encodeURIComponent(ref)}&limit=5`)))
  let items: ApiInvoiceSummary[] = []
  await expect.poll(async () => {
    const matches = await readMatches()
    items = matches.flatMap((match) => match.items)
    return matches.every((match) => match.items.length > 0)
  }, { timeout: 60_000, message: `${templateId} landed` }).toBe(true)
  if (items.some((invoice) => invoice.status === 'new')) await analyseNewInvoices(page)
  await expect.poll(async () => {
    const pages = await readMatches()
    items = pages.flatMap((p) => p.items)
    return pages.every((p) => p.items.length) && items.every((i) => i.status !== 'new' && i.status !== 'investigating')
  }, { timeout: 600_000, intervals: [2_000, 5_000], message: `${templateId} landed and finished investigating` }).toBe(true)
  return items
}

// Demo reset (decision 12a): global setup and isolated financial scenarios restore the seeded tenant.
export async function resetDemo(page: Page) {
  const reset = await page.request.post('/m/demo:reset', { headers: { Authorization: `Bearer ${await jwtOf(page)}`, 'Idempotency-Key': randomUUID() }, data: {} })
  expect(reset.ok(), `demo reset -> ${reset.status()}`).toBeTruthy()
}

// The spec's own scenario invoice in the state the test starts from; the run-wide reset guarantees it is unused.
export async function freshScenario(page: Page, templateId: string, usable: (i: ApiInvoiceSummary) => boolean) {
  const sent = await scenario(page, templateId)
  const found = sent.find(usable)
  expect(found, `${templateId} yields a usable invoice; the live agent produced ${sent.map((i) => `${i.status}/${i.severity ?? 'chưa màu'}`).join(', ')}`).toBeTruthy()
  return found!
}

// Sign a real mandate through the owner's UI so the Gate sees the same policy as the agent.
export async function signMandateMode(page: Page, mode: 'review_only' | 'ask_first' | 'auto_pay', { onlyVendor, checkWrongCode = false }: { onlyVendor?: string; checkWrongCode?: boolean } = {}) {
  const label = { auto_pay: 'Tự chi trong hạn mức', ask_first: 'Hỏi trước khi chi', review_only: 'Chỉ đối soát' }[mode]
  const panel = await railPanel(page, 'Quy tắc chi tiền')
  await panel.getByRole('button', { name: 'Sửa quy tắc, mở lại tự chi' }).click()
  const pane = rightPane(page, 'Quy tắc chi tiền')
  await pane.getByText(label, { exact: true }).click()
  if (onlyVendor) {
    const vendor = pane.getByRole('checkbox', { name: onlyVendor, exact: true })
    await expect(vendor).toBeVisible()
    const selectedVendors = pane.locator('input[type="checkbox"]:checked')
    while (await selectedVendors.count()) await selectedVendors.first().uncheck()
    await vendor.check()
  }
  await pane.getByRole('button', { name: /Xác thực và lưu phiên bản/ }).click()
  await stepUp(page, pane, checkWrongCode)
  await expect(pane.getByRole('status')).toHaveText(/Đã lưu phiên bản \d+\./)
}

// The demo tenant collects documents and waits for the user's command (T18); specs give that command the way the chat does.
// Keep the command conversation within a browser page and its current auth session.
const commandConversations = new WeakMap<Page, { jwt: string; conversationId: string }>()
export async function analyseNewInvoices(page: Page) {
  const jwt = await jwtOf(page)
  const headers = () => ({ Authorization: `Bearer ${jwt}`, 'Idempotency-Key': randomUUID() })
  const start = (conversationId: string) => page.request.post(`/m/conversations/${conversationId}/analysis`, { headers: headers(), data: {} })
  const cached = commandConversations.get(page)
  let started = cached?.jwt === jwt ? await start(cached.conversationId) : undefined
  if (!started || started.status() === 404) {
    const created = await page.request.post('/m/conversations', { headers: headers(), data: { title: 'Phân tích hóa đơn mới', context: null } })
    expect(created.ok(), `create conversation -> ${created.status()}`).toBeTruthy()
    const { conversation_id: conversationId } = await created.json() as { conversation_id: string }
    const asked = await page.request.post(`/m/conversations/${conversationId}/messages`, { headers: headers(), data: { text: 'Hôm nay có gì?' } })
    expect(asked.ok(), `ask -> ${asked.status()}`).toBeTruthy()
    commandConversations.set(page, { jwt, conversationId })
    started = await start(conversationId)
  }
  // 409 means nothing is waiting: the tenant analyses on arrival, or the invoice was already analysed.
  expect([202, 409], `start analysis -> ${started.status()}`).toContain(started.status())
}
