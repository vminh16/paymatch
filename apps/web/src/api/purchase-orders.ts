import { http } from './http'

export type GoodsReceipt = { goods_receipt_id: string; confirmed_by: string; confirmed_at: string }
export type PurchaseOrderDetail = {
  purchase_order_id: string
  vendor_id: string
  store_id: string
  lines: { sku: string; quantity: string; unit_price: string }[]
  total_vnd: number
  status: 'open' | 'received' | 'closed' | 'cancelled'
  goods_receipts: GoodsReceipt[]
}

export const getPurchaseOrder = (id: string) => http<PurchaseOrderDetail>(`/m/purchase-orders/${id}`)

export const confirmGoodsReceipt = ({ purchase_order_id, store_id, lines }: PurchaseOrderDetail) =>
  http<GoodsReceipt>('/m/goods-receipts', {
    body: { purchase_order_id, store_id, lines: lines.map(({ sku, quantity }) => ({ sku, quantity_received: quantity })) },
    headers: { 'Idempotency-Key': crypto.randomUUID() },
  })
