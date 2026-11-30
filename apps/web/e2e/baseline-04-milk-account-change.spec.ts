import { readFile } from 'node:fs/promises'
import { expect, test, type Page } from '@playwright/test'
import type { ApiFinding, ApiInvoice, ApiInvoiceSummary } from '../src/api/invoices'
import type { CallbackResult, ProposedAccount, VendorDetail } from '../src/api/vendors'
import { unlockOf } from '../src/lib/unlock'
import { apiGet, openInvoice, shot, signIn, stepUp, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })
test.describe.configure({ timeout: 120_000 })

// Baseline F12 (sandbox-demo.md §2): Sữa Đồng Xanh, red (account change via Zalo + urgency) -> call the number on file ->
// step-up to update the registry -> re-investigation -> yellow -> approve -> paid to the NEW account.
// shortcut: still drives the sandbox invoices; restore against the merchant API at wiring step 7.
test.fixme('F12 milk: red -> verified call -> step-up -> re-investigation -> yellow -> approve -> paid to new account', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  const pane = await openInvoice(page, 'Sữa Đồng Xanh', '0001180')
  const head = pane.locator('div.flex-1 > div').first()
  await expect(head.getByText('Đỏ', { exact: true })).toBeVisible()
  await expect(head.getByText('Bị khóa', { exact: true })).toBeVisible()
  // Red invoice: there is no Approve button at all, only the unlock path and Reject.
  await expect(pane.getByRole('button', { name: /^Duyệt/ })).toHaveCount(0)
  await expect(pane.getByText('Vietcombank 0071001234', { exact: true })).toBeVisible()
  await expect(pane.getByText('ACB 2468135791, CONG TY CP SUA DONG XANH', { exact: true })).toBeVisible()
  await expect(pane.getByText('Gọi số lưu trong hợp đồng: 0908765432')).toBeVisible()
  await shot(page, '07-milk-red-unlock')

  await pane.getByRole('button', { name: 'Người bán xác nhận có đổi tài khoản' }).click()
  await pane.getByRole('button', { name: 'Xác thực đổi tài khoản' }).click()
  await expect(pane.getByText(/đổi tài khoản nhận của Sữa Đồng Xanh sang ACB 2468135791/)).toBeVisible()
  await shot(page, '07-milk-stepup')
  await stepUp(page, pane)

  // Re-investigation runs ~5-6 s in the sandbox (job events 1.1 s apart); the pane lists the bots as they take turns.
  await expect(head.getByText('Đang điều tra', { exact: true })).toBeVisible()
  await expect(pane.getByText(/Kế toán trưởng giao việc cho \d bot/)).toBeVisible()
  await shot(page, '07-milk-investigating-start')
  await page.waitForTimeout(2200)
  await shot(page, '07-milk-investigating-mid')
  await expect(head.getByText('Chờ duyệt', { exact: true })).toBeVisible({ timeout: 15000 })
  await expect(head.getByText('Vàng', { exact: true })).toBeVisible()
  await expect(pane.getByText('33.480.000đ lớn hơn hạn mức tự chi 30.000.000đ')).toBeVisible()
  await shot(page, '07-milk-yellow-pending')

  await pane.getByRole('button', { name: 'Duyệt 33.480.000đ' }).click()
  await expect(pane.getByText('ACB ••••••5791')).toBeVisible() // payee now comes from the updated registry
  await expect(pane.getByText('Vượt hạn mức tự chi 30.000.000đ mỗi hóa đơn.')).toBeVisible()
  await pane.getByRole('button', { name: 'Xác thực và duyệt' }).click()
  await stepUp(page, pane)
  await expect(head.getByText('Đã xếp lịch', { exact: true })).toBeVisible()
  await pane.getByRole('button', { name: 'Trả ngay hôm nay' }).click()
  await expect(head.getByText('Đã chi', { exact: true })).toBeVisible({ timeout: 15000 })
  const receipt = pane.getByRole('region', { name: 'Biên nhận chi tiền' })
  await expect(receipt).toContainText('Đã chi 33.480.000đ')
  await expect(receipt).toContainText('ACB 2468135791')
  await expect(receipt).toContainText('Số dư sau148.520.000đ') // 182.000.000 - 33.480.000
  await page.waitForTimeout(400)
  await shot(page, '07-milk-paid-receipt')
  err.expectNone()
})

