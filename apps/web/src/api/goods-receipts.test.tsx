import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, expect, it, vi } from 'vitest'
import { saveSession } from '../lib/session'
import { receivedQty } from '../lib/purchasing'
import { useConfirmGoodsReceipt } from './goods-receipts'
import type { PurchaseOrderDetail } from './purchase-orders'

const PO: PurchaseOrderDetail = {
  purchase_order_id: 'po_1', vendor_id: 'ven_1', vendor_name: 'NCC', store_id: 'sto_1', store_name: 'Quán', total_vnd: 1,
  lines: [{ sku: 'ICE', name: 'Đá', quantity: '2.5', unit_price: '1' }], status: 'open', created_at: '2026-11-28T00:00:00Z', goods_receipts: [], invoices: [],
}
const RECEIPT = { goods_receipt_id: 'grn_1', purchase_order_id: 'po_1', store_id: 'sto_1', lines: [{ sku: 'ICE', quantity_received: '2.5' }], confirmed_at: '2026-11-28T01:00:00Z' }
const signIn = (user_id: string) => saveSession({ session_jwt: `jwt_${user_id}`, expires_at: '2099-01-01', user: { user_id, name: user_id, role: 'owner', store_ids: [] } })
const setup = (client: QueryClient) => renderHook(() => useConfirmGoodsReceipt('po_1'), {
  wrapper: ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
})
afterEach(() => { sessionStorage.clear(); vi.unstubAllGlobals() })

it('counts a replayed receipt once: 2.5 received stays 2.5', async () => {
  signIn('usr_a')
  const client = new QueryClient()
  client.setQueryData(['purchase-order', 'po_1'], { ...PO, goods_receipts: [RECEIPT] })
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response(JSON.stringify(RECEIPT), { status: 201 }))))
  const { result } = setup(client)
  act(() => result.current.mutate(PO))
  await waitFor(() => expect(result.current.isSuccess).toBe(true))
  const detail = client.getQueryData<PurchaseOrderDetail>(['purchase-order', 'po_1'])!
  expect(receivedQty(detail, detail.goods_receipts, 'ICE')).toBe(2.5)
})

it('drops a late answer for user A once user B is signed in and forgets only A’s key', async () => {
  signIn('usr_a')
  const client = new QueryClient()
  client.setQueryData(['purchase-order', 'po_1'], PO)
  let answer!: (r: Response) => void
  vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>((resolve) => { answer = resolve })))
  const { result } = setup(client)
  act(() => result.current.mutate(PO))
  await waitFor(() => expect(answer).toBeTypeOf('function'))
  expect(sessionStorage.getItem('paymatch.goods-receipt-key.usr_a.po_1')).toBeTruthy()
  sessionStorage.setItem('paymatch.goods-receipt-key.usr_b.po_1', 'key_b')
  signIn('usr_b')
  answer(new Response(JSON.stringify(RECEIPT), { status: 201 }))
  await waitFor(() => expect(result.current.isSuccess).toBe(true))
  expect(client.getQueryData<PurchaseOrderDetail>(['purchase-order', 'po_1'])!.goods_receipts).toEqual([])
  expect(sessionStorage.getItem('paymatch.goods-receipt-key.usr_a.po_1')).toBeNull()
  expect(sessionStorage.getItem('paymatch.goods-receipt-key.usr_b.po_1')).toBe('key_b')
})

it('a pane mounted again while the confirm hangs stays busy and sends nothing more', async () => {
  signIn('usr_a')
  const client = new QueryClient()
  client.setQueryData(['purchase-order', 'po_1'], PO)
  const fetch = vi.fn(() => new Promise<Response>(() => {}))
  vi.stubGlobal('fetch', fetch)
  const first = setup(client)
  act(() => first.result.current.mutate(PO))
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1))
  first.unmount()
  const again = setup(client)
  expect(again.result.current.isPending).toBe(true)
  act(() => again.result.current.mutate(PO))
  expect(fetch).toHaveBeenCalledTimes(1)
  signIn('usr_b')
  expect(setup(client).result.current.isPending).toBe(false)
})
