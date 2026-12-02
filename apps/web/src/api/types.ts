// Mirrors docs/05-api/schemas.md §9 (Conversation, Message). Replace with generated types once contracts/ exists.
export type BotId = string

export type Conversation = {
  conversation_id: string
  user_id: string
  title: string | null
  context: { invoice_id?: string; purchase_order_id?: string; bot_id?: BotId } | null
  status: 'open' | 'archived'
  created_at: string
  updated_at: string
}

export type ProposedAction = {
  kind:
    | 'open_invoice'
    | 'open_approval_queue'
    | 'open_blocked_list'
    | 'preview_bulk_approval'
    | 'open_vendor'
    | 'open_account_change'
    | 'reinvestigate_invoice'
  target_ids: string[]
  label: string
}

export type CitationSource = { label: string; open?: { kind: 'invoice' | 'purchase_order' | 'vendor' | 'stats' | 'payments' | 'cashflow'; id?: string; from?: string; to?: string } }

export type BotMemoryReference = {
  memory_id: string
  bot_id: string
  subject_type: 'vendor' | 'store'
  subject_id: string
  content: string
  provenance: 'untrusted'
  expires_at: string
}

export type Message = {
  message_id: string
  conversation_id: string
  role: 'user' | 'assistant'
  text: string
  status?: 'pending' | 'completed' | 'failed' | null
  citations: { tool_call_id: string; values: string[]; source?: CitationSource }[]
  unverified_values: string[]
  tables: { title: string | null; columns: string[]; rows: (string | number)[][]; tool_call_id: string }[]
  proposed_actions: ProposedAction[]
  memory_references?: BotMemoryReference[]
  job_id: string | null
  created_at: string
}

export type ConversationDetail = Conversation & { messages: Message[] }

export type Severity = 'green' | 'yellow' | 'red'

export type InvoiceStatus =
  | 'new' | 'investigating' | 'auto_pay_eligible' | 'pending_approval' | 'blocked' | 'approved'
  | 'scheduled' | 'paying' | 'paid' | 'payment_failed' | 'escrow_held' | 'rejected'

// Subset of InvoiceSummary (schemas.md §2) that the sidebar shows.
export type InvoiceSummary = {
  source?: 'upload' | 'email' | 'bill_pay' | 'scenario'
  original_filename?: string | null
  received_at?: string | null
  invoice_id: string
  store_name: string
  vendor_name: string | null
  symbol: string
  number: string
  total_vnd: number | null
  status: InvoiceStatus
  severity: Severity | null
  reason_codes: string[]
  due_on: string | null
  updated_at: string
}

// MerchantPurchaseOrder / GoodsReceipt (core-merchant.yaml); decimals arrive as strings, unit_price is before VAT.
export type PurchaseOrderLine = { sku: string; name: string; quantity: string; unit_price: string }
export type PurchaseOrder = {
  purchase_order_id: string
  vendor_id: string
  vendor_name: string
  store_id: string
  store_name: string
  lines: PurchaseOrderLine[]
  total_vnd: number
  status: 'open' | 'received' | 'closed' | 'cancelled'
  created_at: string
}
export type GoodsReceipt = { goods_receipt_id: string; purchase_order_id: string; store_id: string; lines: { sku: string; quantity_received: string }[]; confirmed_at: string }

export type VendorAccountStatus = 'verified' | 'escrow_only' | 'retired'
export type VendorBrief = { vendor_id: string; name: string; tax_id: string; account_status: VendorAccountStatus | null }

export type Notification = { notification_id: string; kind: string; title: string; body: string; read_at: string | null; created_at: string }

// Job progress as streamed by GET /m/jobs/{job_id}/events (events.md §3); carries ids and status, never free text.
export type JobEvent = {
  event: 'supervisor.step' | 'supervisor.tool_called' | 'bot.started' | 'bot.tool_called' | 'bot.finished' | 'bot.failed' | 'job.completed'
  bot_id?: BotId
  tool_id?: string
  severity?: Severity
  at: string
}