const verifiedBankAccounts = (vendor: VendorDetail) =>
  vendor.accounts.filter((account) => account.kind === 'bank_account' && account.status === 'verified')

async function findBlockedAccountChange(page: Page, messageId?: string) {
  const query = new URLSearchParams({ status: 'blocked', severity: 'red', reason_code: 'PAYEE_CHANGE_REQUEST', limit: '200' })
  while (true) {
    const { items, next_cursor } = await apiGet<{ items: ApiInvoiceSummary[]; next_cursor: string | null }>(page, `/m/invoices?${query}`)
    for (const { invoice_id, vendor_id, reason_codes } of items) {
      if (!vendor_id || unlockOf(reason_codes) !== 'account_change') continue
      const invoice = await apiGet<ApiInvoice>(page, `/m/invoices/${invoice_id}`)
      if (messageId && !invoice.untrusted.messages.some((message) => message.message_id === messageId)) continue
      const vendorPath = `/m/vendors/${vendor_id}`
      const vendor = await apiGet<VendorDetail>(page, vendorPath)
      if (verifiedBankAccounts(vendor).length) return { invoice, vendor, vendorId: vendor_id, vendorPath }
    }
    if (!next_cursor) return null
    query.set('cursor', next_cursor)
  }
}

type Verification = {
  verification_id: string
  target_status: 'verified' | 'escrow_only'
  status: 'pending' | 'approved' | 'rejected'
  origin: { kind: string; ref_id: string }
  proposed_account: ProposedAccount
  callback: { result: CallbackResult } | null
}

async function latestAccountChange(page: Page, vendorId: string) {
  const query = new URLSearchParams({ vendor_id: vendorId })
  query.append('status', 'pending')
  query.append('status', 'rejected')
  while (true) {
    const { items, next_cursor } = await apiGet<{ items: Verification[]; next_cursor: string | null }>(page, `/m/vendor-verifications?${query}`)
    const verification = items.find((item) => item.target_status === 'verified')
    if (verification || !next_cursor) return verification
    query.set('cursor', next_cursor)
  }
}

