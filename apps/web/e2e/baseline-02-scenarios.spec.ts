import { expect, test } from '@playwright/test'
import type { ApiNotification } from '../src/api/notifications'
import { STATUS_LABEL } from '../src/labels'
import { apiGet, openInvoice, railPanel, shot, signIn, watchErrors } from './baseline-helpers'

// Reads stay live; every business write is fulfilled locally or rejected before reaching the server.
test.beforeEach(async ({ page }) => {
  await page.route('**/m/**', (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (['GET','HEAD','OPTIONS'].includes(request.method()) || path === '/m/auth/session' || path === '/m/step-up-previews') return route.continue()
    if (/^\/m\/notifications\/[^/]+:read$/.test(path)) return route.fulfill({status:204})
    return route.fulfill({status:409,json:{code:'UNEXPECTED_WRITE'}})
  })
})

test.use({ video: 'on' })
test.describe.configure({ timeout: 120_000 })

// Invoice read path (wiring step 2): every invoice the merchant API lists shows the colour, status and amount the API gives.
// The data is whatever the live stack holds (seed plus agent runs), so the test reads the API itself rather than a fixed table.
type ApiSummary = { invoice_id: string; vendor_name: string | null; number: string; total_vnd: number | null; status: keyof typeof STATUS_LABEL; severity: 'green' | 'yellow' | 'red' | null }
const COLOUR = { green: 'Xanh', yellow: 'Vàng', red: 'Đỏ' } as const
const money = (n: number) => `${n.toLocaleString('vi-VN')}đ`

test('every invoice from the merchant API shows its colour, status and amount', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  const { items } = await apiGet<{ items: ApiSummary[] }>(page, '/m/invoices?limit=200')
  expect(items.length).toBeGreaterThan(0)
  for (const [n, i] of items.entries()) {
    const pane = await openInvoice(page, i.vendor_name ?? 'Người bán chưa có trong danh bạ', i.number, i.invoice_id)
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

// shortcut: vendor and purchasing panels still use the sandbox.
test.fixme('vendors and purchasing reflect the seeded week', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  const vendors = await railPanel(page, 'Nhà cung cấp')
  await expect(vendors).toContainText('Si-rô Hương Việt')
  await expect(vendors).toContainText('Chưa có TK')
  const po = await railPanel(page, 'Nhập hàng')
  await expect(po).toContainText('Chờ nhận hàng')
  await expect(po).toContainText('Đã nhận đủ')
  err.expectNone()
})

test('cash-flow rail collapses empty days and opens live seven-day detail', async ({ page }) => {
  await signIn(page)
  const data = await apiGet<import('../src/api/money').CashFlow>(page, '/m/cash-flow')
  const rail = await railPanel(page,'Dòng tiền')
  await expect(rail.getByRole('heading',{name:'Sắp đến hạn'})).toBeVisible()
  await expect(rail.getByText('Số dư ví',{exact:true}).locator('..')).toContainText(money(data.balance_vnd))
  await expect(rail.getByText('Phải trả trong 7 ngày',{exact:true}).locator('..')).toContainText(data.due.total_vnd === null ? '—' : money(data.due.total_vnd))
  for (const day of data.days) {
    const label = `${day.date.slice(8)}/${day.date.slice(5,7)}/${day.date.slice(0,4)}`
    await expect(rail.getByText(label,{exact:true})).toHaveCount(day.invoices.length ? 1 : 0)
    for (const invoice of day.invoices) await expect(rail.getByRole('button').filter({hasText:invoice.vendor_name}).filter({hasText:invoice.amount_vnd === null ? '—' : money(invoice.amount_vnd)}).first()).toBeVisible()
  }
  await rail.getByRole('button',{name:'Xem dòng tiền 7 ngày'}).click()
  const pane = page.locator('aside[aria-label="Dòng tiền"]:has(> header)')
  await expect(pane.getByText('Còn lại nếu trả hết',{exact:true}).locator('..')).toContainText(data.remaining_vnd === null ? '—' : money(data.remaining_vnd))
  await expect(pane.getByText('Bị chặn, chưa được trả',{exact:true}).locator('..')).toContainText(data.blocked.total_vnd === null ? '—' : money(data.blocked.total_vnd))
  for (const day of data.days.filter((d) => d.invoices.length === 0)) await expect(pane.getByRole('heading',{name:new RegExp(`Hạn trả ${day.date.slice(8)}/${day.date.slice(5,7)}`)})).toHaveCount(0)
})
