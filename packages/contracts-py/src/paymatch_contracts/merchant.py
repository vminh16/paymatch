# generated — do not edit

from __future__ import annotations

from datetime import date
from enum import Enum, StrEnum
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class Scope(StrEnum):
    system = 'system'
    tenant = 'tenant'


class Status(StrEnum):
    draft = 'draft'
    pending_review = 'pending_review'
    active = 'active'
    disabled = 'disabled'
    archived = 'archived'


type Skill = Annotated[str, Field(min_length=1)]


type Tool = Annotated[str, Field(pattern='^[a-z][a-z0-9_]*$')]


class TaskType(StrEnum):
    investigate_invoice = 'investigate_invoice'
    question = 'question'
    report = 'report'


class InvoiceType(StrEnum):
    goods = 'goods'
    utility = 'utility'
    software = 'software'


type AutoPayVendorId = Annotated[str, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]


class AutoPayWindow(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    start: Annotated[str, Field(pattern='^([01]\\d|2[0-3]):[0-5]\\d$')]
    end: Annotated[str, Field(pattern='^([01]\\d|2[0-3]):[0-5]\\d$')]


class MandateMode(StrEnum):
    review_only = 'review_only'
    ask_first = 'ask_first'
    auto_pay = 'auto_pay'


type MoneyVnd = Annotated[
    int,
    Field(
        description='Số tiền VND không âm (integer trong khoảng safe integer [0, 9007199254740991], đơn vị đồng).',
        ge=0,
        le=9007199254740991,
        title='MoneyVnd',
    ),
]


class Channel(StrEnum):
    bank_transfer = 'bank_transfer'
    virtual_card = 'virtual_card'
    escrow = 'escrow'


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


type Timestamp = Annotated[
    AwareDatetime,
    Field(
        description='Thời điểm RFC 3339 có múi giờ (ví dụ 2026-11-26T09:15:00+07:00).',
        title='Timestamp',
    ),
]


class PlatformLimits1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    auto_pay_per_invoice_vnd: MoneyVnd
    auto_pay_per_day_vnd: MoneyVnd
    updated_at: Timestamp


class AutoPaySuspension1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    vendor_id: Annotated[str, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    reason_codes: Annotated[list[ReasonCode], Field(min_length=1)]
    source_invoice_id: Annotated[str, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]
    suspended_at: Timestamp
    lifted_at: Timestamp | None
    lifted_by: Annotated[str | None, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]


type Mode = MandateMode


class MandateLimits(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    per_invoice_vnd: MoneyVnd
    per_day_vnd: MoneyVnd


type AutoPayVendorIds = list[AutoPayVendorId]


class MandateChannelRule(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_type: InvoiceType
    channel: Channel


type ChannelRules = list[MandateChannelRule]


class BulkApprovableRule(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    reason_codes: Annotated[list[ReasonCode], Field(min_length=1)]
    max_amount_vnd: MoneyVnd


type BulkApprovable = list[BulkApprovableRule]


class SignMandateRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    mode: Mode
    limits: MandateLimits
    auto_pay_vendor_ids: AutoPayVendorIds
    channel_rules: ChannelRules
    bulk_approvable: BulkApprovable
    auto_pay_window: AutoPayWindow
    auth_proof: Annotated[str, Field(min_length=1)]


class EmptyStepUpPayload(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )


class LiftAutoPaySuspensionRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    auth_proof: Annotated[str, Field(min_length=1)]


class Status1(StrEnum):
    active = 'active'
    inactive = 'inactive'


class Vendor(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    vendor_id: Annotated[str, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    name: Annotated[str, Field(min_length=1)]
    tax_id: Annotated[str, Field(min_length=1)]
    phone_on_file_masked: Annotated[str, Field(min_length=1)]
    status: Status1
    created_at: Timestamp


class Kind(StrEnum):
    bank_account = 'bank_account'
    card_merchant = 'card_merchant'


class VendorAccountStatus(StrEnum):
    verified = 'verified'
    escrow_only = 'escrow_only'
    retired = 'retired'


class Status3(StrEnum):
    draft = 'draft'
    active = 'active'
    ended = 'ended'


type ActivatedBy = Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]


type LocalDate = Annotated[
    date,
    Field(
        description='Ngày theo giờ Việt Nam, định dạng YYYY-MM-DD.', title='LocalDate'
    ),
]


type Decimal = Annotated[
    str,
    Field(
        description='Chuỗi thập phân tối đa 6 chữ số sau dấu chấm (số lượng, đơn giá, tỷ lệ theo QĐ 1233).',
        pattern='^-?\\d{1,15}(\\.\\d{1,6})?$',
        title='Decimal',
    ),
]


class TargetStatus(StrEnum):
    verified = 'verified'
    escrow_only = 'escrow_only'


class Result(StrEnum):
    confirmed = 'confirmed'
    not_reachable = 'not_reachable'
    denied_by_vendor = 'denied_by_vendor'


class Callback(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    called_phone_on_file: bool
    result: Result
    note: str | None
    by_user_id: Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]
    at: Timestamp


class Status4(StrEnum):
    pending = 'pending'
    approved = 'approved'
    rejected = 'rejected'


type DecidedBy = Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]


class ProposedAccount(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    bank_code: Annotated[str, Field(min_length=1)]
    account_number: Annotated[str, Field(min_length=1)]
    account_name: Annotated[str, Field(min_length=1)]


class Kind1(StrEnum):
    invoice = 'invoice'
    message = 'message'
    manual = 'manual'


class VendorVerificationOrigin(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    kind: Kind1
    ref_id: str | None


class CreateVendorAccountChangeRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    target_status: TargetStatus
    proposed_account: ProposedAccount
    origin: VendorVerificationOrigin


class RecordVendorVerificationCallbackRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    result: Result
    note: str | None = None


class RejectVendorVerificationRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    note: str | None = None


class VendorVerificationApprovalPayload(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    evidence_note: str | None = None


class ApproveVendorVerificationRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    auth_proof: Annotated[str, Field(min_length=1)]
    evidence_note: str | None = None


class ExclusionCode(StrEnum):
    INTENT_HASH_MISMATCH = 'INTENT_HASH_MISMATCH'
    NOT_BULK_APPROVABLE = 'NOT_BULK_APPROVABLE'
    INVALID_STATE = 'INVALID_STATE'
    VERIFICATION_REQUIRED = 'VERIFICATION_REQUIRED'
    GATE_DENIED = 'GATE_DENIED'


type InvoiceId = Annotated[str, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]


class ApprovalBatchPreviewRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_ids: Annotated[list[InvoiceId], Field(max_length=200, min_length=1)]


class CreateApprovalBatchRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    preview_id: str
    auth_proof: Annotated[str, Field(min_length=1)]


type IntentHash = Annotated[str, Field(pattern='^[0-9a-f]{64}$')]


type SignedMoneyVnd = Annotated[
    int,
    Field(
        description='Số tiền VND có dấu (integer trong khoảng safe integer [-9007199254740991, 9007199254740991], đơn vị đồng; có thể âm trên hóa đơn điều chỉnh TCHDon 2/4).',
        ge=-9007199254740991,
        le=9007199254740991,
        title='SignedMoneyVnd',
    ),
]


class Result2(StrEnum):
    approved = 'approved'
    excluded = 'excluded'


class Item1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: Annotated[str, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]
    intent_hash: IntentHash | None
    result: Result2
    excluded_reason: ExclusionCode | None
    approval_id: str | None


class ApprovalBatch(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    batch_id: str
    preview_id: str
    mandate_version: Annotated[int, Field(ge=1)]
    created_by: str
    created_at: Timestamp
    items: list[Item1]


class Action(StrEnum):
    approve_vendor_verification = 'approve_vendor_verification'
    sign_mandate = 'sign_mandate'
    lift_auto_pay_suspension = 'lift_auto_pay_suspension'


class StepUpPreview(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    action: Action
    resource_id: str
    action_hash: Annotated[str, Field(pattern='^[0-9a-f]{64}$')]


class HealthResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    status: Literal['ok']


class ReadyResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    status: Literal['ready']


class AuthSessionRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    momo_token: Annotated[str, Field(min_length=1)]


class Role(StrEnum):
    owner = 'owner'
    accountant = 'accountant'
    store_manager = 'store_manager'


type StoreId = Annotated[str, Field(pattern='^sto_[0-9A-HJKMNP-TV-Z]{26}$')]


class User(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    user_id: Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]
    name: str
    role: Role
    store_ids: list[StoreId]


class Tenant(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    tenant_id: Annotated[str, Field(pattern='^ten_[0-9A-HJKMNP-TV-Z]{26}$')]
    name: Annotated[str, Field(description='Tên pháp nhân trên hóa đơn')]
    tax_id: str


class MeResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    user_id: Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]
    name: str
    role: Role
    store_ids: list[StoreId]
    tenant: Tenant
    permissions: list[str]


class InvoiceStatus(StrEnum):
    new = 'new'
    investigating = 'investigating'
    auto_pay_eligible = 'auto_pay_eligible'
    pending_approval = 'pending_approval'
    blocked = 'blocked'
    approved = 'approved'
    scheduled = 'scheduled'
    paying = 'paying'
    paid = 'paid'
    payment_failed = 'payment_failed'
    escrow_held = 'escrow_held'
    no_payment_due = 'no_payment_due'
    rejected = 'rejected'


class Severity(StrEnum):
    green = 'green'
    yellow = 'yellow'
    red = 'red'


class Kind2(StrEnum):
    outlet = 'outlet'
    central_kitchen = 'central_kitchen'


class Store(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    store_id: Annotated[str, Field(pattern='^sto_[0-9A-HJKMNP-TV-Z]{26}$')]
    name: str
    kind: Kind2
    address: str


class NotificationKind(StrEnum):
    cross_alert_affected = 'cross_alert_affected'
    payment_failed = 'payment_failed'
    daily_summary = 'daily_summary'
    verification_needed = 'verification_needed'
    bot_review_needed = 'bot_review_needed'
    escrow_expiring = 'escrow_expiring'


class InvoiceUploadResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: Annotated[str, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]
    job_id: Annotated[str | None, Field(pattern='^job_[0-9A-HJKMNP-TV-Z]{26}$')]
    status: InvoiceStatus


class ScheduleInvoicePaymentRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    scheduled_for: LocalDate


class EmptyInvoiceActionRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )


class ReinvestigateInvoiceResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    job_id: Annotated[str, Field(pattern='^job_[0-9A-HJKMNP-TV-Z]{26}$')]


class Result3(StrEnum):
    confirmed = 'confirmed'
    not_reachable = 'not_reachable'
    denied_by_vendor = 'denied_by_vendor'


class Verification(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    called_phone_on_file: Literal[True]
    result: Result3
    note: str | None = None
    at: Timestamp


class ApproveInvoiceRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    intent_hash: Annotated[str, Field(pattern='^[0-9a-f]{64}$')]
    job_id: Annotated[str, Field(pattern='^job_[0-9A-HJKMNP-TV-Z]{26}$')]
    auth_proof: Annotated[
        str,
        Field(description='Step-up JWT một lần gắn đúng `action_hash`.', min_length=1),
    ]
    verification: Verification | None = None


class Status5(StrEnum):
    active = 'active'
    superseded = 'superseded'
    consumed = 'consumed'


class SupersededReason(Enum):
    NEW_JOB = 'NEW_JOB'
    NEW_SYSTEM_FINDING = 'NEW_SYSTEM_FINDING'
    PAYMENT_FAILED = 'PAYMENT_FAILED'
    PAYMENT_DENIED = 'PAYMENT_DENIED'
    OWNER_CANCELLED = 'OWNER_CANCELLED'
    NoneType_None = None


class ApprovalMethod(StrEnum):
    single = 'single'
    bulk = 'bulk'
    mandate = 'mandate'


class ReasonCode1(StrEnum):
    PRICE_ABOVE_CONTRACT = 'PRICE_ABOVE_CONTRACT'
    PACK_SIZE_CHANGED = 'PACK_SIZE_CHANGED'
    QUANTITY_ABOVE_NORM = 'QUANTITY_ABOVE_NORM'
    NO_GOODS_RECEIPT = 'NO_GOODS_RECEIPT'
    DUPLICATE_INVOICE = 'DUPLICATE_INVOICE'
    OTHER = 'OTHER'


class RejectInvoiceRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    reason_code: ReasonCode1
    note: Annotated[str | None, Field(max_length=1000)] = None


class ChannelHint(StrEnum):
    email = 'email'
    chat = 'chat'


type CitedLine = Annotated[str, Field(pattern='^lin_[0-9A-HJKMNP-TV-Z]{26}$')]


class AdjustmentRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    adjustment_request_id: Annotated[str, Field(pattern='^adj_[0-9A-HJKMNP-TV-Z]{26}$')]
    invoice_id: Annotated[str, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]
    to_vendor_id: Annotated[str | None, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    channel_hint: ChannelHint
    subject: str
    body: str
    cited_lines: list[CitedLine]


class DemoResetRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )


class DemoResetResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    reset_at: Timestamp
    counts: dict[str, int]


class SupervisorStepEventData(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    job_id: Annotated[str, Field(pattern='^job_[0-9A-HJKMNP-TV-Z]{26}$')]
    step: Annotated[int, Field(ge=1)]
    at: Timestamp


class BotStartedEventData(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    job_id: Annotated[str, Field(pattern='^job_[0-9A-HJKMNP-TV-Z]{26}$')]
    bot_id: str
    at: Timestamp


class BotToolCalledEventData(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    job_id: Annotated[str, Field(pattern='^job_[0-9A-HJKMNP-TV-Z]{26}$')]
    bot_id: str
    tool_id: str
    at: Timestamp


class BotFinishedEventData(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    job_id: Annotated[str, Field(pattern='^job_[0-9A-HJKMNP-TV-Z]{26}$')]
    bot_id: str
    severity: Severity | None = None
    at: Timestamp


class BotFailedEventData(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    job_id: Annotated[str, Field(pattern='^job_[0-9A-HJKMNP-TV-Z]{26}$')]
    bot_id: str
    reason_code: ReasonCode
    at: Timestamp


class AnswerDeltaEventData(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    job_id: Annotated[str, Field(pattern='^job_[0-9A-HJKMNP-TV-Z]{26}$')]
    text_delta: Annotated[
        str, Field(description='Chuỗi streaming từ LLM (hiển thị như untrusted).')
    ]
    at: Timestamp


class JobCompletedEventData(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    job_id: Annotated[str, Field(pattern='^job_[0-9A-HJKMNP-TV-Z]{26}$')]
    task_type: TaskType
    invoice_id: Annotated[str | None, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')] = (
        None
    )
    final_severity: Severity | None = None
    reason_codes: list[ReasonCode] | None = None
    at: Timestamp


class ResyncEventData(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    reason: Literal['cursor_expired']


type JobSseEventData = Annotated[
    SupervisorStepEventData
    | BotStartedEventData
    | BotToolCalledEventData
    | BotFinishedEventData
    | BotFailedEventData
    | AnswerDeltaEventData
    | JobCompletedEventData
    | ResyncEventData,
    Field(
        description='Cấu trúc payload `data` cho các sự kiện SSE trên `GET /m/jobs/{job_id}/events` (docs/05-api/events.md §3). Tên event của khung chọn kiểu payload; bot.started và bot.finished không severity có cùng hình dạng nên dùng anyOf.'
    ),
]


class InvoiceStatusChangedEventData(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: Annotated[str, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]
    from_: Annotated[InvoiceStatus, Field(alias='from')]
    to: InvoiceStatus
    severity: Severity | None


class NotificationCreatedEventData(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    notification_id: Annotated[str, Field(pattern='^ntf_[0-9A-HJKMNP-TV-Z]{26}$')]
    kind: NotificationKind


class TenantResyncEventData(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    reason: Literal['cursor_expired']


class PaymentIntentStatus(StrEnum):
    created = 'created'
    authorized = 'authorized'
    executing = 'executing'
    settled = 'settled'
    failed = 'failed'
    expired = 'expired'
    denied = 'denied'


class CreatePurchaseOrderLine(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    sku: Annotated[str, Field(min_length=1)]
    quantity: Annotated[
        Decimal, Field(description='Số lượng dương theo đơn vị pack_spec.')
    ]


type VendorId = Annotated[str, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]


class CancelPurchaseOrderRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    reason: Annotated[str, Field(min_length=1)]


type PurchaseOrderId = Annotated[str, Field(pattern='^po_[0-9A-HJKMNP-TV-Z]{26}$')]


class GoodsReceiptLine(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    sku: Annotated[str, Field(min_length=1)]
    quantity_received: Decimal


type Lines = Annotated[list[GoodsReceiptLine], Field(min_length=1)]


class PurchaseOrderLine(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    sku: Annotated[str, Field(min_length=1)]
    quantity: Annotated[Decimal, Field(description='Số lượng theo đơn vị `pack_spec`.')]
    unit_price: Annotated[
        Decimal, Field(description='Giá hợp đồng một `pack_spec`, CHƯA VAT.')
    ]


type LinesModel = Annotated[list[PurchaseOrderLine], Field(min_length=1)]


type TotalVnd = Annotated[
    MoneyVnd,
    Field(description='Tổng PO GỒM VAT (so được với `total_vnd` của hóa đơn).'),
]


class StatusModel(StrEnum):
    open = 'open'
    received = 'received'
    closed = 'closed'
    cancelled = 'cancelled'


type CreatedBy = Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]


type CreatedAt = Timestamp


class GoodsReceipt(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    goods_receipt_id: Annotated[str, Field(pattern='^grn_[0-9A-HJKMNP-TV-Z]{26}$')]
    purchase_order_id: Annotated[str, Field(pattern='^po_[0-9A-HJKMNP-TV-Z]{26}$')]
    store_id: Annotated[str, Field(pattern='^sto_[0-9A-HJKMNP-TV-Z]{26}$')]
    lines: Annotated[list[GoodsReceiptLine], Field(min_length=1)]
    confirmed_by: Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]
    confirmed_at: Timestamp


class GateDecision(StrEnum):
    ALLOW = 'ALLOW'
    REQUIRE_APPROVAL = 'REQUIRE_APPROVAL'
    DENY = 'DENY'


class Code(StrEnum):
    BLOCKED_INVOICE = 'BLOCKED_INVOICE'
    PAYEE_NOT_VERIFIED = 'PAYEE_NOT_VERIFIED'
    ABOVE_PER_INVOICE_LIMIT = 'ABOVE_PER_INVOICE_LIMIT'
    ABOVE_DAILY_LIMIT = 'ABOVE_DAILY_LIMIT'
    CROSS_ALERT_UNVERIFIED = 'CROSS_ALERT_UNVERIFIED'
    OFFICIAL_FRAUD_LIST = 'OFFICIAL_FRAUD_LIST'
    KILL_SWITCH = 'KILL_SWITCH'
    POLICY_UNAVAILABLE = 'POLICY_UNAVAILABLE'
    CHANNEL_NOT_ALLOWED = 'CHANNEL_NOT_ALLOWED'
    ALREADY_PAID = 'ALREADY_PAID'
    OUTSIDE_TIME_WINDOW = 'OUTSIDE_TIME_WINDOW'
    MANDATE_NOT_AUTO_PAY = 'MANDATE_NOT_AUTO_PAY'
    VENDOR_NOT_IN_AUTO_PAY = 'VENDOR_NOT_IN_AUTO_PAY'
    VENDOR_SUSPENDED = 'VENDOR_SUSPENDED'
    APPROVAL_MISSING = 'APPROVAL_MISSING'
    APPROVAL_STALE = 'APPROVAL_STALE'
    ESCROW_MISMATCH = 'ESCROW_MISMATCH'
    NON_POSITIVE_AMOUNT = 'NON_POSITIVE_AMOUNT'


class Layer(StrEnum):
    hard_rule = 'hard_rule'
    platform_policy = 'platform_policy'
    mandate = 'mandate'


class GateReason(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    code: Code
    layer: Layer
    detail: str


type VendorAccountId = Annotated[str, Field(pattern='^vac_[0-9A-HJKMNP-TV-Z]{26}$')]


type AmountVnd = MoneyVnd


type ExpiresOn = LocalDate


type SourceInvoiceId = Annotated[
    str | None, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')
]


class EscrowStatus(StrEnum):
    pending = 'pending'
    held = 'held'
    released = 'released'
    refunded = 'refunded'
    failed = 'failed'


class PurchaseOrder(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    purchase_order_id: Annotated[str, Field(pattern='^po_[0-9A-HJKMNP-TV-Z]{26}$')]
    vendor_id: Annotated[str, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    store_id: Annotated[str, Field(pattern='^sto_[0-9A-HJKMNP-TV-Z]{26}$')]
    lines: Annotated[list[PurchaseOrderLine], Field(min_length=1)]
    total_vnd: Annotated[
        MoneyVnd,
        Field(description='Tổng PO GỒM VAT (so được với `total_vnd` của hóa đơn).'),
    ]
    status: StatusModel
    created_by: Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]
    created_at: Timestamp


class GoodsReceiptPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[GoodsReceipt]
    next_cursor: str | None


class Status7(StrEnum):
    open = 'open'
    archived = 'archived'


class ConversationContext(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: Annotated[str | None, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')] = (
        None
    )
    bot_id: Annotated[str | None, Field(min_length=1)] = None


class CreateConversationRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    title: Annotated[str | None, Field(max_length=200)] = None
    context: ConversationContext | None = None


type ConversationId = Annotated[str, Field(pattern='^cnv_[0-9A-HJKMNP-TV-Z]{26}$')]


type UserId = Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]


type Title = Annotated[str | None, Field(max_length=200)]


type Context = ConversationContext | None


class Role2(StrEnum):
    user = 'user'
    assistant = 'assistant'


class Status8(StrEnum):
    pending = 'pending'
    completed = 'completed'
    failed = 'failed'


class MessageCitation(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    tool_call_id: Annotated[str, Field(pattern='^tcl_[0-9A-HJKMNP-TV-Z]{26}$')]
    values: list[str]


class MessageTable(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    title: str | None
    columns: list[str]
    rows: list[list[str | float]]
    tool_call_id: Annotated[str, Field(pattern='^tcl_[0-9A-HJKMNP-TV-Z]{26}$')]


class Kind3(StrEnum):
    open_invoice = 'open_invoice'
    open_approval_queue = 'open_approval_queue'
    preview_bulk_approval = 'preview_bulk_approval'
    open_vendor = 'open_vendor'
    open_account_change = 'open_account_change'
    reinvestigate_invoice = 'reinvestigate_invoice'


type TargetId = Annotated[str, Field(min_length=1)]


class ProposedAction(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    kind: Kind3
    target_ids: list[TargetId]
    label: Annotated[str, Field(min_length=1)]


class PostConversationMessageRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    text: Annotated[str, Field(max_length=2000, min_length=1)]


class PostConversationMessageResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    message_id: Annotated[str, Field(pattern='^cmg_[0-9A-HJKMNP-TV-Z]{26}$')]
    reply_message_id: Annotated[str, Field(pattern='^cmg_[0-9A-HJKMNP-TV-Z]{26}$')]
    job_id: Annotated[str, Field(pattern='^job_[0-9A-HJKMNP-TV-Z]{26}$')]


class ArchiveConversationRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )


class BotManifestTriggers(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_types: list[InvoiceType]


class BotManifest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    id: Annotated[str, Field(pattern='^[a-z][a-z0-9-]*$')]
    name: Annotated[str, Field(min_length=1)]
    description: Annotated[str, Field(min_length=1)]
    skills: Annotated[list[Skill], Field(min_length=1)]
    tools: list[Tool]
    task_types: Annotated[list[TaskType] | None, Field(min_length=1)] = None
    triggers: Annotated[BotManifestTriggers, Field(title='BotManifestTriggers')]
    required_for: list[InvoiceType] | None = None


class MandateSignature(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    by_user_id: Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]
    method: Annotated[str, Field(min_length=1)]
    auth_proof_jti: Annotated[str, Field(min_length=1)]
    at: Timestamp


class Mandate1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    mandate_id: Annotated[str, Field(pattern='^man_[0-9A-HJKMNP-TV-Z]{26}$')]
    version: Annotated[int, Field(ge=1)]
    mode: MandateMode
    limits: Annotated[MandateLimits, Field(title='MandateLimits')]
    auto_pay_vendor_ids: list[AutoPayVendorId]
    channel_rules: list[MandateChannelRule]
    bulk_approvable: list[BulkApprovableRule]
    auto_pay_window: Annotated[AutoPayWindow, Field(title='AutoPayWindow')]
    signed: Annotated[MandateSignature, Field(title='MandateSignature')]
    created_at: Timestamp


type PlatformLimits = PlatformLimits1


type AutoPaySuspension = AutoPaySuspension1


class SignMandatePayload(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    mode: Mode
    limits: MandateLimits
    auto_pay_vendor_ids: AutoPayVendorIds
    channel_rules: ChannelRules
    bulk_approvable: BulkApprovable
    auto_pay_window: AutoPayWindow


class VendorPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[Vendor]
    next_cursor: str | None


class VendorAccount(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    vendor_account_id: Annotated[str, Field(pattern='^vac_[0-9A-HJKMNP-TV-Z]{26}$')]
    vendor_id: Annotated[str, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    kind: Kind
    bank_code: str | None
    bank_name: str | None
    account_number_masked: str | None
    merchant_id: str | None
    account_name: Annotated[str, Field(min_length=1)]
    status: VendorAccountStatus
    verified_at: Timestamp | None


class ContractItem(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    item_id: Annotated[str, Field(pattern='^itm_[0-9A-HJKMNP-TV-Z]{26}$')]
    sku: Annotated[str, Field(min_length=1)]
    name: Annotated[str, Field(min_length=1)]
    base_unit: Annotated[str, Field(min_length=1)]
    pack_spec: Annotated[str, Field(min_length=1)]
    pack_qty: Decimal
    unit_price: Annotated[
        Decimal,
        Field(
            description='Giá một `pack_spec`, CHƯA VAT; giá/`base_unit` = `unit_price / pack_qty`.'
        ),
    ]
    vat_rate: Annotated[str, Field(min_length=1)]


class VendorVerification(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    verification_id: Annotated[str, Field(pattern='^vvf_[0-9A-HJKMNP-TV-Z]{26}$')]
    vendor_id: Annotated[str, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    target_status: TargetStatus
    proposed_account: ProposedAccount
    origin: VendorVerificationOrigin
    callback: Callback | None
    evidence_note: str | None
    status: Status4
    decided_by: DecidedBy | None
    decided_at: Timestamp | None
    decision_note: str | None


class ApproveVendorVerificationResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    verification: VendorVerification
    account: VendorAccount


class Item(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: Annotated[str, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]
    intent_hash: IntentHash | None
    eligible: bool
    excluded_reason: ExclusionCode | None
    amount_vnd: SignedMoneyVnd | None


class ApprovalBatchPreview(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    preview_id: str
    mandate_version: Annotated[int, Field(ge=1)]
    action_hash: Annotated[str, Field(pattern='^[0-9a-f]{64}$')]
    items: list[Item]
    eligible_total_vnd: MoneyVnd
    expires_at: Timestamp


class StepUpPreviewRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    action: Action
    resource_id: Annotated[str, Field(min_length=1)]
    payload: VendorVerificationApprovalPayload | SignMandatePayload | EmptyStepUpPayload


class AuthSessionResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    session_jwt: str
    expires_at: Timestamp
    user: User


class InvoiceSummary(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: Annotated[str, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]
    store_id: Annotated[str | None, Field(pattern='^sto_[0-9A-HJKMNP-TV-Z]{26}$')]
    vendor_id: Annotated[str | None, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    vendor_name: Annotated[
        str | None,
        Field(
            description='Chỉ từ vendor registry; null khi NCC chưa có (UI hiển thị untrusted.seller_name).'
        ),
    ]
    seller_tax_id: str
    symbol: Annotated[str, Field(description='KHMSHDon + KHHDon, ví dụ 1C26TTN.')]
    number: Annotated[str, Field(description='SHDon.')]
    issued_on: LocalDate | None
    invoice_type: InvoiceType
    total_vnd: Annotated[
        SignedMoneyVnd | None,
        Field(
            description='Null với PDF/ảnh chưa nhập tay; có thể âm trên hóa đơn điều chỉnh (TCHDon 2/4).'
        ),
    ]
    status: InvoiceStatus
    severity: Severity | None
    reason_codes: list[ReasonCode]
    verification_required: bool
    due_on: LocalDate | None
    scheduled_for: LocalDate | None
    updated_at: Timestamp


class Notification(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    notification_id: Annotated[str, Field(pattern='^ntf_[0-9A-HJKMNP-TV-Z]{26}$')]
    kind: NotificationKind
    invoice_ids: list[InvoiceId]
    title: str
    body: str
    read_at: Timestamp | None
    created_at: Timestamp


class ApprovalPreviewRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    verification: Verification | None


class Approval(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    approval_id: Annotated[str, Field(pattern='^apv_[0-9A-HJKMNP-TV-Z]{26}$')]
    invoice_id: Annotated[str | None, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]
    purchase_order_id: Annotated[
        str | None, Field(pattern='^po_[0-9A-HJKMNP-TV-Z]{26}$')
    ]
    source_invoice_id: Annotated[
        str | None, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')
    ]
    job_id: Annotated[str | None, Field(pattern='^job_[0-9A-HJKMNP-TV-Z]{26}$')]
    status: Status5
    amount_vnd: MoneyVnd
    payee_account_id: Annotated[str, Field(pattern='^vac_[0-9A-HJKMNP-TV-Z]{26}$')]
    channel: Channel
    intent_hash: Annotated[str, Field(pattern='^[0-9a-f]{64}$')]
    approver_user_id: Annotated[
        str | None, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')
    ]
    method: ApprovalMethod
    mandate_version: Annotated[int | None, Field(ge=1)]
    bulk_batch_id: Annotated[str | None, Field(pattern='^abt_[0-9A-HJKMNP-TV-Z]{26}$')]
    verification: Verification | None
    auth_proof_jti: str | None
    created_at: Timestamp
    superseded_at: Timestamp | None
    superseded_reason: SupersededReason | None


class RejectInvoiceResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice: InvoiceSummary
    adjustment_request: AdjustmentRequest | None


class ApprovalQueueGroup(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    key: str
    label: Annotated[
        str,
        Field(
            description='Tên NCC từ vendor registry hoặc tên mã lý do chuẩn (trusted).'
        ),
    ]
    count: Annotated[int, Field(ge=0)]
    total_vnd: SignedMoneyVnd
    bulk_approvable_count: Annotated[int, Field(ge=0)]
    invoices: list[InvoiceSummary]


class ApprovalQueueResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    groups: list[ApprovalQueueGroup]


class PaymentUpdatedEventData(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: Annotated[str, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]
    payment_intent_id: Annotated[str, Field(pattern='^pi_[0-9A-HJKMNP-TV-Z]{26}$')]
    status: PaymentIntentStatus


type TenantSseEventData = Annotated[
    InvoiceStatusChangedEventData
    | NotificationCreatedEventData
    | PaymentUpdatedEventData
    | TenantResyncEventData,
    Field(
        description='Cấu trúc payload `data` cho các sự kiện SSE trên `GET /m/events` (docs/05-api/events.md §3).'
    ),
]


class CreatePurchaseOrderRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    vendor_id: VendorId
    store_id: StoreId
    lines: Annotated[list[CreatePurchaseOrderLine], Field(min_length=1)]


class CreateGoodsReceiptRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    purchase_order_id: PurchaseOrderId
    store_id: StoreId
    lines: Annotated[
        Lines, Field(description='Số lượng thực nhận dương theo đơn vị pack_spec.')
    ]


class PurchaseOrderDetail(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    purchase_order_id: PurchaseOrderId
    vendor_id: VendorId
    store_id: StoreId
    lines: LinesModel
    total_vnd: TotalVnd
    status: StatusModel
    created_by: CreatedBy
    created_at: CreatedAt
    goods_receipts: list[GoodsReceipt]
    invoices: list[InvoiceSummary]


type GateReasons = list[GateReason]


class CreateEscrowRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    purchase_order_id: PurchaseOrderId
    vendor_account_id: VendorAccountId
    amount_vnd: AmountVnd
    expires_on: ExpiresOn
    source_invoice_id: SourceInvoiceId | None = None
    auth_proof: Annotated[str, Field(min_length=1)]


class Escrow(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    escrow_id: Annotated[str, Field(pattern='^esc_[0-9A-HJKMNP-TV-Z]{26}$')]
    purchase_order_id: Annotated[str, Field(pattern='^po_[0-9A-HJKMNP-TV-Z]{26}$')]
    vendor_account_id: Annotated[str, Field(pattern='^vac_[0-9A-HJKMNP-TV-Z]{26}$')]
    amount_vnd: MoneyVnd
    status: EscrowStatus
    source_invoice_id: Annotated[
        str | None, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')
    ]
    release_invoice_id: Annotated[
        str | None, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')
    ]
    goods_receipt_id: Annotated[
        str | None, Field(pattern='^grn_[0-9A-HJKMNP-TV-Z]{26}$')
    ]
    expires_on: LocalDate
    created_at: Timestamp
    released_at: Timestamp | None
    refunded_at: Timestamp | None


class PurchaseOrderPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[PurchaseOrder]
    next_cursor: str | None


class Conversation(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    conversation_id: Annotated[str, Field(pattern='^cnv_[0-9A-HJKMNP-TV-Z]{26}$')]
    user_id: Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]
    title: Annotated[str | None, Field(max_length=200)]
    context: ConversationContext | None
    status: Status7
    created_at: Timestamp
    updated_at: Timestamp


class Message(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    message_id: Annotated[str, Field(pattern='^cmg_[0-9A-HJKMNP-TV-Z]{26}$')]
    conversation_id: Annotated[str, Field(pattern='^cnv_[0-9A-HJKMNP-TV-Z]{26}$')]
    role: Role2
    text: str
    status: Annotated[
        Status8 | None, Field(description='Chỉ tin assistant; tin user luôn null.')
    ]
    citations: list[MessageCitation]
    unverified_values: list[str]
    tables: list[MessageTable]
    proposed_actions: list[ProposedAction]
    job_id: Annotated[str | None, Field(pattern='^job_[0-9A-HJKMNP-TV-Z]{26}$')]
    created_at: Timestamp


class BotVersion(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    version: Annotated[int, Field(ge=1)]
    status: Status
    manifest: BotManifest
    created_by: str
    created_at: AwareDatetime
    reviewed_by: str | None


type Mandate = Mandate1


class VendorContract(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    contract_id: Annotated[str, Field(pattern='^ctr_[0-9A-HJKMNP-TV-Z]{26}$')]
    vendor_id: Annotated[str, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    status: Status3
    valid_from: LocalDate
    valid_to: LocalDate | None
    items: list[ContractItem]
    activated_by: ActivatedBy | None


class VendorVerificationPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[VendorVerification]
    next_cursor: str | None


class InvoicePage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[InvoiceSummary]
    next_cursor: str | None


class NotificationPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[Notification]
    next_cursor: str | None


class ApproveInvoiceResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    approval: Approval
    invoice: InvoiceSummary


class EscrowPreview(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    intent_hash: Annotated[str, Field(pattern='^[0-9a-f]{64}$')]
    action_hash: Annotated[str, Field(pattern='^[0-9a-f]{64}$')]
    gate_decision: GateDecision
    gate_reasons: GateReasons
    expires_at: Timestamp


class EscrowPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[Escrow]
    next_cursor: str | None


class ConversationPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[Conversation]
    next_cursor: str | None


class ConversationDetail(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    conversation_id: ConversationId
    user_id: UserId
    title: Title
    context: Context
    status: Status7
    created_at: Timestamp
    updated_at: Timestamp
    messages: list[Message]


class Bot(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    bot_id: str
    scope: Scope
    enabled: bool
    archived: bool
    active_version: Annotated[int | None, Field(ge=1)]
    versions: list[BotVersion]
    updated_at: AwareDatetime


class VendorDetail(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    vendor_id: Annotated[str, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    name: Annotated[str, Field(min_length=1)]
    tax_id: Annotated[str, Field(min_length=1)]
    phone_on_file_masked: Annotated[str, Field(min_length=1)]
    status: Status1
    created_at: Timestamp
    accounts: list[VendorAccount]
    contracts: list[VendorContract]
