import type { InvoiceStatus } from '../api/types'
import type {
  AdjustmentRequest, Approval, ContractItem, CrossAlert, Escrow, GoodsReceipt, Invoice, Job, LedgerEntry, Mandate,
  ExpenseRecord, PaymentIntent, PurchaseOrder, SandboxNotification, Store, Suspension, User, Vendor, VendorAccount, VendorVerification,
} from './model'

// One audit row per state change; the trace view reads these (events.md names).
export type TraceEvent = {
  seq: number
  at: string
  event: string
  actor: 'owner' | 'store_manager' | 'core' | 'gate' | 'rail' | 'bot' | 'momo'
  invoice_id: string | null
  purchase_order_id?: string | null
  from?: InvoiceStatus
  to?: InvoiceStatus
  detail: string
}

export type SandboxState = {
  tenant: { name: string; tax_id: string; address: string }
  users: User[]
  // Stand-in for MoMo ID: phone + password pairs the simulated identity provider accepts.
  logins: { phone: string; password: string; user_id: string }[]
  today: string
  balance_vnd: number
  platform: { per_invoice_vnd: number; per_day_vnd: number }
  kill_switch: boolean
  stores: Store[]
  vendors: Vendor[]
  accounts: VendorAccount[]
  contract: ContractItem[]
  taxRiskList: string[]
  crossAlerts: CrossAlert[]
  invoices: Invoice[]
  jobs: Job[]
  approvals: Approval[]
  intents: PaymentIntent[]
  escrows: Escrow[]
  ledger: LedgerEntry[]
  purchaseOrders: PurchaseOrder[]
  receipts: GoodsReceipt[]
  verifications: VendorVerification[]
  mandates: Mandate[] // history, last = current
  suspensions: Suspension[]
  notifications: SandboxNotification[]
  adjustments: AdjustmentRequest[]
  expenses: ExpenseRecord[]
  bulkPreviews: { preview_id: string; mandate_version: number; action_hash: string; items: { invoice_id: string; intent_hash: string; eligible: boolean; excluded_reason: string | null; amount_vnd: number }[]; expires_at: number }[]
  challenges: { challenge_id: string; action_hash: string; otp: string; expires_at: number; verified: boolean }[]
  usedJti: string[]
  trace: TraceEvent[]
  seq: number
}

export const mandateOf = (s: SandboxState) => s.mandates[s.mandates.length - 1]
