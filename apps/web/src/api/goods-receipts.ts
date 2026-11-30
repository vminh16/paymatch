import { useIsMutating, useMutation, useQueryClient } from '@tanstack/react-query'
import { readSession } from '../lib/session'
import { uncertainWrite } from './operation-errors'
import { confirmGoodsReceipt, type GoodsReceipt, type PurchaseOrder, type PurchaseOrderDetail } from './purchase-orders'

// One Idempotency-Key per (user, purchase order), kept in sessionStorage until the outcome is known,
// so a retry after a lost response or a reload cannot record the receipt twice.
const storageKey = (userId: string, purchaseOrderId: string) => `paymatch.goods-receipt-key.${userId}.${purchaseOrderId}`

type Attempt = { order: PurchaseOrder; userId: string; token: string; storage: string; key: string }

function capture(order: PurchaseOrder): Attempt {
  const session = readSession()
  const userId = session?.user.user_id ?? ''
  const storage = storageKey(userId, order.purchase_order_id)
  let key = sessionStorage.getItem(storage)
  if (!key) {
    key = crypto.randomUUID()
    sessionStorage.setItem(storage, key)
  }
  return { order, userId, token: session?.session_jwt ?? '', storage, key }
}

// Forgets only the key this attempt used; a newer attempt's key stays.
const forget = ({ storage, key }: Attempt) => { if (sessionStorage.getItem(storage) === key) sessionStorage.removeItem(storage) }
const sameSession = (a: Attempt) => readSession()?.session_jwt === a.token

export const forgetReceiptKey = (purchaseOrderId: string) =>
  sessionStorage.removeItem(storageKey(readSession()?.user.user_id ?? '', purchaseOrderId))

const withReceipt = (list: GoodsReceipt[], receipt: GoodsReceipt) =>
  [receipt, ...list.filter((r) => r.goods_receipt_id !== receipt.goods_receipt_id)]

export function useConfirmGoodsReceipt(purchaseOrderId: string, alsoInvalidate: () => Promise<unknown> = async () => {}) {
  const qc = useQueryClient()
  // Keyed per (user, order): a pane opened again while an earlier mount's request hangs stays busy.
  const mutationKey = ['goods-receipt', purchaseOrderId]
  const userId = readSession()?.user.user_id ?? ''
  const inFlight = useIsMutating({ mutationKey, predicate: (m) => (m.state.variables as Attempt | undefined)?.userId === userId }) > 0
  const mutation = useMutation({
    mutationKey,
    mutationFn: (a: Attempt) => confirmGoodsReceipt(a.order, a.key),
    onSuccess: (receipt: GoodsReceipt, a) => {
      forget(a)
      // A late answer for another signed-in user must never land in this user's cache.
      if (!sameSession(a)) return
      // The returned receipt hides the button even if the refetch below fails.
      qc.setQueryData<PurchaseOrderDetail>(['purchase-order', purchaseOrderId], (old) => old && { ...old, status: 'received', goods_receipts: withReceipt(old.goods_receipts, receipt) })
      qc.setQueryData<GoodsReceipt[]>(['goods-receipts'], (old) => old && withReceipt(old, receipt))
    },
    onError: (error, a) => { if (!uncertainWrite(error)) forget(a) },
    onSettled: (_data, _error, a) => sameSession(a) ? Promise.all([
      qc.invalidateQueries({ queryKey: ['purchase-order', purchaseOrderId] }),
      qc.invalidateQueries({ queryKey: ['purchase-orders'] }),
      qc.invalidateQueries({ queryKey: ['goods-receipts'] }),
      alsoInvalidate(),
    ]) : undefined,
  })
  const isPending = mutation.isPending || inFlight
  return { ...mutation, isPending, mutate: (order: PurchaseOrder) => { if (!isPending) mutation.mutate(capture(order)) } }
}