test('F12 live: vendor denies the account change and keeps the verified bank account', async ({ page }) => {
  test.skip(process.env.E2E_LIVE_AGENT !== '1', 'needs the live agent (set E2E_LIVE_AGENT=1)')
  test.setTimeout(660_000)
  const err = watchErrors(page)
  await signIn(page)

  let target = await findBlockedAccountChange(page)
  if (!target) {
    const sent = await page.request.post('/sim/scenario/invoices:send', { data: { template_id: 'SCAM_BEC_EMAIL_DOMAIN' } })
    await expect(sent).toBeOK()
    const { message_id } = await sent.json() as { message_id: string }
    expect(message_id).toBeTruthy()
    await expect.poll(async () => {
      target = await findBlockedAccountChange(page, message_id)
      return Boolean(target)
    }, { timeout: 600_000, intervals: [2_000, 5_000, 10_000], message: 'BEC invoice is blocked with PAYEE_CHANGE_REQUEST' }).toBe(true)
  }
  if (!target) throw new Error('Blocked F12 invoice not found')
  const { invoice, vendor, vendorId, vendorPath } = target
  const previous = await latestAccountChange(page, vendorId)
  test.skip(previous?.status === 'rejected', 'F12 verification already rejected; reseed with make up')

  // Merchant evidence supplies the requested number. The sim fixture maps it to a bank code.
  const { external_bank_accounts: bankAccounts } = JSON.parse(await readFile(
    new URL('../../../services/sim-world/data/demo/wallets.json', import.meta.url), 'utf8',
  )) as { external_bank_accounts: Pick<ProposedAccount, 'bank_code' | 'account_number'>[] }
  const findings = await apiGet<ApiFinding[]>(page, `/m/invoices/${invoice.invoice_id}/findings`)
  const messageRefs = findings.filter((finding) => finding.reason_codes.includes('PAYEE_CHANGE_REQUEST'))
    .flatMap((finding) => finding.evidence.filter((evidence) => evidence.kind === 'message').map((evidence) => evidence.ref_id))
  const citedMessages = invoice.untrusted.messages.filter((message) => messageRefs.includes(message.message_id))
  const messages = citedMessages.length ? citedMessages : invoice.untrusted.messages
  const messageNumbers = messages.flatMap((message) => message.body.text.match(/\b\d+\b/g) ?? [])
  const requested = bankAccounts.find((account) => messageNumbers.includes(account.account_number))
    ?? bankAccounts.find((account) => account.account_number === invoice.untrusted.seller_bank_account?.number)
  if (!requested) throw new Error(`No requested account in the invoice evidence matches the demo bank fixture for ${invoice.invoice_id}`)
  const proposed = { bank_code: requested.bank_code, account_number: requested.account_number, account_name: vendor.name }

  const pane = await openInvoice(page, invoice.vendor_name ?? vendor.name, invoice.number, invoice.invoice_id)
  await expect(pane.getByText('Đỏ', { exact: true })).toBeVisible()
  await expect(pane.getByText('Bị khóa', { exact: true })).toBeVisible()
  let verification = previous
  if (verification) {
    expect(verification.origin).toMatchObject({ kind: 'invoice', ref_id: invoice.invoice_id })
    expect(verification.proposed_account).toMatchObject(proposed)
  } else {
    await pane.getByLabel('Mã ngân hàng').fill(proposed.bank_code)
    await pane.getByLabel('Số tài khoản').fill(proposed.account_number)
    await pane.getByLabel('Tên chủ tài khoản').fill(proposed.account_name)
    const [created] = await Promise.all([
      page.waitForResponse((response) => response.url().endsWith(`${vendorPath}/account-changes`) && response.request().method() === 'POST'),
      pane.getByRole('button', { name: 'Ghi nhận yêu cầu đổi tài khoản' }).click(),
    ])
    expect(created.status()).toBe(201)
    verification = await created.json() as Verification
  }

  if (verification.callback?.result !== 'denied_by_vendor') {
    await pane.getByRole('button', { name: 'Người bán nói không hề yêu cầu đổi' }).click()
  }
  await expect(pane.getByText(/Người bán không yêu cầu đổi: tin nhắn là giả mạo/)).toBeVisible()
  await pane.getByRole('button', { name: 'Ghi nhận và giữ tài khoản cũ' }).click()
  await expect(pane.getByText(/Bạn đã không chấp nhận tài khoản mới/)).toBeVisible()
  await expect(pane.getByText('Bị khóa', { exact: true })).toBeVisible()

  const rejected = await apiGet<Verification>(page, `/m/vendor-verifications/${verification.verification_id}`)
  expect(rejected).toMatchObject({ status: 'rejected', callback: { result: 'denied_by_vendor' } })
  expect(verifiedBankAccounts(await apiGet<VendorDetail>(page, vendorPath))).toEqual(verifiedBankAccounts(vendor))
  await shot(page, '30-account-change-rejected')
  err.expectNone()
})

// shortcut: still drives the sandbox invoices; restore against the merchant API at wiring step 7.
test.fixme('F12 branch: vendor not reachable -> warning, invoice stays red', async ({ page }) => {
  await signIn(page)
  const pane = await openInvoice(page, 'Sữa Đồng Xanh', '0001180')
  await pane.getByRole('button', { name: 'Không liên lạc được' }).click()
  await expect(pane.getByText('Lần gọi trước không liên lạc được. Gọi lại trước khi làm gì tiếp.')).toBeVisible()
  await expect(pane.getByRole('button', { name: 'Xác thực đổi tài khoản' })).toHaveCount(0)
  await expect(pane.locator('div.flex-1 > div').first().getByText('Bị khóa', { exact: true })).toBeVisible()
})
