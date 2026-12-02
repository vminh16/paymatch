import { http } from './http'

export type ProposedAccount = { bank_code: string; account_number: string; account_name: string }
export type CallbackResult = 'confirmed' | 'not_reachable' | 'denied_by_vendor'

export type VendorAccount = {
  vendor_account_id: string
  account_name: string
  kind: 'bank_account' | 'card_merchant'
  status: 'verified' | 'escrow_only' | 'retired'
  bank_code: string | null
  bank_name: string | null
  account_number_masked: string | null
}

export type VendorContract = { status: 'draft' | 'active' | 'ended'; valid_from: string; valid_to: string | null; items: { sku: string; name: string; pack_spec: string; unit_price: string }[] }
export type VendorDetail = { contracts?: VendorContract[]; name: string; phone_on_file_masked: string; accounts: VendorAccount[] }
export type VendorVerification = {
  verification_id: string
  target_status: 'verified' | 'escrow_only'
  status: 'pending' | 'approved' | 'rejected'
  proposed_account: ProposedAccount
  callback: { result: CallbackResult } | null
}

const vendorPath = (id: string) => `/m/vendors/${id}`
const verificationPath = (id: string) => `/m/vendor-verifications/${id}`
const actionHeaders = () => ({ 'Idempotency-Key': crypto.randomUUID() })

export const getVendor = (id: string) => http<VendorDetail>(vendorPath(id))

export async function getVerification(vendorId: string, match: (v: VendorVerification) => boolean): Promise<VendorVerification | null> {
  const params = new URLSearchParams({ vendor_id: vendorId })
  while (true) {
    const { items, next_cursor } = await http<{ items: VendorVerification[]; next_cursor: string | null }>(`/m/vendor-verifications?${params}`)
    const verification = items.find(match)
    if (verification || !next_cursor) return verification ?? null
    params.set('cursor', next_cursor)
  }
}

export const getLatestAccountChange = (vendorId: string) =>
  getVerification(vendorId, (item) => item.target_status === 'verified' && item.status !== 'approved')

export const getPendingEscrowAccount = (vendorId: string) =>
  getVerification(vendorId, (item) => item.target_status === 'escrow_only' && item.status === 'pending')

export const createAccountChange = (vendorId: string, invoiceId: string, proposed_account: ProposedAccount, target_status: VendorVerification['target_status'] = 'verified') =>
  http<VendorVerification>(`${vendorPath(vendorId)}/account-changes`, {
    body: { target_status, proposed_account, origin: { kind: 'invoice', ref_id: invoiceId } },
    headers: actionHeaders(),
  })

export const recordVendorCallback = (id: string, result: CallbackResult) =>
  http<VendorVerification>(`${verificationPath(id)}:record-callback`, { body: { result }, headers: actionHeaders() })

export const rejectVendorVerification = (id: string, note: string) =>
  http<VendorVerification>(`${verificationPath(id)}:reject`, { body: { note }, headers: actionHeaders() })

// evidence_note is part of the signed payload, so preview and approve must carry the same one.
export const previewVendorVerification = (id: string, evidence_note?: string) =>
  http<{ action_hash: string }>('/m/step-up-previews', {
    body: { action: 'approve_vendor_verification', resource_id: id, payload: evidence_note === undefined ? {} : { evidence_note } },
  })

export const approveVendorVerification = (id: string, auth_proof: string, evidence_note?: string) =>
  http<{ verification: VendorVerification; account: VendorAccount }>(`${verificationPath(id)}:approve`, {
    body: evidence_note === undefined ? { auth_proof } : { auth_proof, evidence_note }, headers: actionHeaders(),
  })

export const registerInvoiceVendor = (invoice_id: string, phone_on_file: string, email?: string, idempotencyKey: string = crypto.randomUUID()) =>
  http<{ vendor_id: string }>('/m/vendors', {
    body: { invoice_id, phone_on_file, ...(email ? { email } : {}) }, headers: { 'Idempotency-Key': idempotencyKey },
  })
