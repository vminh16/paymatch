import { describe, expect, it } from 'vitest'
import type { GoodsReceipt, PurchaseOrder } from '../api/types'
import { receiptState, receivedQty } from './purchasing'

const po: PurchaseOrder = {
  purchase_order_id: 'po_1', vendor_id: 'ven_1', vendor_name: 'NCC', store_id: 'sto_1', store_name: 'Quán 1', total_vnd: 0, status: 'open', created_at: '',
  lines: [{ sku: 'A', name: 'A', quantity: '10.000000', unit_price: '1' }, { sku: 'B', name: 'B', quantity: '5', unit_price: '1' }],
}
const gr = (purchase_order_id: string, lines: GoodsReceipt['lines']): GoodsReceipt => ({ goods_receipt_id: 'gr', purchase_order_id, store_id: 'sto_1', lines, confirmed_at: '' })

describe('receiptState', () => {
  it('is waiting with no receipt for this order', () => expect(receiptState(po, [gr('po_other', [{ sku: 'A', quantity_received: '10' }])])).toBe('waiting'))
  it('adds up partial receipts', () => {
    const receipts = [gr('po_1', [{ sku: 'A', quantity_received: '6' }, { sku: 'B', quantity_received: '5' }]), gr('po_1', [{ sku: 'A', quantity_received: '4' }])]
    expect(receivedQty(po, receipts, 'A')).toBe(10)
    expect(receiptState(po, receipts)).toBe('complete')
  })
  it('is short when any line got less than ordered', () => expect(receiptState(po, [gr('po_1', [{ sku: 'A', quantity_received: '10' }, { sku: 'B', quantity_received: '3' }])])).toBe('short'))
})
