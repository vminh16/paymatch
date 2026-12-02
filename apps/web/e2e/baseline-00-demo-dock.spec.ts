import { readFileSync } from 'node:fs'
import { expect, test } from '@playwright/test'
import type { ApiInvoice, ApiInvoiceSummary } from '../src/api/invoices'
import { apiGet, openInvoice, scenario, shot, signIn, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })

// Start on the fresh seed before another T18 command analyses POS under a different mandate.
// This test advances the clock and restores the full seed before the rest of the serial suite.
test('demo dock: next day pays due invoices (software by virtual card); reset restores seed', async ({ page }) => {
  test.setTimeout(900_000)
  const err = watchErrors(page)
  await signIn(page)
  const today = async () => (await apiGet<{ today: string }>(page, '/m/business-clock')).today
  const seedToday = await today()
  const [found] = await scenario(page, 'BRD_05_POS_SOFTWARE_12M')
  expect(found.severity, `BRD_05 analysis: ${found.status} (${found.reason_codes.join(', ')})`).toBe('green')
  // The mandate first marks it auto-pay eligible, then schedules it for its due date.
  let invoice: ApiInvoice = await apiGet<ApiInvoice>(page, `/m/invoices/${found.invoice_id}`)
  await expect.poll(async () => {
    invoice = await apiGet<ApiInvoice>(page, `/m/invoices/${found.invoice_id}`)
    return { status: invoice.status, severity: invoice.severity, reason_codes: invoice.reason_codes }
  }, { timeout: 120_000, message: 'BRD_05 is green and scheduled for virtual-card payment' })
    .toMatchObject({ status: 'scheduled', severity: 'green' })
  expect(invoice.approval).toMatchObject({ method: 'mandate', channel: 'virtual_card' })
  expect(invoice.scheduled_for, 'the scheduled card payment falls after the seeded business date').toBeTruthy()
  expect(invoice.scheduled_for! > seedToday).toBe(true)
  await page.getByRole('button', { name: 'Bảng điều khiển demo', exact: true }).click()
  const dock = page.getByRole('region', { name: 'Bảng điều khiển demo' })
  for (let day = 0; day < 10 && (await today()) < invoice.scheduled_for!; day++) {
    const before = await today()
    await dock.getByRole('button', { name: 'Sang ngày tiếp theo' }).click()
    await expect.poll(today).not.toBe(before)
  }
  expect(await today()).toBe(invoice.scheduled_for)
  await expect(dock).toContainText(`Giờ nghiệp vụ: `)
  const pane = await openInvoice(page, invoice.vendor_name!, invoice.number, invoice.invoice_id)
  await expect(pane.locator('div.flex-1 > div').first().getByText('Đã chi', { exact: true })).toBeVisible({ timeout: 180_000 })
  await expect(pane.getByRole('region', { name: 'Biên nhận chi tiền' })).toContainText('Thẻ ảo dùng một lần')
  await shot(page, '15-next-day-software-paid')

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
  const seed = JSON.parse(readFileSync(new URL('../../../services/sim-world/data/demo/living_demo.json', import.meta.url), 'utf8')) as {
    morning: { tenant_id: string; template_id: string | null; invoice_id: string }[]
    history: { tenant_id: string; invoice_id: string; method: string | null }[]
  }
  const tenant = seed.morning.find((i) => i.template_id === 'BRD_05_POS_SOFTWARE_12M')!.tenant_id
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
