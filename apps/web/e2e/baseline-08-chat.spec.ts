import { expect, test, type Page } from '@playwright/test'
import type { CitationSource } from '../src/api/types'
import { railPanel, rightPane, shot, signIn, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })
test.describe.configure({ timeout: 120_000 })
const at = '2026-11-29T09:00:00Z'
const id = 'cnv_01M882CX6Y9ZHBRXEWV1T2WJ2T'
const job = 'job_01M882CX6Y9ZHBRXEWV1T2WJ2T'
const question = { message_id: 'msg_01M882CX6Y9ZHBRXEWV1T2WJ2T', conversation_id: id, role: 'user', status: null, text: 'Mặt hàng nào tăng giá?', citations: [], unverified_values: [], tables: [], proposed_actions: [], job_id: job, created_at: at }
const pending = { ...question, message_id: 'msg_01M8861QRWW305914VM100M02H', role: 'assistant', status: 'pending', text: '' }
const event = (name: string, data: object) => `event: ${name}\nid: ${name}\ndata: ${JSON.stringify({ job_id: job, at, ...data })}\n\n`

// Read existing lists from the real merchant API; every business POST is intercepted before sign-in.
// A question and its job are isolated fixtures, so the browser never creates data or calls a model.
async function chatRoutes(page: Page, { failure = false, slow = false, source }: { failure?: boolean; slow?: boolean; source?: CitationSource } = {}) {
  let conversation = { conversation_id: id, user_id: 'usr_fixture', title: 'Câu hỏi từ trình duyệt', status: 'open', context: null as null | Record<string, string>, created_at: at, updated_at: at, messages: [] as object[] }
  let completed = false
  const posts: { path: string; body: Record<string, unknown>; key: string | undefined }[] = []
  await page.route('**/m/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    if (request.method() === 'POST' && path !== '/m/auth/session') {
      const body = request.postDataJSON() as Record<string, unknown>
      posts.push({ path, body, key: request.headers()['idempotency-key'] })
      if (path === '/m/conversations') {
        conversation = { ...conversation, title: String(body.title), context: body.context as Record<string, string> | null }
        return route.fulfill({ status: 201, json: conversation })
      }
      if (path === `/m/conversations/${id}/messages`) {
        conversation.messages = [{ ...question, text: String(body.text) }, pending]
        return route.fulfill({ status: 202, json: { message_id: question.message_id, reply_message_id: pending.message_id, job_id: job } })
      }
      if (path === `/m/conversations/${id}:archive`) {
        conversation.status = 'archived'
        return route.fulfill({ json: conversation })
      }
      // Fail closed: no accidental upload, approval, notification write, reset, etc.
      return route.fulfill({ status: 403, json: { code: 'ROLE_NOT_ALLOWED' } })
    }
    // Saved real threads would reopen instead of showing a fresh invoice chat.
    if (slow && path === '/m/conversations') {
      const items = posts.some((p) => p.path === '/m/conversations') ? [{ ...conversation, messages: undefined }] : []
      return route.fulfill({ json: { items, next_cursor: null } })
    }
    if (path === `/m/conversations/${id}`) return route.fulfill({ json: conversation })
    if (path === `/m/jobs/${job}`) return route.fulfill({ json: { job_id: job, task_type: 'question', bot_states: [], subject: { conversation_id: id, message_id: question.message_id }, status: completed ? 'completed' : 'running' } })
    if (path === `/m/jobs/${job}/events`) {
      const text = event('bot.started', { bot_id: 'tax' }) + event('bot.tool_called', { bot_id: 'tax', tool_id: 'tax_id_lookup' }) + event('answer.delta', { text_delta: 'Số chưa kiểm 999' })
      if (slow && !completed) return route.fulfill({ contentType: 'text/event-stream', body: text })
      conversation.messages = [{ ...question, text: (conversation.messages[0] as typeof question)?.text ?? question.text }, {
        ...pending, status: failure ? 'failed' : 'completed', text: failure ? 'Chưa trả lời được.' : 'PRICE_ABOVE_CONTRACT: 42 [?] <b>nguyên văn</b>',
        citations: [{ tool_call_id: 'tcl_fixture', values: ['42'], source }], unverified_values: ['999'],
        tables: [{ title: 'Số liệu đã kiểm', columns: ['Giá trị'], rows: [[42]], tool_call_id: 'tcl_fixture' }],
        proposed_actions: failure ? [] : [{ kind: 'open_approval_queue', target_ids: [], label: 'Mở hàng chờ duyệt' }],
      }]
      completed = true
      return route.fulfill({ contentType: 'text/event-stream', body: text + event('bot.finished', { bot_id: 'tax' }) + event('job.completed', {}) })
    }
    return route.continue()
  })
  return { posts }
}

test('a spending citation opens the statistics pane for the cited period', async ({ page }) => {
  const from = '2026-10-02'
  const to = '2026-10-08'
  await chatRoutes(page, { source: { label: 'Theo thống kê chi tiêu', open: { kind: 'stats', from, to } } })
  await signIn(page)
  await page.getByLabel('Nhắn Kế toán trưởng').fill('Đã chi bao nhiêu trong tuần đầu tháng 10?')
  await page.getByRole('button', { name: 'Gửi', exact: true }).click()
  const requested = page.waitForResponse((response) => new URL(response.url()).pathname === '/m/statistics')
  await page.getByRole('link', { name: '42 · Theo thống kê chi tiêu' }).first().click()
  const response = await requested
  expect(response.ok()).toBe(true)
  expect(new URL(response.url()).searchParams.get('from')).toBe(from)
  expect(new URL(response.url()).searchParams.get('to')).toBe(to)
  const pane = rightPane(page, 'Thống kê chi tiêu')
  await expect(pane.getByLabel('Từ ngày')).toHaveValue(from)
  await expect(pane.getByLabel('Đến ngày')).toHaveValue(to)
})

