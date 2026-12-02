import { randomInt, randomUUID } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { expect, test } from '@playwright/test'
import type { ApiInvoice } from '../src/api/invoices'
import type { InvoiceTraceData } from '../src/api/invoice-trace'
import type { Mandate } from '../src/api/operations'
import { apiGet, expectLiveInvestigation, openInvoice, resetDemo, rightPane, scenario, shot, signIn, signMandateMode, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })
test.describe.configure({ timeout: 120_000 })

test('upload POS sample XML: live investigation and final colour', async ({ page }) => {
  test.setTimeout(600_000)
  const err = watchErrors(page)
  await signIn(page)
  await expectLiveInvestigation(page)
  err.expectNone()
})

test('upload the same invoice twice: duplicate error, no second thread', async ({ page }) => {
  await signIn(page)
  // A dedicated invoice number so no scenario or other spec owns these bytes.
  const number = String(randomInt(10_000_000, 100_000_000))
  const xml = (await readFile(new URL('../src/demo/samples/1C26TSV_00005511.xml', import.meta.url), 'utf8'))
    .replace('<SHDon>00005511</SHDon>', `<SHDon>${number}</SHDon>`)
  const file = { name: `dup_${number}.xml`, mimeType: 'application/xml', buffer: Buffer.from(xml) }
  // Identical bytes are an idempotent re-send (200); the same invoice number in different bytes is the duplicate.
  const resent = { ...file, name: `dup_${number}_v2.xml`, buffer: Buffer.from(xml.replace('?>', '?>\n<!-- gửi lại -->')) }
  const jwt = await page.evaluate(() => JSON.parse(sessionStorage.getItem('paymatch.session')!).session_jwt as string)
  const first = await page.request.post('/m/invoices:upload', { headers: { Authorization: `Bearer ${jwt}`, 'Idempotency-Key': randomUUID() }, multipart: { file } })
  expect(first.status()).toBe(202)

  await page.getByRole('button', { name: 'Tải hóa đơn XML, PDF hoặc ảnh' }).click()
  const dialog = page.getByRole('dialog', { name: 'Tải hóa đơn' })
  const [response] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/m/invoices:upload') && r.request().method() === 'POST'),
    page.locator('input[type=file]').setInputFiles(resent),
  ])
  expect(response.status()).toBe(409)
  const problem = await response.json()
  expect(problem.code).toBe('DUPLICATE_INVOICE')
  expect(problem.detail).toMatch(/đã tồn tại/)
  await expect(dialog.getByRole('alert')).toHaveText(problem.detail)
  await shot(page, '10-upload-duplicate-error')
})

test('upload an unreadable file: inline error, no thread created', async ({ page }) => {
  await signIn(page)
  await page.getByRole('button', { name: 'Tải hóa đơn XML, PDF hoặc ảnh' }).click()
  const dialog = page.getByRole('dialog', { name: 'Tải hóa đơn' })
  await page.locator('input[type=file]').setInputFiles({ name: 'bad.xml', mimeType: 'text/xml', buffer: Buffer.from('<x/>') })
  const plain = 'Không đọc được tệp này như một hóa đơn điện tử XML. Hãy kiểm tra lại tệp gốc từ người bán.'
  await expect(dialog.getByRole('alert')).toHaveText(plain)
  await page.locator('input[type=file]').setInputFiles({ name: 'junk.xml', mimeType: 'text/xml', buffer: Buffer.from('not xml at all') })
  await expect(dialog.getByRole('alert')).toHaveText(plain)
  await expect(dialog.getByRole('alert')).not.toContainText(/HDon|XML:|malformed|<\w+>/)
  await shot(page, '10-upload-error')
  await expect(page.getByText('Hóa đơn tải lên: bad.xml')).toHaveCount(0)
  await expect(page.getByText('Hóa đơn tải lên: junk.xml')).toHaveCount(0)
})

// Live coffee invoice (BRD_01, green, auto-pay vendor; this spec owns the template): the mandate schedules it, the owner
// pays it today, and at that stable point the trace shows receipt, bots, the Gate payment order and the settled rail step.
test('pay the auto-paid coffee invoice today, then its trace lists ingest, bots, Gate and rail steps', async ({ page }) => {
  test.setTimeout(900_000)
  const err = watchErrors(page)
  await signIn(page)
  // Own the budget and clock; earlier specs may have disabled auto-pay or already analysed the coffee.
  await resetDemo(page)
  await page.reload()
  const seed = JSON.parse(await readFile(new URL('../../../services/sim-world/data/demo/living_demo.json', import.meta.url), 'utf8')) as {
    morning: { template_id: string | null; invoice_id: string }[]
  }
  const coffeeSeed = seed.morning.find((item) => item.template_id === 'BRD_01_COFFEE_26M5')!
  const seededCoffee = await apiGet<ApiInvoice>(page, `/m/invoices/${coffeeSeed.invoice_id}`)
  expect(seededCoffee.vendor_name).toBeTruthy()
  expect(seededCoffee.vendor_id).toBeTruthy()
  // Reserve the allowance for coffee while T18 analyses the whole morning batch.
  await signMandateMode(page, 'auto_pay', { onlyVendor: seededCoffee.vendor_name! })
  expect(await apiGet<Mandate>(page, '/m/mandate')).toMatchObject({ mode: 'auto_pay', auto_pay_vendor_ids: [seededCoffee.vendor_id] })
  const [coffee] = await scenario(page, 'BRD_01_COFFEE_26M5')
  const path = `/m/invoices/${coffee.invoice_id}`
  // A schedule due today is paid by core-worker on its next tick; only a later schedule leaves "pay now" to click.
  await expect.poll(async () => { const i = await apiGet<ApiInvoice>(page, path); return i.status === 'paid' || i.allowed_actions.includes('pay_now') }, { timeout: Number(process.env.E2E_PAYMENT_TIMEOUT_MS ?? 600_000), intervals: [2_000, 5_000], message: `BRD_01 is scheduled by the mandate; the live agent produced ${coffee.status}/${coffee.severity}: ${coffee.reason_codes.join(', ')}` })
    .toBe(true)
  const invoice = await apiGet<ApiInvoice>(page, path)
  expect(invoice.approval).toMatchObject({ method: 'mandate' })
  if (invoice.status !== 'paid') {
    const pane = await openInvoice(page, invoice.vendor_name!, invoice.number, invoice.invoice_id)
    await pane.getByRole('button', { name: 'Trả ngay hôm nay' }).click()
  }
  await expect.poll(async () => (await apiGet<ApiInvoice>(page, path)).status, { timeout: 180_000, intervals: [2_000, 5_000] }).toBe('paid')

  const history = await apiGet<InvoiceTraceData>(page, `${path}/trace`)
  const gate = history.items.filter((step) => step.actor === 'Cổng thanh toán PayMatch').map((step) => step.description)
  expect(gate).toEqual(expect.arrayContaining(['Tạo lệnh chi', 'Đã chi tiền']))
  expect(history.items.some((step) => step.investigation)).toBe(true)
  await page.reload()
  const paid = await openInvoice(page, invoice.vendor_name!, invoice.number, invoice.invoice_id)
  await paid.getByRole('button', { name: /Truy vết/ }).click()
  await expect(paid.getByRole('button', { name: `Truy vết (${history.items.length} bước)` })).toBeVisible()
  for (const step of history.items) await expect(paid.getByText(step.description, { exact: true }).first()).toBeVisible()
  await shot(page, '10-coffee-trace-paid')
  err.expectNone()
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
