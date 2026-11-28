import { expect, test } from '@playwright/test'
import { STATUS_LABEL } from '../src/labels'
import { apiGet, openInvoice, railPanel, rightPane, shot, signIn, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })
test.describe.configure({ timeout: 120_000 })

// Invoice read path (wiring step 2): every invoice the merchant API lists shows the colour, status and amount the API gives.
// The data is whatever the live stack holds (seed plus agent runs), so the test reads the API itself rather than a fixed table.
type ApiSummary = { vendor_name: string | null; number: string; total_vnd: number | null; status: keyof typeof STATUS_LABEL; severity: 'green' | 'yellow' | 'red' | null }
const COLOUR = { green: 'Xanh', yellow: 'Vàng', red: 'Đỏ' } as const
const money = (n: number) => `${n.toLocaleString('vi-VN')}đ`

test('every invoice from the merchant API shows its colour, status and amount', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  const { items } = await apiGet<{ items: ApiSummary[] }>(page, '/m/invoices?limit=200')
  expect(items.length).toBeGreaterThan(0)
  for (const [n, i] of items.entries()) {
    const pane = await openInvoice(page, i.vendor_name ?? 'Người bán chưa có trong danh bạ', i.number)
    const head = pane.locator('div.flex-1 > div').first() // colour pill, status, vendor, amount block
    if (i.severity) await expect(head.getByText(COLOUR[i.severity], { exact: true })).toBeVisible()
    await expect(head.getByText(STATUS_LABEL[i.status], { exact: true })).toBeVisible()
    if (i.total_vnd !== null) await expect(head.getByText(money(i.total_vnd), { exact: true })).toBeVisible()
    await expect(pane).toContainText('Hóa đơn gốc')
    await page.waitForTimeout(300) // let the pane slide-in settle for the screenshot
    await shot(page, `03-invoice-${n}`)
  }
  err.expectNone()
})

// shortcut: badges, queue groups and cash flow still read the sandbox; rewrite against the API at wiring step 3.
test.fixme('sidebar badges, queue groups and cash-flow reflect the seeded week', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  const nav = page.getByRole('navigation', { name: 'Điều hướng chính' })
  // 7 invoices wait in the queue (2 red, 4 yellow, 1 clean); 1 unread notification (milk account change).
  await expect(nav.getByRole('button', { name: 'Hàng chờ duyệt' })).toContainText('7')
  await expect(nav.getByRole('button', { name: 'Thông báo' })).toContainText('1')

  const queue = await railPanel(page, 'Hàng chờ duyệt')
  for (const t of ['Bị khóa: cần gỡ nguyên nhân', 'Cần bạn xem', 'Sạch, chờ bạn duyệt']) await expect(queue).toContainText(t)
  await shot(page, '04-rail-queue-panel')

  const cash = await railPanel(page, 'Dòng tiền')
  await expect(cash).toContainText('182.000.000đ')
  await expect(cash).toContainText('90,6 tr')
  await expect(cash).toContainText('91,4 tr')
  await shot(page, '04-rail-cashflow-panel')
  await cash.getByRole('button', { name: 'Xem dòng tiền 7 ngày' }).click()
  const pane = rightPane(page, 'Dòng tiền 7 ngày tới')
  await expect(pane).toContainText('Trong đó 41.904.000đ đang bị khóa')
  await shot(page, '04-cashflow-pane')

  const vendors = await railPanel(page, 'Nhà cung cấp')
  await expect(vendors).toContainText('Si-rô Hương Việt')
  await expect(vendors).toContainText('Chưa có TK')
  const notif = await railPanel(page, 'Thông báo')
  await expect(notif).toContainText('Cần xác minh đổi tài khoản')
  await shot(page, '04-rail-notifications')
  const po = await railPanel(page, 'Nhập hàng')
  await expect(po).toContainText('Chờ nhận hàng')
  await expect(po).toContainText('Đã nhận đủ')
  err.expectNone()
})
