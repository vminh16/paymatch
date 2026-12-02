# generated — do not edit

from __future__ import annotations

from datetime import date
from enum import Enum, StrEnum
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class ConsoleStore(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    store_id: str
    name: str
    address: str


class ConsoleBot(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    bot_id: str
    name: str | None
    enabled: bool
    archived: bool
    active_version: Annotated[int | None, Field(ge=0)]
    tenant_bot_count: Annotated[int | None, Field(ge=0)]


class FindingsBySeverity(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    green: Annotated[int, Field(ge=0)]
    yellow: Annotated[int, Field(ge=0)]
    red: Annotated[int, Field(ge=0)]


class ConsoleBotMetrics(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    window_days: Annotated[int, Field(ge=1)]
    jobs: Annotated[int, Field(ge=0)]
    findings_by_severity: FindingsBySeverity
    timeout_rate: Annotated[float | None, Field(ge=0.0, le=1.0)]
    invalid_output_rate: Annotated[float | None, Field(ge=0.0, le=1.0)]
    false_alarm_rate: Annotated[float | None, Field(ge=0.0, le=1.0)]


class Purpose(StrEnum):
    bot = 'bot'
    brief = 'brief'


class ConsoleModelConfig(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    purpose: Purpose
    primary_model: str
    fallback_model: str
    max_tokens: Annotated[int, Field(ge=1)]
    timeout_s: Annotated[int, Field(ge=1)]


class Scope(StrEnum):
    indicator = 'indicator'
    tenant = 'tenant'
    bot = 'bot'
    tool = 'tool'
    auto_pay_global = 'auto_pay_global'


class Status(StrEnum):
    engaged = 'engaged'


class KillSwitch(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    policy_id: str
    scope: Scope
    status: Status
    engaged_at: AwareDatetime | None


type MoneyVnd = Annotated[
    int,
    Field(
        description='Số tiền VND không âm (integer trong khoảng safe integer [0, 9007199254740991], đơn vị đồng).',
        ge=0,
        le=9007199254740991,
        title='MoneyVnd',
    ),
]


type Timestamp = Annotated[
    AwareDatetime,
    Field(
        description='Thời điểm RFC 3339 có múi giờ (ví dụ 2026-11-26T09:15:00+07:00).',
        title='Timestamp',
    ),
]


class MandateMode(Enum):
    review_only = 'review_only'
    ask_first = 'ask_first'
    auto_pay = 'auto_pay'
    NoneType_None = None


class ConsoleTenantEntry(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    tenant_id: Annotated[str, Field(pattern='^ten_[0-9A-HJKMNP-TV-Z]{26}$')]
    name: str
    created_at: Timestamp
    mandate_mode: MandateMode | None


class Provenance(StrEnum):
    trusted = 'trusted'
    untrusted = 'untrusted'


class ConsoleToolGrantStatus(StrEnum):
    active = 'active'
    revoked = 'revoked'


class ConsoleToolGrant(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    grant_id: Annotated[str, Field(pattern='^grt_[0-9A-HJKMNP-TV-Z]{26}$')]
    tenant_id: Annotated[str, Field(pattern='^ten_[0-9A-HJKMNP-TV-Z]{26}$')]
    tool_id: Annotated[str, Field(pattern='^[a-z][a-z0-9_]*$')]
    status: ConsoleToolGrantStatus
    version: Annotated[int, Field(ge=1)]
    created_at: Timestamp
    required_bot_ids: list[str]


class CreateConsoleToolGrant(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    tenant_id: Annotated[str, Field(pattern='^ten_[0-9A-HJKMNP-TV-Z]{26}$')]
    tool_id: Annotated[str, Field(max_length=64, pattern='^[a-z][a-z0-9_]*$')]


class RevokeConsoleToolGrant(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    reason: Annotated[str, Field(max_length=512, min_length=1)]
    confirm_required_prefetch: bool | None = False


class ConsoleToolAuditAction(StrEnum):
    tool_grant_created = 'tool_grant.created'
    tool_grant_revoked = 'tool_grant.revoked'
    bot_status_changed = 'bot.status_changed'


class ConsoleToolAuditEntry(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    action: ConsoleToolAuditAction
    staff_id: str
    tenant_id: str
    tool_id: str
    grant_id: str
    previous_version: Annotated[int | None, Field(ge=1)]
    version: Annotated[int, Field(ge=1)]
    reason: str | None
    bot_id: str | None
    created_at: Timestamp


class ConsoleTenantPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[ConsoleTenantEntry]
    next_cursor: str | None


class ConsoleToolGrantPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[ConsoleToolGrant]
    next_cursor: str | None


class ConsoleToolAuditPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[ConsoleToolAuditEntry]
    next_cursor: str | None


class HealthStatus(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    status: str
    service: str


class StaffRole(StrEnum):
    risk_analyst = 'risk_analyst'
    risk_lead = 'risk_lead'
    support_agent = 'support_agent'
    platform_admin = 'platform_admin'


class StaffProfile(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    staff_id: Annotated[str, Field(min_length=1)]
    name: Annotated[str, Field(min_length=1)]
    roles: list[StaffRole]


class CreateStaffSessionRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    sso_token: Annotated[str, Field(min_length=1)]


class StaffSessionResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    staff_jwt: Annotated[str, Field(min_length=1)]
    expires_at: Timestamp
    staff: StaffProfile


class AlertStatus(StrEnum):
    open = 'open'
    assigned = 'assigned'
    dismissed = 'dismissed'
    escalated = 'escalated'


class AlertSource(StrEnum):
    finding = 'finding'
    rail = 'rail'
    simo = 'simo'


class IndicatorKind(StrEnum):
    account_hash = 'account_hash'
    tax_id = 'tax_id'
    phone = 'phone'
    card_id = 'card_id'
    merchant_id = 'merchant_id'


class ReasonCode(StrEnum):
    OK = 'OK'
    PRICE_ABOVE_CONTRACT = 'PRICE_ABOVE_CONTRACT'
    PACK_SIZE_CHANGED = 'PACK_SIZE_CHANGED'
    QUANTITY_ABOVE_NORM = 'QUANTITY_ABOVE_NORM'
    NO_GOODS_RECEIPT = 'NO_GOODS_RECEIPT'
    DUPLICATE_INVOICE = 'DUPLICATE_INVOICE'
    PAYEE_CHANGE_REQUEST = 'PAYEE_CHANGE_REQUEST'
    PERSONAL_ACCOUNT = 'PERSONAL_ACCOUNT'
    HIDDEN_INSTRUCTION = 'HIDDEN_INSTRUCTION'
    URGENCY_PRESSURE = 'URGENCY_PRESSURE'
    CROSS_ALERT_HIT = 'CROSS_ALERT_HIT'
    PAYEE_VERIFICATION_REQUIRED = 'PAYEE_VERIFICATION_REQUIRED'
    OFFICIAL_FRAUD_LIST = 'OFFICIAL_FRAUD_LIST'
    TAX_RISK_LIST = 'TAX_RISK_LIST'
    MST_INACTIVE = 'MST_INACTIVE'
    INVOICE_NOT_FOUND_ON_PORTAL = 'INVOICE_NOT_FOUND_ON_PORTAL'
    VAT_DEDUCTION_RISK = 'VAT_DEDUCTION_RISK'
    UTILITY_OUT_OF_RANGE = 'UTILITY_OUT_OF_RANGE'
    OVER_LIMIT = 'OVER_LIMIT'
    LOW_BALANCE = 'LOW_BALANCE'
    NON_XML_SOURCE = 'NON_XML_SOURCE'
    AMOUNT_MISMATCH = 'AMOUNT_MISMATCH'
    UNKNOWN_VENDOR = 'UNKNOWN_VENDOR'
    BOT_TIMEOUT = 'BOT_TIMEOUT'
    BOT_INVALID_OUTPUT = 'BOT_INVALID_OUTPUT'
    BOT_NOT_RUN = 'BOT_NOT_RUN'
    BOT_DISABLED = 'BOT_DISABLED'
    CUSTOM = 'CUSTOM'


class Alert(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    alert_id: Annotated[str, Field(min_length=1)]
    indicator_ids: list[str]
    reason_codes: list[ReasonCode]
    source: AlertSource
    source_tenant_count: Annotated[int, Field(ge=1)]
    status: AlertStatus
    assignee: str | None
    assignee_name: str | None = None
    dismiss_note: str | None = None
    created_at: Timestamp


class AlertPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[Alert]
    next_cursor: str | None


class AssignAlertRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    assignee_staff_id: Annotated[str, Field(min_length=1)]


class DismissAlertRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    note: Annotated[str, Field(min_length=1)]


class CrossAlertStatus(StrEnum):
    published = 'published'
    withdrawn = 'withdrawn'


type IndicatorId = Annotated[str, Field(min_length=1)]


class CreateCrossAlertRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    alert_id: str | None = None
    indicator_ids: Annotated[list[IndicatorId], Field(min_length=1)]
    reason_codes: Annotated[list[ReasonCode], Field(min_length=1)]
    note: Annotated[str, Field(min_length=1)]


class KillSwitchStatus(StrEnum):
    engaged = 'engaged'
    released = 'released'


class KillSwitchScope(StrEnum):
    indicator = 'indicator'
    tenant = 'tenant'
    bot = 'bot'
    tool = 'tool'
    auto_pay_global = 'auto_pay_global'


class KillSwitchReleaseStatus(StrEnum):
    proposed = 'proposed'
    approved = 'approved'
    rejected = 'rejected'


class KillSwitchReleaseRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    request_id: Annotated[str, Field(min_length=1)]
    kill_switch_id: Annotated[str, Field(min_length=1)]
    reason: Annotated[str, Field(min_length=1)]
    maker: Annotated[str, Field(min_length=1)]
    maker_name: str | None = None
    checker: str | None
    checker_name: str | None = None
    decision_note: str | None = None
    status: KillSwitchReleaseStatus
    created_at: Timestamp
    decided_at: Timestamp | None


class KillSwitch1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    kill_switch_id: Annotated[str, Field(min_length=1)]
    scope: KillSwitchScope
    target_id: str | None
    target_label: str | None = None
    status: KillSwitchStatus
    reason: str
    engaged_by: str
    engaged_by_name: str | None = None
    engaged_at: Timestamp
    released_by: str | None
    released_by_name: str | None = None
    released_at: Timestamp | None
    release_requests: list[KillSwitchReleaseRequest] | None = None


class KillSwitchPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[KillSwitch1]
    next_cursor: str | None


class CreateReleaseRequestBody(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    reason: Annotated[str, Field(min_length=1)]


class RejectReleaseRequestBody(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    note: Annotated[str, Field(min_length=1)]


class KillSwitchTargetOption(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    target_id: Annotated[str, Field(min_length=1)]
    label: Annotated[str, Field(min_length=1)]
    kind: IndicatorKind | None = None


class KillSwitchTargetsResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    indicators: list[KillSwitchTargetOption]
    tenants: list[KillSwitchTargetOption]
    bots: list[KillSwitchTargetOption]
    tools: list[KillSwitchTargetOption]


class CaseStatus(StrEnum):
    open = 'open'
    closed = 'closed'


class CaseActionType(StrEnum):
    note = 'note'
    propose_hard_block = 'propose_hard_block'
    propose_cross_alert_withdrawal = 'propose_cross_alert_withdrawal'


class CaseActionStatus(StrEnum):
    proposed = 'proposed'
    approved = 'approved'
    rejected = 'rejected'
    applied = 'applied'
    withdrawn = 'withdrawn'


type AlertId = Annotated[str, Field(min_length=1)]


class CreateCaseRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    alert_ids: list[AlertId]
    summary: Annotated[str, Field(min_length=1)]


class Case(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    case_id: Annotated[str, Field(min_length=1)]
    alert_ids: list[str]
    status: CaseStatus
    summary: str
    created_by: str
    created_by_name: str | None = None
    close_note: str | None = None
    closed_by: str | None = None
    closed_by_name: str | None = None
    closed_at: Timestamp | None = None
    created_at: Timestamp
    pending_action_count: Annotated[int | None, Field(ge=0)] = None
    pending_checker_count: Annotated[int | None, Field(ge=0)] = None


class CaseAction(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    action_id: Annotated[str, Field(min_length=1)]
    case_id: Annotated[str, Field(min_length=1)]
    type: CaseActionType
    payload: dict[str, Any]
    maker: str
    maker_name: str | None = None
    checker: str | None
    checker_name: str | None = None
    decision_note: str | None = None
    status: CaseActionStatus
    created_at: Timestamp
    decided_at: Timestamp | None


class CasePage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[Case]
    next_cursor: str | None


class CreateCaseActionRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    type: CaseActionType
    payload: dict[str, Any]


class RejectCaseActionRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    note: Annotated[str, Field(min_length=1)]


class WithdrawCaseActionRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    note: str | None = None


class CloseCaseRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    note: Annotated[str, Field(min_length=1)]


class EvidencePaymentIntent(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    payment_intent_id: str
    status: str
    channel: str
    amount_vnd: MoneyVnd
    payee_account_masked: str | None = None
    rail_txn_id: str | None = None
    failure_code: str | None = None
    transfer_memo: str | None = None
    settled_at: Timestamp | None = None
    created_at: Timestamp | None = None


class DocumentFormat(StrEnum):
    xml = 'xml'
    pdf = 'pdf'
    image = 'image'


type LocalDate = Annotated[
    date,
    Field(
        description='Ngày theo giờ Việt Nam, định dạng YYYY-MM-DD.', title='LocalDate'
    ),
]


type SignedMoneyVnd = Annotated[
    int,
    Field(
        description='Số tiền VND có dấu (integer trong khoảng safe integer [-9007199254740991, 9007199254740991], đơn vị đồng; có thể âm trên hóa đơn điều chỉnh TCHDon 2/4).',
        ge=-9007199254740991,
        le=9007199254740991,
        title='SignedMoneyVnd',
    ),
]


class Severity(StrEnum):
    green = 'green'
    yellow = 'yellow'
    red = 'red'


class EvidenceContractItem(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    item_id: str
    sku: str
    name: str
    base_unit: str | None = None
    pack_spec: str | None = None
    unit_price: str


class EvidenceFinding(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    finding_id: str
    bot_id: str
    severity: Severity
    reason_codes: list[ReasonCode]
    provenance: Provenance
    created_at: Timestamp


class EvidenceToolCall(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    tool_call_id: str
    tool_id: str
    bot_id: str
    provenance: Provenance
    at: Timestamp


class EvidenceApproval(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    approval_id: str
    status: str
    method: str
    channel: str
    amount_vnd: MoneyVnd
    payee_account_masked: str | None = None
    approver_role: str | None = None
    verification_result: str | None = None
    created_at: Timestamp


class Format(StrEnum):
    xml = 'xml'
    pdf = 'pdf'
    image = 'image'


class MaskedEvidenceDocument(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    document_id: str
    ticket_id: str
    format: Format
    content_type: str
    sha256: str
    masked_text: str
    received_at: Timestamp


class AccessLogOutcome(StrEnum):
    ok = 'ok'
    refused = 'refused'
    not_found = 'not_found'
    ambiguous = 'ambiguous'
    error = 'error'


class AccessLogEntry(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    log_id: str
    ticket_id: str
    staff_id: str
    staff_name: str | None = None
    resource_type: str
    resource_id: str
    outcome: AccessLogOutcome
    accessed_at: Timestamp


class AccessLogPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[AccessLogEntry]
    next_cursor: str | None


class TraceErrorCode(StrEnum):
    TOOL_NOT_GRANTED = 'TOOL_NOT_GRANTED'
    TOOL_NOT_GRANTED_LOCAL = 'TOOL_NOT_GRANTED_LOCAL'
    SKILL_NOT_GRANTED = 'SKILL_NOT_GRANTED'
    UNKNOWN_TOOL = 'UNKNOWN_TOOL'
    KILL_SWITCH_ACTIVE = 'KILL_SWITCH_ACTIVE'
    LEASE_LOST = 'LEASE_LOST'
    INVALID_INPUT = 'INVALID_INPUT'
    NOT_FOUND = 'NOT_FOUND'
    BOT_TIMEOUT = 'BOT_TIMEOUT'
    BOT_INVALID_OUTPUT = 'BOT_INVALID_OUTPUT'
    BOT_NOT_RUN = 'BOT_NOT_RUN'
    BOT_DISABLED = 'BOT_DISABLED'
    UPSTREAM_TIMEOUT = 'UPSTREAM_TIMEOUT'
    UPSTREAM_UNAVAILABLE = 'UPSTREAM_UNAVAILABLE'
    UNTRUSTED_DATA_BLOCKED = 'UNTRUSTED_DATA_BLOCKED'
    LLM_ERROR = 'LLM_ERROR'
    RUNTIME_ERROR = 'RUNTIME_ERROR'
    TOOL_ERROR = 'TOOL_ERROR'
    UNSUPPORTED_TASK_TYPE = 'UNSUPPORTED_TASK_TYPE'


class TraceSkillUsed(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    skill_id: Annotated[str, Field(max_length=80, min_length=1)]
    version: Annotated[int, Field(ge=1)]
    content_sha256: Annotated[str | None, Field(pattern='^[0-9a-f]{64}$')] = None


class TaskType(StrEnum):
    investigate_invoice = 'investigate_invoice'
    question = 'question'
    report = 'report'


class JobStatus(StrEnum):
    queued = 'queued'
    running = 'running'
    completed = 'completed'
    failed = 'failed'


class ConsoleTraceSpanStatus(StrEnum):
    running = 'running'
    ok = 'ok'
    error = 'error'
    denied = 'denied'
    timeout = 'timeout'
    invalid_output = 'invalid_output'
    incomplete = 'incomplete'


class ConsoleTraceSpanKind(StrEnum):
    supervisor = 'supervisor'
    bot = 'bot'
    tool = 'tool'
    rewrite = 'rewrite'
    load_skill = 'load_skill'


class ConsoleTraceSpanSource(StrEnum):
    core = 'core'
    runtime = 'runtime'
    runtime_local = 'runtime_local'


class ConsoleTraceSpan(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    span_id: str
    parent_span_id: str | None = None
    kind: ConsoleTraceSpanKind
    name: str
    source: ConsoleTraceSpanSource
    bot_id: str | None = None
    bot_version: Annotated[int | None, Field(ge=1)] = None
    tool_id: str | None = None
    tool_call_id: str | None = None
    correlation_id: str | None = None
    model: str | None = None
    prompt_hash: str | None = None
    skills_used: list[TraceSkillUsed] | None = None
    started_at: Timestamp
    ended_at: Timestamp | None = None
    duration_ms: Annotated[int | None, Field(ge=0)] = None
    status: ConsoleTraceSpanStatus
    error_code: TraceErrorCode | None = None
    provenance: Provenance | None = None
    missing_end: bool


class Status1(StrEnum):
    ok = 'ok'
    error = 'error'


class Source(StrEnum):
    core_evidence = 'core_evidence'


class ConsoleTraceToolCall(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    tool_call_id: str
    tool_id: str
    bot_id: str
    bot_version: Annotated[int | None, Field(ge=1)] = None
    provenance: Provenance
    status: Status1
    error_code: TraceErrorCode | None = None
    started_at: Timestamp
    ended_at: Timestamp | None = None
    duration_ms: Annotated[int | None, Field(ge=0)] = None
    parent_span_id: str | None = None
    correlation_id: str | None = None
    source: Source


class Source1(StrEnum):
    core_gateway = 'core_gateway'
    runtime_local = 'runtime_local'


class Status2(StrEnum):
    denied = 'denied'


class ConsoleTraceDeniedToolCall(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    event_id: str
    tool_id: str
    bot_id: str
    bot_version: Annotated[int | None, Field(ge=1)] = None
    source: Source1
    status: Status2
    error_code: TraceErrorCode
    at: Timestamp
    duration_ms: Annotated[int | None, Field(ge=0)] = None
    parent_span_id: str | None = None
    correlation_id: str | None = None


class Reason(StrEnum):
    KILL_SWITCH = 'KILL_SWITCH'
    DISABLED = 'DISABLED'


class ConsoleTraceSkippedBot(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    bot_id: str
    reason: Reason


class ConsoleTraceBotSummary(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    bot_id: str
    bot_version: Annotated[int | None, Field(ge=1)] = None
    prompt_hash: str | None = None
    skills_used: list[TraceSkillUsed]
    model: str | None = None
    status: ConsoleTraceSpanStatus
    error_code: TraceErrorCode | None = None
    started_at: Timestamp | None = None
    ended_at: Timestamp | None = None
    duration_ms: Annotated[int | None, Field(ge=0)] = None


class ConsoleJobAttemptStatus(StrEnum):
    running = 'running'
    completed = 'completed'
    failed = 'failed'
    lease_lost = 'lease_lost'
    superseded = 'superseded'
    legacy = 'legacy'


class ConsoleTraceMissingReason(StrEnum):
    legacy_no_trace_rows = 'legacy_no_trace_rows'
    incomplete_span = 'incomplete_span'
    missing_runtime_spans = 'missing_runtime_spans'
    lease_lost = 'lease_lost'


class ConsoleJobAttemptTrace(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    attempt: Annotated[int, Field(ge=1)]
    worker_id: str | None = None
    status: ConsoleJobAttemptStatus
    started_at: Timestamp | None = None
    ended_at: Timestamp | None = None
    lease_expires_at: Timestamp | None = None
    duration_ms: Annotated[int | None, Field(ge=0)] = None
    error_code: TraceErrorCode | None = None
    model: str | None = None
    required_bot_ids: list[str]
    skipped_bots: list[ConsoleTraceSkippedBot]
    bots: list[ConsoleTraceBotSummary]
    has_missing_logs: bool
    missing_reasons: list[ConsoleTraceMissingReason]
    spans: list[ConsoleTraceSpan]
    tool_calls: list[ConsoleTraceToolCall]
    denied_tool_calls: list[ConsoleTraceDeniedToolCall]
    timeline_total: Annotated[int, Field(ge=0)]
    timeline_offset: Annotated[int, Field(ge=0)]
    timeline_limit: Annotated[int, Field(ge=1)]
    has_more_timeline: bool


class ConsoleJobTrace(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    job_id: str
    trace_id: str
    task_type: TaskType
    status: JobStatus
    tenant_ref: Annotated[str, Field(pattern='^tref_[0-9a-f]{16}$')]
    current_attempt: Annotated[int, Field(ge=0)]
    created_at: Timestamp
    started_at: Timestamp | None = None
    completed_at: Timestamp | None = None
    has_missing_logs: bool
    legacy_data: bool
    spans: list[ConsoleTraceSpan]
    tool_calls: list[ConsoleTraceToolCall]
    attempts: list[ConsoleJobAttemptTrace]


class PlatformLimits(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    auto_pay_per_invoice_vnd: MoneyVnd
    auto_pay_per_day_vnd: MoneyVnd
    updated_at: Timestamp


class ConsoleToolEntry(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    tool_id: Annotated[str, Field(pattern='^[a-z][a-z0-9_]*$')]
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    default_provenance: Provenance
    scope: Literal['tenant']
    granted_tenant_count: Annotated[int, Field(ge=0)]


type ConsoleToolList = list[ConsoleToolEntry]


class Indicator(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    indicator_id: Annotated[str, Field(min_length=1)]
    kind: IndicatorKind
    value_hash: Annotated[str, Field(pattern='^[0-9a-f]{64}$')]
    first_seen_at: Timestamp
    flags_count: Annotated[int, Field(ge=1)]


class AlertOccurrence(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    tenant_ref: Annotated[
        str,
        Field(
            description='Mã ẩn danh của cửa hàng, không bao giờ là tên cửa hàng hoặc tenant_id thật',
            min_length=1,
        ),
    ]
    at: Timestamp
    reason_codes: list[ReasonCode]


class AlertDetail(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    alert_id: Annotated[str, Field(min_length=1)]
    indicator_ids: list[str]
    reason_codes: list[ReasonCode]
    source: AlertSource
    source_tenant_count: Annotated[int, Field(ge=1)]
    status: AlertStatus
    assignee: str | None
    assignee_name: str | None = None
    dismiss_note: str | None = None
    created_at: Timestamp
    indicators: list[Indicator]
    occurrences: list[AlertOccurrence]


class CrossAlert(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    cross_alert_id: Annotated[str, Field(min_length=1)]
    alert_id: str | None = None
    indicator_ids: list[str]
    indicators: list[Indicator] | None = None
    reason_codes: list[ReasonCode]
    note: str | None = None
    published_by: Annotated[str, Field(min_length=1)]
    published_by_name: str | None = None
    status: CrossAlertStatus
    affected_invoice_count: Annotated[int, Field(ge=0)]
    published_at: Timestamp
    withdrawn_at: Timestamp | None = None


class CrossAlertPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[CrossAlert]
    next_cursor: str | None


class EngageKillSwitchRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    scope: KillSwitchScope
    target_id: str | None
    reason: Annotated[str, Field(min_length=1)]


class CaseDetail(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    case_id: Annotated[str, Field(min_length=1)]
    alert_ids: list[str]
    status: CaseStatus
    summary: str
    created_by: str
    created_by_name: str | None = None
    close_note: str | None = None
    closed_by: str | None = None
    closed_by_name: str | None = None
    closed_at: Timestamp | None = None
    created_at: Timestamp
    pending_action_count: Annotated[int | None, Field(ge=0)] = None
    pending_checker_count: Annotated[int | None, Field(ge=0)] = None
    actions: list[CaseAction]
    indicators: list[Indicator]


class EvidenceInvoice(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: str
    document_id: str
    document_format: DocumentFormat
    document_sha256: str
    seller_name: str | None = None
    seller_tax_id: str
    symbol: str
    number: str
    issued_on: LocalDate | None = None
    total_vnd: SignedMoneyVnd | None = None
    status: str
    severity: Severity | None = None
    reason_codes: list[ReasonCode]
    payee_account_masked: str | None = None
    seller_phone_masked: str | None = None


class EvidenceChain(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    ticket_id: str
    tenant_ref: str
    payment_intent: EvidencePaymentIntent | None
    invoice: EvidenceInvoice
    contract_items_matched: list[EvidenceContractItem]
    findings: list[EvidenceFinding]
    tool_calls: list[EvidenceToolCall]
    trace_id: str | None
    approval: EvidenceApproval | None


class ConsoleJobSummary(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    job_id: str
    trace_id: str
    task_type: TaskType
    status: JobStatus
    tenant_ref: Annotated[str, Field(pattern='^tref_[0-9a-f]{16}$')]
    current_attempt: Annotated[int, Field(ge=0)]
    attempt_count: Annotated[int, Field(ge=0)]
    bot_ids: list[str]
    denied_count: Annotated[int, Field(ge=0)]
    error_code: TraceErrorCode | None = None
    has_missing_logs: bool
    legacy_data: bool
    created_at: Timestamp
    started_at: Timestamp | None = None
    completed_at: Timestamp | None = None
    duration_ms: Annotated[int | None, Field(ge=0)] = None


class ConsoleJobPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[ConsoleJobSummary]
    next_cursor: str | None


class ConsolePolicies(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    platform_limits: PlatformLimits
    kill_switches: list[KillSwitch]
