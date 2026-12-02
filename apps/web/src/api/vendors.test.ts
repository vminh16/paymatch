import { afterEach, expect, it, vi } from 'vitest'
import { registerInvoiceVendor } from './vendors'
import { createPurchaseOrder } from './purchase-orders'

afterEach(() => vi.unstubAllGlobals())

it.each([200, 201])('registers invoice vendor with contact only and accepts %i', async (status) => {
  const fetch = vi.fn().mockResolvedValue(Response.json({ vendor_id: 'ven_registered' }, { status }))
  vi.stubGlobal('fetch', fetch)
  await expect(registerInvoiceVendor('inv_source', '0901234567', 'owner@example.com', 'registration-key')).resolves.toEqual({ vendor_id: 'ven_registered' })
  const [path, init] = fetch.mock.calls[0]
  expect(path).toBe('/m/vendors')
  expect(JSON.parse(init.body)).toEqual({ invoice_id: 'inv_source', phone_on_file: '0901234567', email: 'owner@example.com' })
  expect(init.headers['Idempotency-Key']).toBe('registration-key')
})

it('creates an order with SKU and quantities only, leaving contract pricing to core', async () => {
  const fetch = vi.fn().mockResolvedValue(Response.json({ purchase_order_id: 'po_new' }, { status: 201 }))
  vi.stubGlobal('fetch', fetch)
  const body = { vendor_id: 'ven_registered', store_id: 'sto_1', lines: [{ sku: 'first', quantity: '2' }, { sku: 'second', quantity: '3' }] }
  await createPurchaseOrder(body, 'po-key')
  expect(fetch.mock.calls[0][0]).toBe('/m/purchase-orders')
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual(body)
  expect(fetch.mock.calls[0][1].headers['Idempotency-Key']).toBe('po-key')
})
