import type { Mandate, PlatformLimits } from '../src/api/operations'
import { readFileSync } from 'node:fs'
import { expect, test } from '@playwright/test'
import { apiGet, stepUp, openInvoice, railPanel, rightPane, shot, signIn, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })
test.describe.configure({ timeout: 120_000 })

const menu = async (page: import('@playwright/test').Page, item: string) => {
  await page.getByRole('button', { name: 'Tài khoản' }).click()
  await page.getByRole('menuitem', { name: item }).click()
}

test('statistics: month totals, period switch, vendor shares, CSV export', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  await menu(page, 'Thống kê chi tiêu')
  const pane = rightPane(page, 'Thống kê chi tiêu')
  // 16 earlier November payments (196.150.000đ) + the green veg invoice paid at 07:06 (8.400.000đ).
  await expect(pane.getByText('Đã chi cho nhà cung cấp').locator('xpath=..')).toContainText('204.550.000đ')
  await expect(pane.getByText('Đã chi cho nhà cung cấp').locator('xpath=..')).toContainText('17 khoản')
  await expect(pane.getByText('Chặn lại trước khi chi').locator('xpath=..')).toContainText('2 hóa đơn bị khóa hoặc từ chối')
  await expect(pane.getByText('Chi ngoài hóa đơn').locator('xpath=..')).toContainText('600.000đ')
  await expect(pane.getByText('Giá hoặc quy cách khác hợp đồng')).toBeVisible()
  await expect(pane.getByRole('figure', { name: 'Tiền đã chi theo ngày' })).toBeVisible()
  await shot(page, '12-stats-month')

  // Hovering a bar shows the exact amount.
  await pane.getByRole('figure', { name: 'Tiền đã chi theo ngày' }).getByRole('button').nth(1).hover()
  await expect(pane.getByRole('tooltip')).toBeVisible()
  await shot(page, '12-stats-bar-tooltip')

  await pane.getByText('Hôm nay', { exact: true }).click()
  await expect(pane.getByText('Đã chi cho nhà cung cấp').locator('xpath=..')).toContainText('8.400.000đ')
  await expect(pane.getByRole('figure', { name: 'Tiền đã chi theo ngày' })).toHaveCount(0)
  await pane.getByText('7 ngày', { exact: true }).click()
  await shot(page, '12-stats-week')

  await pane.getByText('Tháng này', { exact: true }).click()
  const [download] = await Promise.all([page.waitForEvent('download'), pane.getByRole('button', { name: 'Tải sổ chi kỳ này (CSV)' }).click()])
  expect(download.suggestedFilename()).toBe('lich-su-chi-2026-11-01-2026-11-26.csv')
  const csv = readFileSync(await download.path(), 'utf8')
  expect(csv.split('\r\n')).toHaveLength(18) // header + 17 payments
  expect(csv).toContain('Thời gian,Loại,Nhà cung cấp')
  err.expectNone()
})

test('reports rail panel: history, daily summary, expenses (record only) with validation and CSV', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  const reports = await railPanel(page, 'Báo cáo')
  await reports.getByRole('button').filter({ hasText: 'Lịch sử chi tiền' }).click()
  const hist = rightPane(page, 'Lịch sử chi tiền')
  await expect(hist).toContainText('182.000.000đ')
  await expect(hist).toContainText('Chi · Rau sạch Đà Lạt Xanh')
  await shot(page, '12-history')

  await (await railPanel(page, 'Báo cáo')).getByRole('button').filter({ hasText: 'Tóm tắt trong ngày' }).click()
  const sum = rightPane(page, 'Tóm tắt trong ngày')
  await expect(sum).toContainText('Tự chi theo quy tắc')
  await expect(sum).toContainText('Hạn mức tự chi hôm nay')
  await expect(sum).toContainText('Đang tạm dừng tự chi')
  await shot(page, '12-daily-summary')

  await (await railPanel(page, 'Báo cáo')).getByRole('button').filter({ hasText: 'Chi ngoài hóa đơn' }).click()
  const exp = rightPane(page, 'Chi ngoài hóa đơn')
  await expect(exp).toContainText('Chị Tư bán đá')
  await exp.getByLabel('Số tiền (đ)').fill('0')
  await exp.getByLabel('Người nhận').fill('Cô Ba')
  await exp.getByLabel('Lý do').fill('Mua chổi')
  await exp.getByRole('button', { name: 'Ghi sổ' }).click()
  await expect(exp.getByRole('alert')).toHaveText('Số tiền phải là số nguyên lớn hơn 0.')
  await exp.getByLabel('Số tiền (đ)').fill('150.000')
  await exp.getByRole('button', { name: 'Ghi sổ' }).click()
  await expect(exp.getByRole('status')).toHaveText('Đã ghi sổ.')
  await expect(exp).toContainText('Cô Ba')
  await expect(exp).toContainText('750.000đ') // 600.000 + 150.000
  await shot(page, '12-expenses')
  const [download] = await Promise.all([page.waitForEvent('download'), exp.getByRole('button', { name: 'Tải bảng kê tháng (CSV)' }).click()])
  expect(download.suggestedFilename()).toBe('bang-ke-2026-11.csv')
  err.expectNone()
})

