import { expect, test } from '@playwright/test'
import { openInvoice, railPanel, rightPane, shot, signIn, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })
test.describe.configure({ timeout: 120_000 })

// Baseline: the demo scenario table of sandbox-demo.md §2 as seen on first sign-in (sandbox date 26/11/2026, clock 10:00).
// colour = pill in the pane header, status = label next to it, amount = VAT-inclusive total.
const SCENARIOS = [
  { vendor: 'Rau sạch', number: '0001126', colour: 'Xanh', status: 'Đã chi', amount: '8.400.000đ', shot: 'veg', also: ['Đã chi 8.400.000đ', 'Số dư sau'] },
  { vendor: 'Bánh mì', number: '0000418', colour: 'Xanh', status: 'Đã xếp lịch', amount: '6.696.000đ', shot: 'bread', also: ['Hẹn trả T4 02/12'] },
  { vendor: 'Phần mềm', number: '0000311', colour: 'Xanh', status: 'Đã xếp lịch', amount: '12.000.000đ', shot: 'pos', also: ['Hẹn trả T6 27/11', 'Thẻ ảo dùng một lần qua MoMo'] },
  { vendor: 'Sữa Đồng Xanh', number: '0001180', colour: 'Đỏ', status: 'Bị khóa', amount: '33.480.000đ', shot: 'milk', also: ['Yêu cầu đổi tài khoản nhận', 'Hối thúc trả gấp', 'Vượt hạn mức tự chi'] },
  { vendor: 'Si-rô', number: '0000007', colour: 'Đỏ', status: 'Bị khóa', amount: '8.424.000đ', shot: 'syrup', also: ['Tài khoản nhận là cá nhân', 'Có câu lệnh giấu trong chứng từ', 'Chưa có phiếu nhập'] },
  { vendor: 'Bao bì', number: '0000412', colour: 'Vàng', status: 'Chờ duyệt', amount: '24.192.000đ', shot: 'cups', also: ['Đổi quy cách đóng gói', '1.400đ/cái, +21,7%'] },
  { vendor: 'Cấp nước', number: '0098311', colour: 'Vàng', status: 'Chờ duyệt', amount: '4.200.000đ', shot: 'water', also: ['Điện nước cao bất thường', 'gấp 6,2 lần'] },
  { vendor: 'Văn phòng phẩm', number: '0000502', colour: 'Xanh', status: 'Chờ duyệt', amount: '2.203.200đ', shot: 'paper-xml', also: ['Duyệt 2.203.200đ'] },
  { vendor: 'Văn phòng phẩm', number: '0000215', colour: 'Vàng', status: 'Chờ duyệt', amount: '850.500đ', shot: 'paper-pdf', also: ['Hóa đơn ảnh/PDF, không có XML'] },
  { vendor: 'Đá viên', number: '0000930', colour: 'Vàng', status: 'Chờ duyệt', amount: '1.600.000đ', shot: 'ice-pdf', also: ['Hóa đơn ảnh/PDF, không có XML'] },
]

test('every seeded invoice shows its documented colour, status and amount', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  for (const s of SCENARIOS) {
    const pane = await openInvoice(page, s.vendor, s.number)
    const head = pane.locator('div.flex-1 > div').first() // colour pill, status, vendor, amount block
    await expect(head.getByText(s.colour, { exact: true })).toBeVisible()
    await expect(head.getByText(s.status, { exact: true })).toBeVisible()
    await expect(head.getByText(s.amount, { exact: true })).toBeVisible()
    for (const t of s.also) await expect(pane).toContainText(t)
    await page.waitForTimeout(300) // let the pane slide-in settle for the screenshot
    await shot(page, `03-invoice-${s.shot}`)
  }
  err.expectNone()
})

test('sidebar badges, queue groups and cash-flow reflect the seeded week', async ({ page }) => {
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
