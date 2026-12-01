import { useQuery } from '@tanstack/react-query'
import { getPurchaseOrder } from '../api/purchase-orders'
import { operationMessage } from '../api/operation-errors'
import { receivedQty, receiptState } from '../lib/purchasing'
import { quantity, vnd } from '../lib/format'
import { Button } from './ui/button'
import { ActionFeedback } from './ui/action-feedback'

const RECEIPT = { waiting: 'Chờ nhận hàng', short: 'Nhận thiếu', complete: 'Đã nhận đủ' }
const STATUS = { open: 'Đang mở', received: 'Đã nhận hàng', closed: 'Đã đóng', cancelled: 'Đã hủy' }

export function PurchaseOrderContextCard({ purchaseOrderId, onOpen }: { purchaseOrderId: string; onOpen: () => void }) {
  const order = useQuery({ queryKey: ['purchase-order', purchaseOrderId], queryFn: () => getPurchaseOrder(purchaseOrderId), retry: false })
  const po = order.data
  return <article aria-label="Đơn nhập hàng trong cuộc trò chuyện" className="mb-4 rounded-xl border border-line bg-surface p-4 text-sm">
    <h2 className="font-semibold">Đơn nhập hàng</h2>
    {order.isPending ? <p role="status">Đang tải đơn nhập hàng…</p> : order.error ? <>
      <ActionFeedback message={operationMessage(order.error, 'read')} />
      <Button onClick={() => order.refetch()}>Thử tải lại đơn nhập hàng</Button>
    </> : po && <>
      <p className="break-words font-medium">{po.vendor_name}</p>
      <p className="break-words text-muted">{po.store_name} · {vnd(po.total_vnd)}</p>
      <p>{STATUS[po.status]} · {RECEIPT[receiptState(po, po.goods_receipts)]}</p>
      <ul className="my-2 space-y-1">{po.lines.map((line) => <li key={line.sku} className="break-words">
        {line.name} · Đặt {quantity(line.quantity)} · Đã nhận {quantity(String(receivedQty(po, po.goods_receipts, line.sku)))}
      </li>)}</ul>
      <Button size="sm" variant="outline" onClick={onOpen}>Mở chi tiết đơn nhập hàng</Button>
    </>}
  </article>
}
