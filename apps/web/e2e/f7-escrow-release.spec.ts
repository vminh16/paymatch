import { randomUUID } from 'node:crypto'
import { expect, test, type Page } from '@playwright/test'
import type { ApprovalPreview } from '../src/api/decisions'
import type { EscrowPreview } from '../src/api/escrows'
import type { ApiInvoice } from '../src/api/invoices'
import type { PurchaseOrder } from '../src/api/types'
import type { VendorDetail } from '../src/api/vendors'
import { apiGet, openApprovalPreview, openInvoice, railPanel, rightPane, scenario, shot, signIn, stepUp, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })

const session = (page: Page) => page.evaluate(() => JSON.parse(sessionStorage.getItem('paymatch.session')!) as { session_jwt: string; momo_token: string })

// Step-up through the sim identity service exactly as the StepUp screen does, for the escrow set-up write.
async function authProof(page: Page, actionHash: string) {
  const { momo_token } = await session(page)
  const challenge = await (await page.request.post('/sim/identity/step-up-challenges', { data: { momo_token, action_hash: actionHash } })).json() as { challenge_id: string; demo_otp: string }
  const verified = await page.request.post(`/sim/identity/step-up-challenges/${challenge.challenge_id}:verify`, { data: { otp: challenge.demo_otp } })
  await expect(verified).toBeOK()
  return (await verified.json() as { auth_proof: string }).auth_proof
}

// Baseline F7 positive path on the live stack (template F7_ESCROW_DELIVERY): the owner holds an escrow for the Hương Việt
// order, the vendor's delivery invoice lands linked to that order, the owner approves it (escrow channel), the store
// manager confirms the goods and core releases the escrow, which pays the invoice.
test('F7: escrow held -> delivery invoice linked -> approve (escrow) -> goods received -> released -> paid', async ({ page, browser }) => {
  test.setTimeout(900_000)
  const err = watchErrors(page)
  await signIn(page)
  const { session_jwt } = await session(page)
  const auth = { Authorization: `Bearer ${session_jwt}` }

  const { items: vendors } = await apiGet<{ items: { vendor_id: string; name: string }[] }>(page, '/m/vendors?limit=200')
  const vendor = vendors.find((v) => /HƯƠNG VIỆT/i.test(v.name))!
  expect(vendor, 'Hương Việt in the vendor directory').toBeTruthy()
  const { items: orders } = await apiGet<{ items: PurchaseOrder[] }>(page, `/m/purchase-orders?vendor_id=${vendor.vendor_id}&status=open&limit=200`)
  const po = orders.find((o) => o.total_vnd === 8_800_000)!
  expect(po, 'the open 8,8 million syrup order from the seed').toBeTruthy()
  const detail = await apiGet<VendorDetail>(page, `/m/vendors/${vendor.vendor_id}`)
  const account = detail.accounts.find((a) => a.kind === 'bank_account' && a.status === 'verified')!
  const { today } = await apiGet<{ today: string }>(page, '/m/business-clock')
  const expiresOn = new Date(Date.parse(`${today}T00:00:00Z`) + 14 * 86_400_000).toISOString().slice(0, 10)

  const preview = await apiGet<EscrowPreview>(page, `/m/purchase-orders/${po.purchase_order_id}/escrow-preview?vendor_account_id=${account.vendor_account_id}&amount_vnd=${po.total_vnd}`)
  const created = await page.request.post('/m/escrows', {
    headers: { ...auth, 'Idempotency-Key': randomUUID() },
    data: { purchase_order_id: po.purchase_order_id, vendor_account_id: account.vendor_account_id, amount_vnd: po.total_vnd, expires_on: expiresOn, auth_proof: await authProof(page, preview.action_hash) },
  })
  expect(created.status(), await created.text()).toBe(201)
  const escrowId = (await created.json() as { escrow_id: string }).escrow_id
  await expect.poll(async () => (await apiGet<{ status: string }>(page, `/m/escrows/${escrowId}`)).status, { timeout: 60_000 }).toBe('held')

  const [landed] = await scenario(page, 'F7_ESCROW_DELIVERY')
  const path = `/m/invoices/${landed.invoice_id}`
  const invoice = await apiGet<ApiInvoice>(page, path)
  expect(invoice.purchase_order_id, 'ingest links the delivery invoice to the escrow-held order').toBe(po.purchase_order_id)
  expect(invoice.status, `F7_ESCROW_DELIVERY waits for approval; the live agent produced ${invoice.status}/${invoice.severity}`).toBe('pending_approval')

  const pane = await openInvoice(page, invoice.vendor_name!, invoice.number, invoice.invoice_id)
  const approval = await apiGet<ApprovalPreview>(page, `${path}/approval-preview`)
  expect(approval.channel).toBe('escrow')
  await openApprovalPreview(pane, approval)
  await pane.getByRole('button', { name: 'Xác thực và duyệt' }).click()
  await stepUp(page, pane)
  await expect.poll(async () => (await apiGet<ApiInvoice>(page, path)).status, { timeout: 60_000 }).toBe('approved')
  // D-ESCROW-AUTO: the escrow invoice is paid only by the release, never scheduled or paid by transfer.
  const approved = await apiGet<ApiInvoice>(page, path)
  expect(approved.allowed_actions).not.toContain('pay_now')
  expect(approved.allowed_actions).not.toContain('schedule')
  const seen = new Set<string>()
  const watch = setInterval(() => { void apiGet<ApiInvoice>(page, path).then((i) => seen.add(i.status)).catch(() => undefined) }, 2_000)
  await shot(page, '40-f7-approved-escrow')

  // The store manager confirms the goods on the purchasing pane.
  const manager = await (await browser.newContext({ baseURL: test.info().project.use.baseURL, viewport: { width: 1440, height: 900 } })).newPage()
  await signIn(manager, 'manager')
  const panel = await railPanel(manager, 'Nhập hàng')
  await panel.locator('section').filter({ hasText: 'Chờ nhận hàng' }).getByRole('button').filter({ hasText: po.vendor_name }).filter({ hasText: /8\.800\.000/ }).first().click()
  const poPane = rightPane(manager, 'Đơn nhập hàng')
  await poPane.getByRole('button', { name: 'Xác nhận đã nhận đủ hàng' }).click()
  await expect(poPane.getByText('Đã nhận đủ', { exact: true }).first()).toBeVisible({ timeout: 30_000 })
  await manager.context().close()

  await expect.poll(async () => (await apiGet<{ status: string }>(page, `/m/escrows/${escrowId}`)).status, { timeout: 180_000, intervals: [2_000, 5_000] }).toBe('released')
  await expect.poll(async () => (await apiGet<ApiInvoice>(page, path)).status, { timeout: 180_000, intervals: [2_000, 5_000] }).toBe('paid')
  clearInterval(watch)
  expect([...seen].filter((st) => st === 'scheduled' || st === 'auto_pay_eligible' || st === 'paying'), 'never scheduled or auto-paid').toEqual([])
  await page.reload()
  const paid = await openInvoice(page, invoice.vendor_name!, invoice.number, invoice.invoice_id)
  const receipt = paid.getByRole('region', { name: 'Biên nhận chi tiền' })
  await expect(receipt).toContainText('Đã chi 8.800.000')
  await expect(receipt).toContainText('Giải ngân từ cọc tạm giữ')
  await expect(receipt).toContainText(/Thời gian/)
  await shot(page, '41-f7-released-paid')
  err.expectNone()
})
