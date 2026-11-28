import { randomUUID } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { expect, test } from '@playwright/test'
import { expectLiveInvestigation, rightPane, shot, signIn, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })
test.describe.configure({ timeout: 120_000 })

const card = (page: import('@playwright/test').Page) => page.getByRole('article', { name: 'Hóa đơn trong cuộc trò chuyện' })

test('upload POS sample XML: live investigation and final colour', async ({ page }) => {
  test.skip(!process.env.E2E_LIVE_AGENT, 'needs the live agent (set E2E_LIVE_AGENT=1)')
  test.setTimeout(600_000)
  const err = watchErrors(page)
  await signIn(page)
  await expectLiveInvestigation(page)
  err.expectNone()
})

test('upload the re-sent coffee sample: duplicate error, no thread created', async ({ page }) => {
  await signIn(page)
  // The demo inbox may already have ingested the original. Submitting the exact bytes is a no-op in that case.
  const original = '1C26TTN_00001425.xml'
  const jwt = await page.evaluate(() => JSON.parse(sessionStorage.getItem('paymatch.session')!).session_jwt as string)
  const originalUpload = await page.request.post('/m/invoices:upload', {
    headers: { Authorization: `Bearer ${jwt}`, 'Idempotency-Key': randomUUID() },
    multipart: {
      file: {
        name: original,
        mimeType: 'application/xml',
        buffer: await readFile(new URL(`../../../services/sim-world/data/demo/inbox/attachments/${original}`, import.meta.url)),
      },
    },
  })
  expect([200, 202]).toContain(originalUpload.status())

  await page.getByRole('button', { name: 'Tải hóa đơn XML' }).click()
  const dialog = page.getByRole('dialog', { name: 'Tải hóa đơn' })
  const [response] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/m/invoices:upload') && r.request().method() === 'POST'),
    dialog.getByRole('button', { name: /1C26TTN_1425_dup\.xml/ }).click(),
  ])
  expect(response.status()).toBe(409)
  const problem = await response.json()
  expect(problem.code).toBe('DUPLICATE_INVOICE')
  expect(problem.detail).toMatch(/đã tồn tại/)
  await expect(dialog.getByRole('alert')).toHaveText(problem.detail)
  await expect(page.getByText('Hóa đơn tải lên: 1C26TTN_1425_dup.xml')).toHaveCount(0)
  await shot(page, '10-upload-duplicate-error')
})

test('upload an unreadable file: inline error, no thread created', async ({ page }) => {
  await signIn(page)
  await page.getByRole('button', { name: 'Tải hóa đơn XML' }).click()
  const dialog = page.getByRole('dialog', { name: 'Tải hóa đơn' })
  await page.locator('input[type=file]').setInputFiles({ name: 'bad.xml', mimeType: 'text/xml', buffer: Buffer.from('<x/>') })
  await expect(dialog.getByRole('alert')).toHaveText('Không đọc được cấu trúc HĐĐT: missing HDon element')
  await page.locator('input[type=file]').setInputFiles({ name: 'junk.xml', mimeType: 'text/xml', buffer: Buffer.from('not xml at all') })
  await expect(dialog.getByRole('alert')).toHaveText(/^Không đọc được cấu trúc HĐĐT: malformed XML:/)
  await shot(page, '10-upload-error')
  await expect(page.getByText('Hóa đơn tải lên: bad.xml')).toHaveCount(0)
  await expect(page.getByText('Hóa đơn tải lên: junk.xml')).toHaveCount(0)
})

// restore when the trace reads the API (after wiring step 6)
test.fixme('open the uploaded invoice in the right pane: trace lists ingest, bots, Gate and rail steps', async ({ page }) => {
  await signIn(page)
  await page.getByRole('button', { name: 'Tải hóa đơn XML' }).click()
  await page.getByRole('button', { name: /HD_CaPheDatDo_0002231\.xml/ }).click()
  await expect(card(page)).toContainText('Đã chi 28.620.000đ', { timeout: 25000 })
  await page.getByRole('button', { name: 'Mở chi tiết hóa đơn' }).click()
  const pane = rightPane(page, 'Hóa đơn')
  await pane.getByRole('button', { name: /Truy vết/ }).click()
  for (const t of ['Nhận file XML từ tải lên', 'Bắt đầu điều tra', 'mức xanh', 'Tự duyệt theo quy tắc chi tiền v3', 'Gate kiểm lại và giữ chỗ 28.620.000đ']) {
    await expect(pane.getByText(new RegExp(t.replace(/[.]/g, '\\.'))).first()).toBeVisible()
  }
  await shot(page, '10-upload-trace')
})