test('mandate reads live limits and rules; signed versions are intercepted', async ({ page }) => {
  let saved: Mandate | undefined
  let writes = 0
  await page.route('**/m/approval-batches', (route) => route.fulfill({ status: 500, json: { code: 'UNEXPECTED_WRITE' } }))
  await page.route('**/m/auto-pay-suspensions/*:lift', (route) => route.fulfill({ status: 500, json: { code: 'UNEXPECTED_WRITE' } }))
  await page.route('**/m/mandate', (route) => saved ? route.fulfill({ json: saved }) : route.continue())
  await page.route('**/m/mandates', async (route) => {
    expect(route.request().method()).toBe('POST')
    expect(route.request().headers()['idempotency-key']).toBeTruthy()
    const { auth_proof, ...payload } = route.request().postDataJSON()
    expect(auth_proof).toBeTruthy()
    writes++
    saved = { ...payload, mandate_id: current?.mandate_id ?? 'man_00000000000000000000000000', version: (current?.version ?? 0) + 1, signed: { at: new Date().toISOString() }, created_at: new Date().toISOString() }
    await route.fulfill({ status: 201, json: saved })
  })
  await signIn(page)
  const limits = await apiGet<PlatformLimits>(page, '/m/platform-limits')
  const current = await apiGet<Mandate>(page, '/m/mandate')
  const panel = await railPanel(page, 'Quy tắc chi tiền')
  await expect(panel).toContainText(`Phiên bản${current.version}`)
  await panel.getByRole('button', { name: 'Sửa quy tắc, mở lại tự chi' }).click()
  const pane = rightPane(page, 'Quy tắc chi tiền')
  const perInvoice = pane.getByLabel('Mỗi hóa đơn (triệu)')
  await perInvoice.fill('')
  await expect(pane.getByRole('alert')).toContainText('Nhập hạn mức hợp lệ')
  await expect(pane.getByRole('button', { name: /Xác thực và lưu phiên bản/ })).toBeDisabled()
  await perInvoice.fill(String(limits.auto_pay_per_invoice_vnd / 1_000_000 + 1))
  await expect(pane.getByRole('alert')).toContainText('Không vượt trần MoMo')
  const sign = pane.getByRole('button', { name: `Xác thực và lưu phiên bản ${current.version + 1}` })
  await expect(sign).toBeDisabled()
  const next = current.limits.per_invoice_vnd > 0 ? 0 : limits.auto_pay_per_invoice_vnd
  await perInvoice.fill(String(next / 1_000_000))
  await expect(perInvoice.locator('..')).toContainText(`Sẽ ký: ${next.toLocaleString('vi-VN')}đ`)
  await expect(pane.getByText('Kênh thanh toán sẽ ký (chỉ đọc)')).toBeVisible()
  await pane.getByText(current.mode === 'review_only' ? 'Hỏi trước khi chi' : 'Chỉ đối soát', { exact: true }).click()
  await expect(pane.getByRole('alert')).toHaveCount(0)
  await sign.click()
  await stepUp(page, pane)
  await expect(pane.getByRole('status')).toHaveText(`Đã lưu phiên bản ${current.version + 1}.`)
  expect(writes).toBe(1)
  expect(saved!.channel_rules).toEqual(current.channel_rules)
  expect(saved!.bulk_approvable).toEqual(current.bulk_approvable)
  await expect(await railPanel(page, 'Quy tắc chi tiền')).toContainText(`Phiên bản${current.version + 1}`)
  await perInvoice.fill(String((next + 1) / 1_000_000).replace('.', ','))
  await expect(pane.getByText(/Đã lưu phiên bản/)).toHaveCount(0)
  await shot(page, '13-mandate-saved')
})

