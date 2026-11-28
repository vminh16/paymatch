import { expect, test } from '@playwright/test'
import { railPanel, rightPane, shot, signIn, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })
test.describe.configure({ timeout: 120_000 })

// Baseline: chat with bots. Everything here is mocked (src/api/conversations.ts + mock-data.ts); real replies come from /m/conversations.
// shortcut: still drives the sandbox invoices; restore against the merchant API at wiring step 10.
test.fixme('seeded conversation: answer text, underlined cited numbers, table, proposed actions, step trace', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  await expect(page.getByText('Vì sao hóa đơn cốc nhựa của Bao bì Minh Phát bị vàng? Có nên duyệt không?').first()).toBeVisible()
  // Cited values are marked; the table is the evidence for them.
  await expect(page.locator('mark[title="Con số này có nguồn từ dữ liệu gốc"]').first()).toBeVisible()
  await expect(page.getByRole('figure').filter({ hasText: 'So với hợp đồng khung' })).toContainText('1.400đ')
  await expect(page.getByText('Trả lời do AI soạn.').first()).toBeVisible()
  // The same chat shows the live invoice card (status/colour come from the sandbox, not from the message).
  await expect(page.getByRole('article', { name: 'Hóa đơn trong cuộc trò chuyện' })).toContainText('Chờ duyệt')

  // The "Đã hỏi 5 bot" trace folds open with a height transition (grid-rows 0fr -> 1fr, 300 ms).
  const trace = page.getByRole('button', { name: /Đã hỏi 5 bot/ }).first()
  await expect(trace).toHaveAttribute('aria-expanded', 'false')
  await trace.click()
  await expect(trace).toHaveAttribute('aria-expanded', 'true')
  await page.waitForTimeout(120)
  await shot(page, '11-chat-trace-opening-120ms')
  await page.waitForTimeout(400)
  await expect(page.getByText('Thu mua so đơn giá với hợp đồng')).toBeVisible()
  await shot(page, '11-chat-trace-open')

  // Proposed actions are plain buttons that open the normal screens.
  await page.getByRole('button', { name: 'Mở hóa đơn', exact: true }).click()
  await expect(rightPane(page, 'Hóa đơn')).toContainText('24.192.000đ')
  await page.getByRole('button', { name: 'Mở hàng chờ duyệt', exact: true }).click()
  await expect(rightPane(page, 'Hàng chờ duyệt')).toBeVisible()
  await shot(page, '11-chat-actions-queue')
  err.expectNone()
})

test('send a question in an invoice chat: live thinking status, then an evidence answer built from current findings', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  await page.getByLabel('Nhắn Kế toán trưởng').fill('Bằng chứng cụ thể là gì?')
  await page.getByRole('button', { name: 'Gửi' }).click()
  // Pending: one status line hops between bots while the scripted job events are revealed on the clock.
  const status = page.getByRole('status').filter({ hasText: /…/ }).first()
  await expect(status).toBeVisible({ timeout: 3000 })
  await shot(page, '11-chat-pending')
  await expect(page.getByText('Hóa đơn này cần bạn xem. Lý do và bằng chứng cụ thể:')).toBeVisible({ timeout: 10000 })
  await expect(page.getByRole('figure').filter({ hasText: 'Bằng chứng' })).toContainText('Cốc nhựa 500ml, 800 cái/thùng')
  await shot(page, '11-chat-answered')
  // After the answer the status line is replaced by the "Đã hỏi N bot" summary.
  await expect(page.getByRole('button', { name: /Đã hỏi \d bot/ }).last()).toBeVisible()
  err.expectNone()
})

// shortcut: still drives the sandbox invoices; restore against the merchant API at wiring step 10.
test.fixme('bot channel: ask Chống gian lận about milk; evidence follows the invoice state (red now, clean after F12)', async ({ page }) => {
  await signIn(page)
  const chats = await railPanel(page, 'Trò chuyện')
  await chats.getByRole('button').filter({ hasText: 'Chống gian lận' }).first().click()
  await expect(page.getByRole('heading', { name: 'Chống gian lận', level: 1 })).toBeVisible()
  await expect(page.getByText('Yêu cầu đổi TK của Sữa Đồng Xanh').first()).toBeVisible()
  await page.getByLabel('Nhắn Chống gian lận').fill('Còn đáng ngờ không?')
  await page.getByRole('button', { name: 'Gửi' }).click()
  await expect(page.getByText('Hóa đơn này đang bị khóa. Lý do và bằng chứng cụ thể:')).toBeVisible({ timeout: 10000 })
  await expect(page.getByRole('figure').filter({ hasText: 'Bằng chứng' }).last()).toContainText('Zalo')
  await shot(page, '11-chat-fraud-bot')
  // Proposed action from the seeded answer jumps to the blocked invoice.
  await page.getByRole('button', { name: 'Mở yêu cầu đổi tài khoản' }).click()
  await expect(rightPane(page, 'Hóa đơn')).toContainText('Sữa Đồng Xanh')
  await expect(rightPane(page, 'Hóa đơn')).toContainText('Bị khóa')
})

test('new chat with a bot without invoice context: suggestions, demo-only reply, search and new-thread button', async ({ page }) => {
  await signIn(page)
  await page.getByRole('button', { name: 'Cuộc trò chuyện mới với Kế toán trưởng' }).click()
  await expect(page.getByRole('heading', { name: 'Nhắn Kế toán trưởng' })).toBeVisible()
  await shot(page, '11-chat-new-empty')
  await page.getByRole('button', { name: 'Hôm nay có hóa đơn nào cần tôi xem?' }).click()
  await expect(page.getByText('Bản demo chưa có dữ liệu thật cho câu hỏi này.')).toBeVisible({ timeout: 10000 })
  await shot(page, '11-chat-demo-reply')

  const chats = await railPanel(page, 'Trò chuyện')
  await chats.getByPlaceholder('Tìm bot, cuộc trò chuyện').fill('thủ quỹ')
  await expect(chats.getByRole('button').filter({ hasText: 'Thủ quỹ' }).first()).toBeVisible()
  await expect(chats.getByRole('button').filter({ hasText: 'Thu mua' })).toHaveCount(0)
  await chats.getByRole('button').filter({ hasText: 'Thủ quỹ' }).first().click()
  await expect(page.getByRole('heading', { name: 'Thủ quỹ', level: 1 })).toBeVisible()
  await expect(page.getByText('Số dư có đủ trả các hóa đơn đến hạn tuần này không?').first()).toBeVisible()
})

// shortcut: still drives the sandbox invoices; restore against the merchant API at wiring step 10.
test.fixme('ask about a finding from the invoice pane opens a chat with that bot scoped to the invoice', async ({ page }) => {
  await signIn(page)
  const list = await railPanel(page, 'Hóa đơn')
  await list.getByRole('button').filter({ hasText: 'Cấp nước Gia Định' }).click()
  await page.getByRole('button', { name: 'Hỏi Vận hành chi nhánh về kết luận này' }).click()
  await expect(page.getByRole('heading', { name: 'Vận hành chi nhánh', level: 1 })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Bối cảnh câu hỏi' })).toContainText('Cấp nước Gia Định')
  await expect(page.getByRole('region', { name: 'Bối cảnh câu hỏi' })).toContainText('80 m³')
  await shot(page, '11-chat-scoped-to-finding')
})
