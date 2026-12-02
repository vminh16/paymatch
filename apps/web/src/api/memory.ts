import { http } from './http'

export type MemorySubjectType = 'vendor' | 'store'
export type BotMemoryStatus = 'active' | 'expired' | 'superseded' | 'revoked'
export type MemoryProposalStatus = 'pending' | 'approved' | 'rejected' | 'expired'
export type MemoryProvenance = 'trusted' | 'untrusted'
export type BotMemorySourceKind = 'merchant_note' | 'merchant_proposal' | 'finding_proposal'
export type MemoryProposalSourceKind = 'merchant_proposal' | 'finding_proposal'
export type BotMemoryRevisionAction = 'created' | 'edited' | 'superseded' | 'revoked'

export type MemoryEvidenceRef = {
  tool_call_id?: string | null
  finding_id?: string | null
  label: string
  where?: string | null
}

export type BotMemoryRevision = {
  revision_id: string
  memory_id: string
  version: number
  action: BotMemoryRevisionAction
  content: string
  expires_at: string
  actor_id: string
  actor_name: string
  note: string | null
  created_at: string
}

export type BotMemory = {
  memory_id: string
  bot_id: string
  subject_type: MemorySubjectType
  subject_id: string
  subject_name: string
  content: string
  provenance: MemoryProvenance
  source_kind: BotMemorySourceKind
  source_finding_id: string | null
  source_proposal_id: string | null
  source_evidence_refs: MemoryEvidenceRef[]
  status: BotMemoryStatus
  version: number
  etag: string
  supersedes_memory_id: string | null
  superseded_by_memory_id: string | null
  created_by: string
  created_by_name: string
  approved_by: string
  approved_by_name: string
  approved_at: string
  updated_by: string
  updated_by_name: string
  revoked_by: string | null
  revoked_by_name: string | null
  revoked_at: string | null
  revoke_reason: string | null
  expires_at: string
  created_at: string
  updated_at: string
}

export type BotMemoryDetail = BotMemory & {
  revisions: BotMemoryRevision[]
}

export type MemoryProposal = {
  proposal_id: string
  bot_id: string
  subject_type: MemorySubjectType
  subject_id: string
  subject_name: string
  content: string
  provenance: MemoryProvenance
  source_kind: MemoryProposalSourceKind
  source_finding_id: string | null
  source_job_id: string | null
  source_attempt: number | null
  source_evidence_refs: MemoryEvidenceRef[]
  supersedes_memory_id: string | null
  proposed_ttl_days: number | null
  status: MemoryProposalStatus
  version: number
  etag: string
  proposed_by_type: 'user' | 'bot'
  proposed_by_id: string
  proposed_by_name: string
  reviewed_by: string | null
  reviewed_by_name: string | null
  reviewed_at: string | null
  decision_note: string | null
  approved_memory_id: string | null
  expires_at: string
  created_at: string
  updated_at: string
}

export type BotMemoryListResponse = { items: BotMemory[]; next_cursor: string | null }
export type MemoryProposalListResponse = { items: MemoryProposal[]; next_cursor: string | null }
export type MemoryProposalDecisionResponse = { proposal: MemoryProposal; memory: BotMemory | null }

export type CreateMemoryInput = {
  subject_type: MemorySubjectType
  subject_id: string
  content: string
  ttl_days?: number | null
  supersedes_memory_id?: string | null
}

const enc = encodeURIComponent

export function listBotMemories(
  botId: string,
  params: { status?: BotMemoryStatus; subject_type?: MemorySubjectType; subject_id?: string; limit?: number; cursor?: string } = {},
) {
  const query = new URLSearchParams()
  if (params.status) query.set('status', params.status)
  if (params.subject_type) query.set('subject_type', params.subject_type)
  if (params.subject_id) query.set('subject_id', params.subject_id)
  if (params.limit) query.set('limit', String(params.limit))
  if (params.cursor) query.set('cursor', params.cursor)
  const qs = query.toString()
  return http<BotMemoryListResponse>(`/m/bots/${enc(botId)}/memories${qs ? `?${qs}` : ''}`)
}

export const getBotMemory = (botId: string, memoryId: string) =>
  http<BotMemoryDetail>(`/m/bots/${enc(botId)}/memories/${enc(memoryId)}`)

export const createBotMemory = (botId: string, body: CreateMemoryInput, idempotencyKey: string) =>
  http<BotMemory>(`/m/bots/${enc(botId)}/memories`, {
    method: 'POST',
    body,
    headers: { 'Idempotency-Key': idempotencyKey },
  })

export const updateBotMemory = (
  botId: string,
  memoryId: string,
  body: { content: string; ttl_days?: number | null; note?: string | null },
  ifMatch: string,
  idempotencyKey: string,
) =>
  http<BotMemoryDetail>(`/m/bots/${enc(botId)}/memories/${enc(memoryId)}`, {
    method: 'PATCH',
    body,
    headers: { 'If-Match': ifMatch, 'Idempotency-Key': idempotencyKey },
  })

export const revokeBotMemory = (
  botId: string,
  memoryId: string,
  reason: string | null,
  ifMatch: string,
  idempotencyKey: string,
) =>
  http<BotMemory>(`/m/bots/${enc(botId)}/memories/${enc(memoryId)}:revoke`, {
    method: 'POST',
    body: reason ? { reason } : {},
    headers: { 'If-Match': ifMatch, 'Idempotency-Key': idempotencyKey },
  })

export function listMemoryProposals(
  botId: string,
  params: { status?: MemoryProposalStatus; subject_type?: MemorySubjectType; subject_id?: string; limit?: number; cursor?: string } = {},
) {
  const query = new URLSearchParams()
  if (params.status) query.set('status', params.status)
  if (params.subject_type) query.set('subject_type', params.subject_type)
  if (params.subject_id) query.set('subject_id', params.subject_id)
  if (params.limit) query.set('limit', String(params.limit))
  if (params.cursor) query.set('cursor', params.cursor)
  const qs = query.toString()
  return http<MemoryProposalListResponse>(`/m/bots/${enc(botId)}/memory-proposals${qs ? `?${qs}` : ''}`)
}

export const createMemoryProposal = (botId: string, body: CreateMemoryInput, idempotencyKey: string) =>
  http<MemoryProposal>(`/m/bots/${enc(botId)}/memory-proposals`, {
    method: 'POST',
    body,
    headers: { 'Idempotency-Key': idempotencyKey },
  })

export const approveMemoryProposal = (
  botId: string,
  proposalId: string,
  body: { ttl_days?: number | null; note?: string | null },
  ifMatch: string,
  idempotencyKey: string,
) =>
  http<MemoryProposalDecisionResponse>(`/m/bots/${enc(botId)}/memory-proposals/${enc(proposalId)}:approve`, {
    method: 'POST',
    body,
    headers: { 'If-Match': ifMatch, 'Idempotency-Key': idempotencyKey },
  })

export const rejectMemoryProposal = (
  botId: string,
  proposalId: string,
  note: string | null,
  ifMatch: string,
  idempotencyKey: string,
) =>
  http<MemoryProposalDecisionResponse>(`/m/bots/${enc(botId)}/memory-proposals/${enc(proposalId)}:reject`, {
    method: 'POST',
    body: note ? { note } : {},
    headers: { 'If-Match': ifMatch, 'Idempotency-Key': idempotencyKey },
  })