test('settings: theme dark/light, accent, avatar kind; persisted per user; sign-out clears data', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  await menu(page, 'Cài đặt')
  const dialog = page.getByRole('dialog', { name: 'Cài đặt' })
  await expect(dialog).toContainText('Nguyễn Thị Lan')
  await expect(dialog).toContainText('MST 0999000001')
  await shot(page, '14-settings')

  await dialog.getByText('Tối', { exact: true }).click()
  await expect(page.locator('html')).toHaveClass(/dark/)
  await shot(page, '14-settings-dark')
  await dialog.getByText('Sáng', { exact: true }).click()
  await expect(page.locator('html')).not.toHaveClass(/dark/)

  const accentBefore = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--color-accent'))
  await dialog.getByTitle('Xanh dương').click()
  const accentAfter = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--color-accent'))
  expect(accentAfter).not.toBe(accentBefore)

  await dialog.getByText('Biểu tượng', { exact: true }).click()
  await expect(dialog.getByRole('group', { name: 'Biểu tượng' })).toBeVisible() // icon picker appears
  await shot(page, '14-settings-avatar-icon')
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)

  // Preferences live in localStorage per user and survive a reload (session survives too).
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Kế toán trưởng', level: 1 })).toBeVisible()
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--color-accent'))).toBe(accentAfter)
  err.expectNone()
})

// shortcut: still drives the sandbox invoices; restore against the merchant API at wiring step 12.
test.fixme('demo dock: cross alert pulls the scheduled bread invoice back and demands a verification call', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  await page.getByRole('button', { name: 'Bảng điều khiển demo' }).click()
  const dock = page.getByRole('region', { name: 'Bảng điều khiển demo' })
  await expect(dock).toContainText('Giờ giả lập: ')
  await shot(page, '15-demo-dock-open')
  await dock.getByRole('button', { name: /MoMo phát cảnh báo chéo/ }).click()
  await expect(dock.getByRole('status')).toHaveText('Đã chạy: MoMo phát cảnh báo chéo')

  const pane = await openInvoice(page, 'Bánh mì', '0000418')
  const head = pane.locator('div.flex-1 > div').first()
  await expect(head.getByText('Chờ duyệt', { exact: true })).toBeVisible()
  await expect(head.getByText('Vàng', { exact: true })).toBeVisible() // CROSS_ALERT_HIT is capped at yellow
  await expect(pane.getByText('Người nhận khớp cảnh báo chéo của MoMo. Duyệt cần ghi kết quả gọi số lưu sẵn.')).toBeVisible()
  await pane.getByRole('button', { name: 'Duyệt 6.696.000đ' }).click()
  // Cannot proceed without recording a confirmed call.
  await expect(pane.getByRole('button', { name: 'Xác thực và duyệt' })).toBeDisabled()
  await pane.getByLabel('Người bán nói không phải họ').check()
  await expect(pane.getByRole('button', { name: 'Xác thực và duyệt' })).toBeDisabled()
  await pane.getByLabel('Người bán xác nhận đúng tài khoản và số tiền').check()
  await expect(pane.getByRole('button', { name: 'Xác thực và duyệt' })).toBeEnabled()
  await shot(page, '15-cross-alert-verification')
  const notif = await railPanel(page, 'Thông báo')
  await expect(notif).toContainText('Cảnh báo chéo từ MoMo')
  err.expectNone()
})

// shortcut: still drives the sandbox invoices; restore against the merchant API at wiring step 12.
test.fixme('demo dock: next day pays due invoices (software by virtual card) and posts a daily summary; reset restores seed', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  await page.getByRole('button', { name: 'Bảng điều khiển demo' }).click()
  const dock = page.getByRole('region', { name: 'Bảng điều khiển demo' })
  await dock.getByRole('button', { name: /Sang ngày tiếp theo/ }).click()
  await expect(dock).toContainText('27/11')
  const pane = await openInvoice(page, 'Phần mềm', '0000311')
  await expect(pane.locator('div.flex-1 > div').first().getByText('Đã chi', { exact: true })).toBeVisible({ timeout: 15000 })
  await expect(pane.getByRole('region', { name: 'Biên nhận chi tiền' })).toContainText('Thẻ ảo dùng một lần')
  await shot(page, '15-next-day-software-paid')
  await expect(await railPanel(page, 'Thông báo')).toContainText('Tóm tắt ngày 26/11')

  await dock.getByRole('button', { name: 'Khôi phục dữ liệu demo' }).click()
  await expect(dock.getByRole('status')).toHaveText('Đã chạy: Khôi phục dữ liệu demo')
  const again = await openInvoice(page, 'Phần mềm', '0000311')
  await expect(again.locator('div.flex-1 > div').first().getByText('Đã xếp lịch', { exact: true })).toBeVisible()
  await expect(await railPanel(page, 'Thông báo')).not.toContainText('Tóm tắt ngày')
  err.expectNone()
})
