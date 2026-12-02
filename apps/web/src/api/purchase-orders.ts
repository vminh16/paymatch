import { http } from './http'
import type { ApiInvoiceSummary } from './invoices'
import type { GoodsReceipt, PurchaseOrder, VendorBrief } from './types'

export type { GoodsReceipt, PurchaseOrder }
export type PurchaseOrderDetail = PurchaseOrder & { goods_receipts: GoodsReceipt[]; invoices: ApiInvoiceSummary[] }

export async function listAll<T>(path: string): Promise<T[]> {
  const items: T[] = []
  let cursor: string | null = null
  do {
    const page: { items: T[]; next_cursor: string | null } = await http(`${path}${path.includes('?') ? '&' : '?'}limit=200${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`)
    items.push(...page.items)
    cursor = page.next_cursor
  } while (cursor)
  return items
}

export const listPurchaseOrders = () => listAll<PurchaseOrder>('/m/purchase-orders')
export const listGoodsReceipts = () => listAll<GoodsReceipt>('/m/goods-receipts')
export const listVendors = () => listAll<VendorBrief>('/m/vendors')
export const getPurchaseOrder = (id: string) => http<PurchaseOrderDetail>(`/m/purchase-orders/${id}`)

// The caller keeps idempotencyKey until the outcome is known, so a retry after a lost response cannot record twice.
export const confirmGoodsReceipt = ({ purchase_order_id, store_id, lines }: PurchaseOrder, idempotencyKey: string = crypto.randomUUID()) =>
  http<GoodsReceipt>('/m/goods-receipts', {
    body: { purchase_order_id, store_id, lines: lines.map(({ sku, quantity }) => ({ sku, quantity_received: quantity })) },
    headers: { 'Idempotency-Key': idempotencyKey },
  })

export const createPurchaseOrder = (body: { vendor_id: string; store_id: string; lines: { sku: string; quantity: string }[] }, idempotencyKey: string = crypto.randomUUID()) =>
  http<PurchaseOrder>('/m/purchase-orders', { body, headers: { 'Idempotency-Key': idempotencyKey } })
