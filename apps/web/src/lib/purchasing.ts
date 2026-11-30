import type { GoodsReceipt, PurchaseOrder } from '../api/types'

export type ReceiptState = 'waiting' | 'complete' | 'short'

export function receivedQty(po: PurchaseOrder, receipts: GoodsReceipt[], sku: string): number {
  return receipts
    .filter((r) => r.purchase_order_id === po.purchase_order_id)
    .flatMap((r) => r.lines)
    .filter((l) => l.sku === sku)
    .reduce((sum, l) => sum + Number(l.quantity_received), 0)
}

// No receipt yet → waiting; every line covered → complete; otherwise the store got less than ordered.
export function receiptState(po: PurchaseOrder, receipts: GoodsReceipt[]): ReceiptState {
  if (!receipts.some((r) => r.purchase_order_id === po.purchase_order_id)) return 'waiting'
  return po.lines.every((l) => receivedQty(po, receipts, l.sku) >= Number(l.quantity)) ? 'complete' : 'short'
}
