import { expect, test } from '@playwright/test'
import type { ApiNotification } from '../src/api/notifications'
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

test('the sidebar queue badge and groups show invoices from the merchant API', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  const invoices: ApiSummary[] = []
  let cursor: string | null = null
  do {
    const response: { items: ApiSummary[]; next_cursor: string | null } = await apiGet(page, `/m/invoices?limit=200${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`)
    invoices.push(...response.items)
    cursor = response.next_cursor
  } while (cursor)
  const pending = invoices.filter((i) => i.status === 'pending_approval' || i.status === 'blocked')
  const nav = page.getByRole('navigation', { name: 'Điều hướng chính' })
  await expect(nav.getByRole('button', { name: 'Hàng chờ duyệt' })).toHaveText(pending.length ? String(pending.length) : '')

  const queue = await railPanel(page, 'Hàng chờ duyệt')
  const groups = { red: 'Bị khóa: cần gỡ nguyên nhân', yellow: 'Cần bạn xem', green: 'Sạch, chờ bạn duyệt' } as const
  await expect(queue.getByRole('listitem')).toHaveCount(pending.length)
  for (const invoice of pending) {
    expect(invoice.severity).not.toBeNull()
    const group = queue.locator('section').filter({ has: page.getByRole('heading', { name: groups[invoice.severity!], exact: true }) })
    const vendor = invoice.vendor_name ?? 'Người bán chưa có trong danh bạ'
    const amount = invoice.total_vnd === null ? '—' : money(invoice.total_vnd)
    const row = group.getByRole('listitem')
      .filter({ has: page.getByText(vendor, { exact: true }) })
      .filter({ has: page.getByText(amount, { exact: true }) })
    await expect(row.first()).toBeVisible()
  }
  await shot(page, '04-rail-queue-panel')
  err.expectNone()
})

test('the sidebar badge and panel show notifications from the merchant API', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  const { items: unread } = await apiGet<{ items: ApiNotification[] }>(page, '/m/notifications?unread=true&limit=200')
  const count = unread.filter((n) => n.read_at === null).length
  const nav = page.getByRole('navigation', { name: 'Điều hướng chính' })
  await expect(nav.getByRole('button', { name: 'Thông báo' })).toHaveText(count ? String(count) : '')

  const { items } = await apiGet<{ items: ApiNotification[] }>(page, '/m/notifications?limit=200')
  const notifications = await railPanel(page, 'Thông báo')
  for (const { title } of items) {
    await expect(notifications.getByText(title, { exact: true }).first()).toBeVisible()
  }
  await shot(page, '04-rail-notifications')
  err.expectNone()
})

// shortcut: cash flow, vendors and purchasing read the sandbox until wiring steps 11, 7 and 8, respectively.
test.fixme('cash flow, vendors and purchasing reflect the seeded week', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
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
  const po = await railPanel(page, 'Nhập hàng')
  await expect(po).toContainText('Chờ nhận hàng')
  await expect(po).toContainText('Đã nhận đủ')
  err.expectNone()
})
