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

  await page.getByRole('button', { name: 'Tải hóa đơn XML, PDF hoặc ảnh' }).click()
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
  await page.getByRole('button', { name: 'Tải hóa đơn XML, PDF hoặc ảnh' }).click()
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
  await page.getByRole('button', { name: 'Tải hóa đơn XML, PDF hoặc ảnh' }).click()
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

test('PDF upload opens the real document and manual entry; draft survives reload', async ({ page }) => {
  await signIn(page)
  await page.getByRole('button', { name: 'Tải hóa đơn XML, PDF hoặc ảnh' }).click()
  const filename = `manual-entry-${randomUUID()}.pdf`
  const stored = page.waitForResponse(r => r.url().endsWith('/m/invoices:upload') && r.request().method() === 'POST')
  await page.locator('input[type=file]').setInputFiles({name:filename,mimeType:'application/pdf',buffer:Buffer.concat([await readFile(new URL('../../../services/sim-world/data/demo/inbox/attachments/HD_VS_00000412.pdf', import.meta.url)), Buffer.from(`\n% ${randomUUID()}\n`)])})
  expect((await stored).status()).toBe(202)
  const pane = rightPane(page, 'Hóa đơn')
  await expect(pane.getByTitle('Chứng từ gốc')).toBeVisible()
  await expect(pane.getByRole('heading',{name:'Nhập số liệu từ ảnh hoặc PDF'})).toBeVisible()
  await pane.getByLabel('Mã số thuế người bán').fill('0999010001')
  await pane.getByLabel('Ký hiệu hóa đơn').fill('C26MANUAL')
  const invoiceNumber = String(Date.now())
  await pane.getByLabel('Số hóa đơn',{exact:true}).fill(invoiceNumber)
  await pane.getByLabel('Ngày lập').fill('2026-11-30')
  await pane.getByLabel('Tổng thanh toán (đồng)').fill('110000')
  await pane.getByLabel('Tiền thuế GTGT (đồng)').fill('10000')
  await page.reload()
  // The chat upload card after reload ("Tải lên X") is a known backlog item for a later task.
  await page.getByRole('button', { name: 'Hóa đơn', exact: true }).click()
  await page.getByRole('complementary', { name: 'Hóa đơn', exact: true }).getByRole('button', { name: new RegExp(filename.replaceAll('.', '\\.')) }).click()
  await expect(pane.getByLabel('Tổng thanh toán (đồng)')).toHaveValue('110000')
  await expect(pane.getByRole('button',{name:'Lưu và kiểm tra lại'})).toBeEnabled({timeout:90000})
  const saved = page.waitForResponse(r=>r.url().endsWith('/manual-fields') && r.request().method()==='PATCH')
  await pane.getByRole('button',{name:'Lưu và kiểm tra lại'}).click()
  const response=await saved
  expect(response.status()).toBe(200)
  expect((await response.json()).manual_fields.entered_by).toBeTruthy()
  await expect(pane.getByText(/Lần kiểm tra mới đang xếp hàng|Đang kiểm tra chứng từ|Lần kiểm tra gần nhất đã hoàn tất/)).toBeVisible()
  for (const width of [900,1280,1920]) {
    await page.setViewportSize({width,height:1000})
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true)
  }
  await page.reload()
  // The chat upload card after reload ("Tải lên X") is a known backlog item for a later task.
  // Saved fields give the invoice a number, so the list shows that number instead of the file name.
  await page.getByRole('button', { name: 'Hóa đơn', exact: true }).click()
  await page.getByRole('complementary', { name: 'Hóa đơn', exact: true }).getByRole('button', { name: new RegExp(`C26MANUAL · ${invoiceNumber}`) }).click()
  await expect(rightPane(page,'Hóa đơn').getByTitle('Chứng từ gốc')).toBeVisible()
})
