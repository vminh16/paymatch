import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { expect, test } from '@playwright/test'
import type { ApiInvoice, ApiInvoiceSummary } from '../src/api/invoices'
import type { Budget, History } from '../src/api/money'
import type { Mandate } from '../src/api/operations'
import { apiGet, consoleAuth, consoleUrl, openInvoice, resetDemo, scenario, shot, signIn, signMandateMode, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })

const POS_TEMPLATE = 'BRD_05_POS_SOFTWARE_12M'
const seed = JSON.parse(readFileSync(new URL('../../../services/sim-world/data/demo/living_demo.json', import.meta.url), 'utf8')) as {
  morning: { tenant_id: string; template_id: string | null; invoice_id: string }[]
  history: { tenant_id: string; invoice_id: string; method: string | null }[]
}

test.afterEach(async ({ browser }, info) => {
  if (info.status === 'passed') return
  const page = await browser.newPage({ baseURL: info.project.use.baseURL })
  try {
    await signIn(page)
    await resetDemo(page)
  } finally {
    await page.close()
  }
})

test('demo dock advances the day, pays POS by virtual card and restores the seed', async ({ page }) => {
  test.setTimeout(900_000)
  const err = watchErrors(page, [/^403 .*\/sim\/identity\/step-up-challenges\/[^/]+:verify$/])
  await signIn(page)
  const today = async () => (await apiGet<{ today: string }>(page, '/m/business-clock')).today
  const seedToday = await today()
  const posSeed = seed.morning.find((item) => item.template_id === POS_TEMPLATE)!
  const path = `/m/invoices/${posSeed.invoice_id}`
  const pos = await apiGet<ApiInvoice>(page, path)
  expect(pos.vendor_name).toBeTruthy()
  expect(pos.vendor_id).toBeTruthy()
  // T18 analyses the entire morning. A real, POS-only mandate reserves this test's allowance for its own vendor.
  await signMandateMode(page, 'auto_pay', { onlyVendor: pos.vendor_name!, checkWrongCode: true })
  expect(await apiGet<Mandate>(page, '/m/mandate')).toMatchObject({ mode: 'auto_pay', auto_pay_vendor_ids: [pos.vendor_id] })
  await page.getByRole('complementary', { name: 'Quy tắc chi tiền', exact: true }).getByRole('button', { name: 'Đóng' }).click()
  const budget = await apiGet<Budget>(page, '/m/auto-pay-budget')
  expect(budget.auto_pay_remaining_vnd).toBeGreaterThanOrEqual(pos.total_vnd!)

  const [found] = await scenario(page, POS_TEMPLATE)
  expect(found.invoice_id).toBe(pos.invoice_id)
  expect(found.severity, `BRD_05 analysis: ${found.status} (${found.reason_codes.join(', ')})`).toBe('green')
  const readPos = () => apiGet<ApiInvoice>(page, path)
  await expect.poll(async () => (await readPos()).status, { timeout: 120_000 }).toMatch(/^(scheduled|paid)$/)
  const invoice = await readPos()
  expect(invoice.approval?.method).toBe('mandate')
  expect(invoice.scheduled_for).toBeTruthy()
  // Let the remaining morning jobs finish before changing the shared clock or resetting fixtures.
  await expect.poll(async () => (await apiGet<{ items: ApiInvoiceSummary[] }>(page, '/m/invoices?status=investigating&limit=1')).items.length,
    { timeout: 240_000 }).toBe(0)

  const payOn = invoice.scheduled_for!
  expect([0, 6], 'core schedules automatic payments on working days').not.toContain(new Date(`${payOn}T00:00:00Z`).getUTCDay())
  if (payOn > seedToday) expect((await readPos()).status).toBe('scheduled')
  else await expect.poll(async () => (await readPos()).status, { timeout: 120_000 }).toBe('paid')
  await page.getByRole('button', { name: 'Bảng điều khiển demo', exact: true }).click()
  const dock = page.getByRole('region', { name: 'Bảng điều khiển demo' })
  // Treasury can legitimately propose today. The dock must still advance the business day in that case.
  do {
    const before = await today()
    const next = new Date(`${before}T00:00:00Z`)
    do { next.setUTCDate(next.getUTCDate() + 1) } while ([0, 6].includes(next.getUTCDay()))
    await dock.getByRole('button', { name: 'Sang ngày tiếp theo' }).click()
    await expect.poll(today).toBe(next.toISOString().slice(0, 10))
  } while ((await today()) < payOn)
  if (payOn > seedToday) expect(await today()).toBe(payOn)
  await expect(dock).toContainText(`Giờ nghiệp vụ: `)
  const pane = await openInvoice(page, invoice.vendor_name!, invoice.number, invoice.invoice_id)
  await expect(pane.locator('div.flex-1 > div').first().getByText('Đã chi', { exact: true })).toBeVisible({ timeout: 180_000 })
  const paid = await readPos()
  expect(paid.payment).toMatchObject({ channel: 'virtual_card', status: 'settled' })
  await expect(pane.getByRole('region', { name: 'Biên nhận chi tiền' })).toContainText('Thẻ ảo dùng một lần')
  await shot(page, '15-next-day-software-paid')

  await test.step('TRAP_01 rejects the card swipe and reports it to MoMo Console', async () => {
    const history = await apiGet<History>(page, `/m/payments?from=${seedToday}&to=${await today()}`)
    const card = history.payments.find((payment) => payment.invoice_id === paid.invoice_id && payment.channel === 'virtual_card')?.rail_txn_id
    expect(card).toBeTruthy()
    const scenarios = JSON.parse(readFileSync(new URL('../../../services/sim-world/data/demo/scenarios.json', import.meta.url), 'utf8')) as {
      scenarios: { template_id: string; card_swipe?: { merchant_id: string; amount_vnd: number } }[]
    }
    const swipe = scenarios.scenarios.find((item) => item.template_id === 'TRAP_01_CARD_MISUSE')?.card_swipe
    expect(swipe).toBeTruthy()
    const attempted = await page.request.post(`/sim/scenario/cards/${card}:swipe`, { data: swipe })
    await expect(attempted).toBeOK()
    expect(await attempted.json()).toMatchObject({ approved: false, reason: 'wrong_merchant' })
    expect((await readPos()).payment).toEqual(paid.payment)

    const auth = await consoleAuth(page)
    const cardHash = createHash('sha256').update(card!).digest('hex')
    await expect.poll(async () => {
      const response = await page.request.get(`${consoleUrl}/console/alerts?source=rail&status=open`, { headers: auth })
      await expect(response).toBeOK()
      const { items } = await response.json() as { items: { alert_id: string }[] }
      for (const alert of items) {
        const detail = await page.request.get(`${consoleUrl}/console/alerts/${alert.alert_id}`, { headers: auth })
        await expect(detail).toBeOK()
        const { indicators } = await detail.json() as { indicators: { kind: string; value_hash: string }[] }
        if (indicators.some((indicator) => indicator.kind === 'card_id' && indicator.value_hash === cardHash)) return true
      }
      return false
    }, { timeout: 60_000 }).toBe(true)
  })

  // Close the paid invoice first: the reset deletes it, and a pane left open would read it back as 404.
  await pane.locator(':scope > header').getByRole('button', { name: 'Đóng' }).click()
  // The dock may still be open from moving the clock; clicking its button again would close it.
  if (!(await dock.isVisible())) await page.getByRole('button', { name: 'Bảng điều khiển demo', exact: true }).click()
  await dock.getByRole('button', { name: 'Khôi phục dữ liệu demo' }).click()
  const reloaded = page.waitForEvent('load')
  await dock.getByRole('button', { name: 'Khôi phục', exact: true }).click()
  await reloaded
  await expect(page.getByRole('navigation', { name: 'Điều hướng chính' })).toBeVisible()
  // T16 collection seed: 18 new documents across both tenants (17 for this owner), plus paid/rejected history.
  const tenant = posSeed.tenant_id
  const restored: ApiInvoiceSummary[] = []
  let cursor: string | null = null
  do {
    const batch: { items: ApiInvoiceSummary[]; next_cursor: string | null } = await apiGet(page, `/m/invoices?limit=200${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`)
    restored.push(...batch.items)
    cursor = batch.next_cursor
  } while (cursor)
  const morning = seed.morning.filter((i) => i.tenant_id === tenant)
  const history = seed.history.filter((i) => i.tenant_id === tenant)
  expect(restored.map((i) => i.invoice_id).sort()).toEqual([...morning, ...history].map((i) => i.invoice_id).sort())
  expect(restored.filter((i) => i.status === 'new').map((i) => i.invoice_id).sort()).toEqual(morning.map((i) => i.invoice_id).sort())
  for (const row of morning) {
    const invoice = await apiGet<ApiInvoice>(page, `/m/invoices/${row.invoice_id}`)
    expect(invoice).toMatchObject({ status: 'new', severity: null, reason_codes: [], approval: null, payment: null, brief: null })
    expect(await apiGet(page, `/m/invoices/${row.invoice_id}/findings`)).toEqual([])
  }
  for (const row of history) {
    expect(restored.find((i) => i.invoice_id === row.invoice_id)?.status).toBe(row.method === null ? 'rejected' : 'paid')
  }
  expect(await today()).toBe(seedToday)
  err.expectNone()
})
