import { http } from './http'

export type ProposedAccount = { bank_code: string; account_number: string; account_name: string }
export type CallbackResult = 'confirmed' | 'not_reachable' | 'denied_by_vendor'

type VendorAccount = {
  vendor_account_id: string
  kind: 'bank_account' | 'card_merchant'
  status: 'verified' | 'escrow_only' | 'retired'
  bank_code: string | null
  bank_name: string | null
  account_number_masked: string | null
}

export type VendorDetail = { name: string; phone_on_file_masked: string; accounts: VendorAccount[] }
type VendorVerification = {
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

export async function getLatestAccountChange(vendorId: string): Promise<VendorVerification | null> {
  const params = new URLSearchParams({ vendor_id: vendorId })
  while (true) {
    const { items, next_cursor } = await http<{ items: VendorVerification[]; next_cursor: string | null }>(`/m/vendor-verifications?${params}`)
    const verification = items.find((item) => item.target_status === 'verified' && item.status !== 'approved')
    if (verification || !next_cursor) return verification ?? null
    params.set('cursor', next_cursor)
  }
}

export const createAccountChange = (vendorId: string, invoiceId: string, proposed_account: ProposedAccount) =>
  http<VendorVerification>(`${vendorPath(vendorId)}/account-changes`, {
    body: { target_status: 'verified', proposed_account, origin: { kind: 'invoice', ref_id: invoiceId } },
    headers: actionHeaders(),
  })

export const recordVendorCallback = (id: string, result: CallbackResult) =>
  http<VendorVerification>(`${verificationPath(id)}:record-callback`, { body: { result }, headers: actionHeaders() })

export const rejectVendorVerification = (id: string, note: string) =>
  http<VendorVerification>(`${verificationPath(id)}:reject`, { body: { note }, headers: actionHeaders() })

export const previewVendorVerification = (id: string) =>
  http<{ action_hash: string }>('/m/step-up-previews', {
    body: { action: 'approve_vendor_verification', resource_id: id, payload: {} },
  })

export const approveVendorVerification = (id: string, auth_proof: string) =>
  http<{ verification: VendorVerification; account: VendorAccount }>(`${verificationPath(id)}:approve`, {
    body: { auth_proof }, headers: actionHeaders(),
  })
