import { afterEach, expect, it, vi } from 'vitest'
import { ApiError } from './http'
import { uploadInvoice } from './invoices'

afterEach(() => vi.unstubAllGlobals())

it.each([202, 200])('uploads the file as multipart and accepts HTTP %i', async (status) => {
  const response = { invoice_id: 'inv_demo', job_id: 'job_demo', status: 'investigating' }
  const fetch = vi.fn<(path: string, init: RequestInit) => Promise<Response>>()
    .mockResolvedValue(Response.json(response, { status }))
  vi.stubGlobal('fetch', fetch)
  const file = new File(['<HDon/>'], 'invoice.xml', { type: 'application/xml' })

  await expect(uploadInvoice(file, file.name)).resolves.toEqual(response)

  expect(fetch).toHaveBeenCalledTimes(1)
  const [path, init] = fetch.mock.calls[0]
  expect(path).toBe('/m/invoices:upload')
  expect(init.method).toBe('POST')
  expect(init.body).toBeInstanceOf(FormData)
  const part = (init.body as FormData).get('file')
  expect(part).toBeInstanceOf(File)
  expect(part).toMatchObject({ name: file.name, size: file.size, type: file.type })
  const headers = new Headers(init.headers)
  expect(headers.get('Content-Type')).toBeNull()
  expect(headers.get('Idempotency-Key')).toMatch(/^[0-9a-f-]{36}$/)
})

it('surfaces the duplicate invoice problem detail', async () => {
  const detail = 'Hóa đơn (MST 0999010001, ký hiệu 1C26TTN, số 1425) đã tồn tại với nội dung file khác.'
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({
    code: 'DUPLICATE_INVOICE',
    detail,
  }, { status: 409 })))

  const result = uploadInvoice(new Blob(['<HDon/>'], { type: 'application/xml' }), 'duplicate.xml')
  await expect(result).rejects.toBeInstanceOf(ApiError)
  await expect(result).rejects.toMatchObject({ status: 409, code: 'DUPLICATE_INVOICE', message: detail })
})

it('resolves arbitrary line refs and preserves document pointers without guessing a field', async () => {
  const { toInvoiceView } = await import('./invoices')
  const { INVOICES } = await import('../test/api-fixtures')
  const inv = structuredClone(INVOICES.inv_cups_0412.invoice)
  inv.lines[0].line_id = 'arbitrary-line'
  inv.lines[0].position = 7
  const finding = { ...INVOICES.inv_cups_0412.findings[0], evidence: [
    { kind: 'invoice_line' as const, ref_id: 'arbitrary-line', tool_call_id: 't' },
    { kind: 'invoice_document' as const, ref_id: inv.document.document_id, tool_call_id: 't' },
    { kind: 'invoice_line' as const, ref_id: 'missing', tool_call_id: 't' },
  ] }
  const view = toInvoiceView(inv, [finding])
  expect(view.findings[0].evidence).toEqual(expect.arrayContaining([
    expect.objectContaining({ anchor: { line: 7 } }),
    expect.objectContaining({ anchor: { document: true } }),
  ]))
  expect(view.findings[0].evidence.filter(e => e.anchor?.line)).toHaveLength(1)
  expect(view.parsed.total_vnd).toBe(inv.total_vnd)
  expect(view.parsed.lines[0].name).toBe(inv.lines[0].name.text)
})
