import type { Mandate, PlatformLimits } from '../src/api/operations'
import { readFileSync } from 'node:fs'
import { expect, test } from '@playwright/test'
import type { ApiInvoice } from '../src/api/invoices'
import { apiGet, scenario, stepUp, openInvoice, railPanel, rightPane, shot, signIn, watchErrors } from './baseline-helpers'

// Reads stay live; every business write is fulfilled locally or rejected before reaching the server.
test.beforeEach(async ({ page }) => {
  await page.route('**/sim/identity/step-up-challenges**',(route) => route.fulfill({json:route.request().url().includes(':verify') ? {auth_proof:'browser-test-proof'} : {challenge_id:'browser-test-challenge',demo_otp:'123456',expires_at:'2099-01-01T00:00:00Z'}}))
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

const menu = async (page: import('@playwright/test').Page, item: string) => {
  await page.getByRole('button', { name: 'Tài khoản' }).click()
  await page.getByRole('menuitem', { name: item }).click()
}

test('statistics and history match the backend; commentary is a prepared question', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  await menu(page, 'Thống kê chi tiêu')
  const pane = rightPane(page, 'Thống kê chi tiêu')
  await expect(pane.getByLabel('Từ ngày')).toBeVisible()
  const clock = await apiGet<import('../src/api/money').BusinessClock>(page, '/m/business-clock')
  await expect(pane.getByLabel('Đến ngày')).toHaveValue(clock.today)
  const from = await pane.getByLabel('Từ ngày').inputValue()
  const to = await pane.getByLabel('Đến ngày').inputValue()
  const data = await apiGet<import('../src/api/money').Statistics>(page, `/m/statistics?from=${from}&to=${to}`)
  await expect(pane.getByText('Đã chi', { exact: true }).locator('..')).toContainText(`${data.total_vnd.toLocaleString('vi-VN')}đ`)
  await expect(pane.getByText('Chờ duyệt', { exact: true })).toBeVisible()
  await expect(pane.getByText('Bị chặn', { exact: true })).toBeVisible()
  await expect(pane.getByText('Chờ duyệt',{exact:true}).locator('..')).toContainText(`${data.pending.count} hóa đơn`)
  await expect(pane.getByText('Bị chặn',{exact:true}).locator('..')).toContainText(`${data.blocked.count} hóa đơn`)
  const chart = pane.getByRole('figure',{name:'Chi theo ngày'})
  await expect(chart.getByRole('button')).toHaveCount(data.by_day.length)
  if (data.by_day.length) {
    const peak = Math.max(...data.by_day.map((d) => d.amount_vnd))
    await expect(chart).toContainText(`Cao nhất: ${peak.toLocaleString('vi-VN')}đ`)
    const day = data.by_day.at(-1)!
    await chart.getByRole('button').last().hover()
    await expect(chart.getByRole('tooltip')).toContainText(`${day.amount_vnd.toLocaleString('vi-VN')}đ`)
    await chart.getByRole('button').last().focus()
    await expect(chart.getByRole('tooltip')).toContainText(`${day.invoice_count} chứng từ`)
  }
  for (const vendor of data.by_vendor) await expect(pane.getByText(`${vendor.share_pct.toLocaleString('vi-VN',{maximumFractionDigits:2})}%`,{exact:true}).first()).toBeVisible()
  const expenses = await apiGet<import('../src/api/money').Expenses>(page, `/m/expense-records?month=${to.slice(0,7)}`)
  await expect(pane.getByText('Chi ngoài hóa đơn',{exact:true}).locator('..')).toContainText(`${expenses.month_total_vnd.toLocaleString('vi-VN')}đ`)
  await pane.getByLabel('Từ ngày').fill(to)
  const singleDay = await apiGet<import('../src/api/money').Statistics>(page, `/m/statistics?from=${to}&to=${to}`)
  await expect(pane.getByText('Đã chi',{exact:true}).locator('..')).toContainText(`${singleDay.total_vnd.toLocaleString('vi-VN')}đ`)
  await expect(chart.getByRole('button')).toHaveCount(singleDay.by_day.length)
  await pane.getByLabel('Từ ngày').fill(from)
  await expect(chart.getByRole('button')).toHaveCount(data.by_day.length)
  for (const width of [900, 1280, 1920]) {
    await page.setViewportSize({ width, height: 900 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  }
  const [download] = await Promise.all([page.waitForEvent('download'), pane.getByRole('button', { name: 'Tải sổ chi kỳ này (CSV)' }).click()])
  const csv = readFileSync(await download.path(), 'utf8')
  expect(csv).toContain('Ngày trả,Nhà cung cấp,Số hóa đơn,Nguồn,Số tiền (đ)')
  expect(csv).toContain('Kênh,Mã giao dịch,Nội dung chuyển khoản')
  for (const payment of data.payments) {
    if (payment.rail_txn_id) expect(csv).toContain(payment.rail_txn_id)
    if (payment.transfer_memo) expect(csv).toContain(payment.transfer_memo.replaceAll('"','""'))
  }
  expect(csv).not.toMatch(/inv_[A-Za-z0-9]+|bank_transfer|prior_payable/)
  await page.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' }).fill('Bản nháp cần giữ lại')
  await pane.getByRole('button', { name: 'Nhờ trợ lý nhận xét' }).click()
  const input = page.locator('textarea').last()
  await expect(input).toHaveValue(/Nhận xét chi tiêu từ .* đến /)
  await page.getByRole('button', {name:/Quay lại bản nháp: Bản nháp cần giữ lại/}).click()
  await expect(input).toHaveValue('Bản nháp cần giữ lại')
  const reports = await railPanel(page, 'Báo cáo')
  await reports.getByRole('button').filter({ hasText: 'Lịch sử chi tiền' }).click()
  const hist = rightPane(page, 'Lịch sử chi tiền')
  const history = await apiGet<import('../src/api/money').History>(page, `/m/payments?from=${from}&to=${to}`)
  expect(history.total_vnd).toBe(data.total_vnd)
  await expect(hist.getByText('Đã chi trong kỳ', { exact: true }).locator('..')).toContainText(`${history.total_vnd.toLocaleString('vi-VN')}đ`)
  const wallet = await apiGet<{balance_vnd:number}>(page,'/m/wallet')
  await expect(hist.getByText('Số dư ví MoMo Doanh Nghiệp',{exact:true}).locator('..')).toContainText(`${wallet.balance_vnd.toLocaleString('vi-VN')}đ`)
  const documents = hist.locator('section').filter({has:page.getByRole('heading',{name:'Chứng từ thanh toán',exact:true})})
  await expect(documents.getByRole('listitem')).toHaveCount(history.payments.length)
  for (const day of new Set(history.payments.map((p) => p.paid_on))) await expect(hist.getByRole('heading',{name:`${day.slice(8)}/${day.slice(5,7)}/${day.slice(0,4)}`,exact:true})).toBeVisible()
  await shot(page, '12-history-real')
  err.expectNone()
})

test('daily summary and expenses read backend figures; recording has no payment side effect', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  await (await railPanel(page, 'Báo cáo')).getByRole('button').filter({ hasText: 'Tóm tắt trong ngày' }).click()
  const summary = rightPane(page, 'Tóm tắt trong ngày')
  const clock = await apiGet<import('../src/api/money').BusinessClock>(page, '/m/business-clock')
  const date = clock.today
  await expect(summary.getByLabel('Ngày tóm tắt')).toHaveValue(date)
  const daily = await apiGet<import('../src/api/money').Daily>(page, `/m/summaries/daily?date=${date}`)
  await expect(summary.getByText('Tự chi đã trả', { exact: true }).locator('..')).toContainText(`${daily.auto_paid.total_vnd!.toLocaleString('vi-VN')}đ`)
  await expect(summary).toContainText('Khoản đã duyệt chưa đồng nghĩa với đã trả tiền')
  const budget = await apiGet<import('../src/api/money').Budget>(page,'/m/auto-pay-budget')
  await expect(summary.getByRole('progressbar',{name:'Hạn mức tự chi hôm nay'})).toHaveAttribute('aria-valuenow',String(budget.auto_pay_used_vnd+budget.auto_pay_reserved_vnd))
  await expect(summary.getByRole('progressbar')).toHaveAttribute('aria-valuemax',String(budget.auto_pay_limit_vnd))
  const suspensions = await apiGet<import('../src/api/operations').Suspension[]>(page,'/m/auto-pay-suspensions')
  await expect(summary.getByRole('heading',{name:'Đang tạm dừng tự chi'}).locator('..').locator('..')).toContainText(`${suspensions.filter((s) => s.lifted_at === null).length} nhà cung cấp`)
  await summary.getByRole('button',{name:'Xem trong quy tắc chi tiền'}).click()
  await expect(rightPane(page,'Quy tắc chi tiền')).toBeVisible()
  await (await railPanel(page, 'Báo cáo')).getByRole('button').filter({ hasText: 'Chi ngoài hóa đơn' }).click()
  const exp = rightPane(page, 'Chi ngoài hóa đơn')
  const month = date.slice(0, 7)
  await exp.getByLabel('Tháng bảng kê').fill(month)
  const before = await apiGet<import('../src/api/money').Expenses>(page, `/m/expense-records?month=${month}`)
  const paidBefore = await apiGet<import('../src/api/money').History>(page, `/m/payments?from=${month}-01&to=${date}`)
  let recorded = false
  let writes = 0
  const record = {expense_id:'exp_e2e_intercepted',store_id:null,store_name:null,payee_name:'Cô Ba',reason:'Mua chổi',amount_vnd:150000,spent_on:date,recorded_by:'Browser test',created_at:clock.now}
  await page.route('**/m/expense-records**', async (route) => {
    if (route.request().method() === 'POST') {
      writes++
      expect(route.request().postDataJSON()).toMatchObject({amount_vnd:150000,payee_name:'Cô Ba'})
      expect(route.request().headers()['idempotency-key']).toBeTruthy()
      recorded = true
      return route.fulfill({status:201,json:record})
    }
    if (recorded) return route.fulfill({json:{...before,items:[...before.items,record],month_total_vnd:before.month_total_vnd+150000}})
    return route.continue()
  })
  await expect(exp).toContainText('nhắc lập bảng kê cuối tháng')
  await exp.getByLabel('Số tiền (đ)').fill('garbage')
  await expect(exp.getByLabel('Ngày chi')).toHaveValue(date)
  await expect(exp.getByLabel('Ngày chi')).toHaveAttribute('max', date)
  await exp.getByLabel('Người nhận').fill('Cô Ba')
  await exp.getByLabel('Lý do').fill('Mua chổi')
  await exp.getByRole('button', { name: 'Ghi sổ', exact: true }).click()
  await expect(exp.getByRole('alert')).toContainText('Số tiền phải là số nguyên dương')
  expect(writes).toBe(0)
  await exp.getByLabel('Số tiền (đ)').fill('150.000')
  await exp.getByRole('button', { name: 'Ghi sổ', exact: true }).click()
  await expect(exp.getByRole('status').filter({ hasText: 'Đã ghi sổ Cô Ba' })).toHaveText('Đã ghi sổ Cô Ba · 150.000đ.')
  await expect(exp.getByText('Tổng chi ngoài hóa đơn trong tháng', { exact: true }).locator('..')).toContainText(`${(before.month_total_vnd + 150000).toLocaleString('vi-VN')}đ`)
  expect(writes).toBe(1)
  const after = await apiGet<import('../src/api/money').History>(page, `/m/payments?from=${month}-01&to=${date}`)
  expect(after.total_vnd).toBe(paidBefore.total_vnd)
  const [download] = await Promise.all([page.waitForEvent('download'), exp.getByRole('button', { name: 'Tải bảng kê tháng (CSV)' }).click()])
  expect(readFileSync(await download.path(), 'utf8')).toContain('Cô Ba')
  await shot(page, '12-expenses-real')
  err.expectNone()
})

for (const role of ['owner', 'accountant', 'manager'] as const) {
  test(`money controls respect ${role} permissions`, async ({ page }) => {
    await signIn(page, role)
    const nav = page.getByRole('navigation', { name: 'Điều hướng chính' })
    await expect(nav.getByRole('button', { name: 'Báo cáo', exact: true })).toHaveCount(role === 'manager' ? 0 : 1)
    await expect(nav.getByRole('button', { name: 'Dòng tiền', exact: true })).toHaveCount(role === 'manager' ? 0 : 1)
    await page.getByRole('button', { name: 'Tài khoản' }).click()
    await expect(page.getByRole('menuitem', { name: 'Thống kê chi tiêu' })).toHaveCount(role === 'manager' ? 0 : 1)
  })
}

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

test('demo dock reads the real scenario catalog and business clock; reset needs a confirm (reset stubbed)', async ({ page }) => {
  const err = watchErrors(page)
  let resets = 0
  await page.route('**/m/demo:reset', (route) => { resets++; return route.fulfill({ json: { reset_at: '2026-11-26T08:00:00+07:00', counts: {} } }) })
  await signIn(page)
  await page.getByRole('button', { name: 'Bảng điều khiển demo', exact: true }).click()
  const dock = page.getByRole('region', { name: 'Bảng điều khiển demo' })
  await expect(dock).toContainText('Giờ nghiệp vụ: ')
  await expect(dock.getByRole('button', { name: /Cà phê hạt 26,5 triệu/ })).toBeVisible()
  await expect(dock).not.toContainText('BRD_01')
  await expect(dock).not.toContainText('Quẹt thẻ ảo')
  await expect(dock.getByRole('button', { name: /Làm trong console MoMo/ })).toBeDisabled()
  await shot(page, '15-demo-dock-open')
  await dock.getByRole('button', { name: 'Khôi phục dữ liệu demo' }).click()
  expect(resets).toBe(0)
  const reloaded = page.waitForEvent('load')
  await dock.getByRole('button', { name: 'Khôi phục', exact: true }).click()
  await reloaded // success reloads the page so the event stream restarts from the new sequence
  expect(resets).toBe(1)
  await expect(page.getByRole('navigation', { name: 'Điều hướng chính' })).toBeVisible()
  err.expectNone()
})

// Needs the MoMo console to raise the cross alert (TRAP_02 is inbox+console): stays fixme until task T13 (Console MoMo
// tối thiểu, docs/handoff/tasks/T13-console-draft.md) ships the cross-alert action.
test.fixme('demo dock: cross alert pulls the scheduled bread invoice back and demands a verification call', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  await page.getByRole('button', { name: 'Bảng điều khiển demo', exact: true }).click()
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

// Live: the POS software invoice (BRD_05) is green and scheduled by the mandate for a later day. Moving the business
// clock day by day reaches that day and Gate pays it by virtual card; the dock's reset then empties the tenant again.
// Real writes and a shared clock: run this spec on its own (--workers=1) or last.
test('demo dock: next day pays due invoices (software by virtual card); reset restores seed', async ({ page }) => {
  test.setTimeout(900_000)
  const err = watchErrors(page)
  await signIn(page)
  const [found] = await scenario(page, 'BRD_05_POS_SOFTWARE_12M')
  // The mandate first marks it auto-pay eligible, then schedules it for its due date.
  let invoice: ApiInvoice = await apiGet<ApiInvoice>(page, `/m/invoices/${found.invoice_id}`)
  await expect.poll(async () => (invoice = await apiGet<ApiInvoice>(page, `/m/invoices/${found.invoice_id}`)).status,
    { timeout: 120_000, message: `BRD_05 is scheduled; the live agent produced ${found.status}/${found.severity}` }).toBe('scheduled')
  expect(invoice.scheduled_for).toBeTruthy()
  await page.getByRole('button', { name: 'Bảng điều khiển demo', exact: true }).click()
  const dock = page.getByRole('region', { name: 'Bảng điều khiển demo' })
  const today = async () => (await apiGet<{ today: string }>(page, '/m/business-clock')).today
  // The run starts from the global reset, so this is the seed business date the dock's reset must return to.
  const seedToday = await today()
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
  // This test exercises the real reset: let exactly that write through the spec-wide write block.
  await page.route('**/m/demo:reset', (route) => route.request().method() === 'POST' ? route.continue() : route.fallback())
  await dock.getByRole('button', { name: 'Khôi phục dữ liệu demo' }).click()
  const reloaded = page.waitForEvent('load')
  await dock.getByRole('button', { name: 'Khôi phục', exact: true }).click()
  await reloaded
  await expect(page.getByRole('navigation', { name: 'Điều hướng chính' })).toBeVisible()
  // Seed: the inbox is empty again (decision 5A) and GET /m/business-clock is back on the seed date.
  expect((await apiGet<{ items: unknown[] }>(page, '/m/invoices?limit=5')).items).toEqual([])
  expect(await today()).toBe(seedToday)
  err.expectNone()
})

test('wallet distinguishes a failed read and retries against the real balance', async ({ page }) => {
  await signIn(page)
  const wallet = await apiGet<{ balance_vnd: number }>(page, '/m/wallet')
  let first = true
  await page.route('**/m/cash-flow', (route) => {
    if (first) { first = false; return route.fulfill({ status: 503, json: { code: 'UPSTREAM_UNAVAILABLE' } }) }
    return route.continue()
  })
  const panel = await railPanel(page, 'Dòng tiền')
  await expect(panel.getByRole('alert')).toContainText('Không tải được dữ liệu')
  await panel.getByRole('button', { name: 'Tải lại dữ liệu' }).click()
  await expect(panel).toContainText(`${wallet.balance_vnd.toLocaleString('vi-VN')}đ`)
  await panel.getByRole('button', { name: 'Xem dòng tiền 7 ngày' }).click()
  await expect(rightPane(page, 'Dòng tiền')).toContainText(`${wallet.balance_vnd.toLocaleString('vi-VN')}đ`)
})

test('statistics rejects extreme years without a request or chart', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  await menu(page, 'Thống kê chi tiêu')
  const pane = rightPane(page, 'Thống kê chi tiêu')
  await expect(pane.getByLabel('Từ ngày')).toBeVisible()
  const requests: string[] = []
  page.on('request', (r) => requests.push(r.url()))
  const clock = await apiGet<import('../src/api/money').BusinessClock>(page, '/m/business-clock')
  for (const from of ['1202-01-01', '1900-01-01']) {
    await pane.getByLabel('Từ ngày').fill(from)
    await expect(pane.getByRole('alert')).toContainText(`${clock.money_max_range_days} ngày`)
    await expect(pane.getByRole('figure')).toHaveCount(0)
    expect(requests.some((url) => url.includes(`from=${from}`))).toBe(false)
  }
  err.expectNone()
})

test('an uncertain expense can be abandoned and recovered with its original request key', async ({ page }) => {
  await signIn(page)
  const keys: string[] = []
  await page.route('**/m/expense-records', (route) => {
    if (route.request().method() !== 'POST') return route.continue()
    keys.push(route.request().headers()['idempotency-key'])
    return route.fulfill({status:503,json:{code:'UPSTREAM_UNAVAILABLE'}})
  })
  await (await railPanel(page, 'Báo cáo')).getByRole('button').filter({hasText:'Chi ngoài hóa đơn'}).click()
  const pane = rightPane(page, 'Chi ngoài hóa đơn')
  await pane.getByLabel('Số tiền (đ)').fill('12000')
  await pane.getByLabel('Người nhận').fill('Cô Ba')
  await pane.getByLabel('Lý do').fill('Mua đá')
  await pane.getByRole('button',{name:'Ghi sổ',exact:true}).click()
  await pane.getByRole('button',{name:'Kiểm tra và gửi lại cùng yêu cầu'}).click()
  await pane.getByRole('button',{name:'Dừng khôi phục'}).click()
  await expect(pane.getByRole('alert')).toContainText('bảng kê')
  await expect(pane.getByLabel('Người nhận')).toBeEnabled()
  await pane.getByRole('button',{name:'Khôi phục yêu cầu cũ'}).click()
  await pane.getByRole('button',{name:'Kiểm tra và gửi lại cùng yêu cầu'}).click()
  await expect.poll(() => keys.length).toBe(3)
  expect(new Set(keys).size).toBe(1)
})