for (const role of ['owner', 'accountant', 'manager'] as const) {
  test(`real read paths and verified answer, archive, role gates: ${role}`, async ({ page }) => {
    const errors = watchErrors(page)
    const fixture = await chatRoutes(page)
    const list = page.waitForResponse((r) => r.url().includes('/m/conversations?') && r.request().method() === 'GET')
    await signIn(page, role)
    expect((await list).status()).toBe(200)
    await expect(page.getByRole('heading', { name: 'Nhắn Kế toán trưởng' })).toBeVisible()
    await page.getByLabel('Nhắn Kế toán trưởng').fill('Mặt hàng nào tăng giá?')
    await page.getByRole('button', { name: 'Gửi', exact: true }).click()
    await expect(page.getByRole('button', { name: /^42.* · / }).first()).toBeVisible()
    await expect(page.getByText(/1 giá trị không truy được nguồn/)).toBeVisible()
    await expect(page.getByText(/nguyên văn/)).toBeVisible()
    await expect(page.getByText(/<\/?b>/)).toHaveCount(0)
    await expect(page.locator('b').filter({ hasText: 'nguyên văn' })).toHaveCount(0)
    await expect(page.getByText('Bản nháp chưa kiểm nguồn')).toHaveCount(0)
    await expect(page.getByRole('button', { name: /Đã làm gì/ })).toBeVisible()
    if (role === 'manager') await expect(page.getByRole('button', { name: 'Mở hàng chờ duyệt', exact: true })).toHaveCount(0)
    else {
      await page.getByRole('button', { name: 'Mở hàng chờ duyệt', exact: true }).click()
      await expect(rightPane(page, 'Hàng chờ duyệt')).toBeVisible()
    }
    await shot(page, `11-chat-verified-${role}`)
    await page.getByRole('button', { name: 'Lưu trữ', exact: true }).click()
    await expect(page.getByLabel('Nhắn Kế toán trưởng')).toBeDisabled()
    expect(fixture.posts.map((p) => p.path)).toEqual(['/m/conversations', `/m/conversations/${id}/messages`, `/m/conversations/${id}:archive`])
    expect(fixture.posts.every((p) => p.key)).toBe(true)
    errors.expectNone()
  })
}

test('real bot catalog selects a channel, with failed reply and ask-again', async ({ page }) => {
  const fixture = await chatRoutes(page, { failure: true })
  const botsRead = page.waitForResponse((r) => new URL(r.url()).pathname === '/m/bots')
  await signIn(page)
  const bots = await (await botsRead).json() as { bot_id: string; enabled: boolean; archived: boolean; active_version: number | null; versions: { version: number; status: string; manifest: { name: string; task_types?: string[] } }[] }[]
  const bot = bots.find((b) => b.enabled && !b.archived && b.bot_id !== 'chief-accountant' && b.versions.some((v) => v.version === b.active_version && v.status === 'active' && v.manifest.task_types?.includes('question')))
  expect(bot, 'demo must have a bot that supports questions').toBeTruthy()
  const name = bot!.versions.find((v) => v.version === bot!.active_version)!.manifest.name
  const chats = await railPanel(page, 'Trò chuyện')
  await chats.getByRole('button').filter({ hasText: name }).first().click()
  await page.getByLabel(`Nhắn ${name}`).fill('Kiểm tra giúp tôi')
  await page.getByRole('button', { name: 'Gửi', exact: true }).click()
  await expect(page.getByText(/Trả lời thất bại/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Hỏi lại' })).toBeEnabled()
  await expect(page.getByRole('button', { name: /Đã làm gì/ })).toHaveCount(0)
  expect(fixture.posts[0].body.context).toEqual({ bot_id: bot!.bot_id })
})

test('invoice context uses an accessible real invoice; reload during pending recovers through REST', async ({ page }) => {
  const fixture = await chatRoutes(page, { slow: true })
  await signIn(page, 'manager')
  const invoices = await railPanel(page, 'Hóa đơn')
  const row = invoices.locator('li button').first()
  await expect(row).toBeVisible()
  await row.click()
  await expect(rightPane(page, 'Hóa đơn')).toBeVisible()
  await page.getByRole('button', { name: 'Vì sao hóa đơn này bị cảnh báo?', exact: true }).click()
  await expect(page.getByText('Bản nháp chưa kiểm nguồn')).toBeVisible()
  expect((fixture.posts[0].body.context as { invoice_id: string }).invoice_id).toBeTruthy()
  await page.reload()
  await expect(page.getByLabel('Nhắn Kế toán trưởng')).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Làm mới hội thoại' })).toBeVisible()
  await expect(page.getByText(/Câu trả lời có thể mất nhiều thời gian/)).toBeVisible()
  expect(fixture.posts.filter((p) => p.path.endsWith('/messages'))).toHaveLength(1)
})
