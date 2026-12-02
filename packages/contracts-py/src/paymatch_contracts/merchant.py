# generated — do not edit

from __future__ import annotations

from datetime import date as date_aliased
from enum import Enum, StrEnum
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from typing_extensions import TypeAliasType


class Investigation(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    number: Annotated[int, Field(ge=1)]
    replaced: bool


class Evidence(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    source: str
    document: str
    facts: list[str]
    amount_vnd: int | None


class InvoiceTraceStep(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    at: AwareDatetime
    actor: str
    description: str
    investigation: Annotated[
        Investigation | None,
        Field(description='Nhóm dòng theo lần điều tra, không lộ định danh nội bộ.'),
    ] = None
    evidence: Evidence


class Format(StrEnum):
    xml = 'xml'
    pdf = 'pdf'
    image = 'image'


class Relation(StrEnum):
    replace = 'replace'
    adjust = 'adjust'
    replace_multiple = 'replace_multiple'
    adjust_multiple = 'adjust_multiple'
    trade_discount = 'trade_discount'


class UntrustedSellerBankAccount(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    number: str
    bank_name: str


class Channel(StrEnum):
    email = 'email'
    chat = 'chat'


class AllowedAction(StrEnum):
    approve = 'approve'
    reject = 'reject'
    schedule = 'schedule'
    pay_now = 'pay_now'
    cancel_payment = 'cancel_payment'
    reinvestigate = 'reinvestigate'
    enter_manual_fields = 'enter_manual_fields'
    create_escrow = 'create_escrow'
    open_account_change = 'open_account_change'


type LocalDate = Annotated[
    date_aliased,
    Field(
        description='Ngày theo giờ Việt Nam, định dạng YYYY-MM-DD.', title='LocalDate'
    ),
]


class InvoiceType(StrEnum):
    goods = 'goods'
    utility = 'utility'
    software = 'software'


type SignedMoneyVnd = Annotated[
    int,
    Field(
        description='Số tiền VND có dấu (integer trong khoảng safe integer [-9007199254740991, 9007199254740991], đơn vị đồng; có thể âm trên hóa đơn điều chỉnh TCHDon 2/4).',
        ge=-9007199254740991,
        le=9007199254740991,
        title='SignedMoneyVnd',
    ),
]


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


class InvoiceSource(StrEnum):
    email = 'email'
    upload = 'upload'
    bill_pay = 'bill_pay'
    scenario = 'scenario'


class Kind(StrEnum):
    goods_service = 'goods_service'
    promotion = 'promotion'
    trade_discount = 'trade_discount'
    note = 'note'
    special_goods = 'special_goods'


class Source(StrEnum):
    invoice_xml = 'invoice_xml'
    email_body = 'email_body'
    chat_message = 'chat_message'
    bot_reason = 'bot_reason'
    ocr = 'ocr'


class UntrustedText(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    text: str
    provenance: Literal['untrusted']
    source: Source


type Decimal = Annotated[
    str,
    Field(
        description='Chuỗi thập phân tối đa 6 chữ số sau dấu chấm (số lượng, đơn giá, tỷ lệ theo QĐ 1233).',
        pattern='^-?\\d{1,15}(\\.\\d{1,6})?$',
        title='Decimal',
    ),
]


class Kind1(StrEnum):
    invoice_line = 'invoice_line'
    invoice_document = 'invoice_document'
    message = 'message'
    contract_item = 'contract_item'
    purchase_order = 'purchase_order'
    goods_receipt = 'goods_receipt'
    tool_call = 'tool_call'
    vendor_account = 'vendor_account'
    utility_reading = 'utility_reading'


class EvidenceRef(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    kind: Kind1
    ref_id: Annotated[
        str,
        Field(pattern='^(lin|doc|msg|itm|po|grn|tcl|vac|urd)_[0-9A-HJKMNP-TV-Z]{26}$'),
    ]
    tool_call_id: Annotated[str, Field(pattern='^tcl_[0-9A-HJKMNP-TV-Z]{26}$')]


class Status(StrEnum):
    active = 'active'
    superseded = 'superseded'
    consumed = 'consumed'


class ApprovalMethod(StrEnum):
    single = 'single'
    bulk = 'bulk'
    mandate = 'mandate'


class PaymentIntentStatus(StrEnum):
    created = 'created'
    authorized = 'authorized'
    executing = 'executing'
    settled = 'settled'
    failed = 'failed'
    expired = 'expired'
    denied = 'denied'


class Channel1(StrEnum):
    bank_transfer = 'bank_transfer'
    virtual_card = 'virtual_card'
    escrow = 'escrow'


class EscrowStatus(StrEnum):
    pending = 'pending'
    held = 'held'
    released = 'released'
    refunded = 'refunded'
    failed = 'failed'


class Scope(StrEnum):
    system = 'system'
    tenant = 'tenant'


class Status1(StrEnum):
    draft = 'draft'
    pending_review = 'pending_review'
    active = 'active'
    disabled = 'disabled'
    archived = 'archived'


type Skill = Annotated[str, Field(min_length=1)]


type Tool = Annotated[str, Field(pattern='^[a-z][a-z0-9_]*$')]


class BotManifestTriggers(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_types: list[InvoiceType]


class TaskType(StrEnum):
    investigate_invoice = 'investigate_invoice'
    question = 'question'
    report = 'report'


type AutoPayVendorId = Annotated[str, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]


class MandateChannelRule(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_type: InvoiceType
    channel: Channel1


class AutoPayWindow(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    start: Annotated[str, Field(pattern='^([01]\\d|2[0-3]):[0-5]\\d$')]
    end: Annotated[str, Field(pattern='^([01]\\d|2[0-3]):[0-5]\\d$')]


class MandateSignature(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    by_user_id: Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]
    method: Annotated[str, Field(min_length=1)]
    auth_proof_jti: Annotated[str, Field(min_length=1)]
    at: Timestamp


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


class AccountStatus(Enum):
    verified = 'verified'
    escrow_only = 'escrow_only'
    NoneType_None = None


type VendorId = Annotated[str, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]


type Name = Annotated[str, Field(min_length=1)]


type TaxId = Annotated[str, Field(min_length=1)]


type PhoneOnFileMasked = Annotated[str, Field(min_length=1)]


class StatusModel(StrEnum):
    active = 'active'
    inactive = 'inactive'


type CreatedAt = Timestamp


class Kind2(StrEnum):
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


class Kind3(StrEnum):
    invoice = 'invoice'
    message = 'message'
    manual = 'manual'


class VendorVerificationOrigin(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    kind: Kind3
    ref_id: str | None


type InvoiceId = Annotated[str, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]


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
    original_filename: Annotated[
        str | None,
        Field(description='Tên file gốc từ invoice_documents, không tin cậy.'),
    ] = None
    received_at: Annotated[
        Timestamp | None, Field(description='Thời điểm máy chủ nhận chứng từ gốc.')
    ] = None
    source: Annotated[
        InvoiceSource | None,
        Field(
            description='Kênh tiếp nhận đã lưu khi ingest; merchant dùng để hiển thị tên file, không suy đoán từ tên.'
        ),
    ] = None


class Kind4(StrEnum):
    outlet = 'outlet'
    central_kitchen = 'central_kitchen'


class Store(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    store_id: Annotated[str, Field(pattern='^sto_[0-9A-HJKMNP-TV-Z]{26}$')]
    name: str
    kind: Kind4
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
    channel: Channel1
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


class LinkInvoicePurchaseOrderRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    purchase_order_id: Annotated[str, Field(pattern='^po_[0-9A-HJKMNP-TV-Z]{26}$')]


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


class PaymentUpdatedEventData(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: Annotated[str, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]
    payment_intent_id: Annotated[str, Field(pattern='^pi_[0-9A-HJKMNP-TV-Z]{26}$')]
    status: PaymentIntentStatus


class TenantResyncEventData(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    reason: Literal['cursor_expired']


type TenantSseEventData = Annotated[
    InvoiceStatusChangedEventData
    | NotificationCreatedEventData
    | PaymentUpdatedEventData
    | TenantResyncEventData,
    Field(
        description='Cấu trúc payload `data` cho các sự kiện SSE trên `GET /m/events` (docs/05-api/events.md §3).'
    ),
]


class CreatePurchaseOrderLine(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    sku: Annotated[str, Field(min_length=1)]
    quantity: Annotated[
        Decimal, Field(description='Số lượng dương theo đơn vị pack_spec.')
    ]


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


type TotalVnd = Annotated[
    MoneyVnd,
    Field(description='Tổng PO GỒM VAT (so được với `total_vnd` của hóa đơn).'),
]


class StatusModel1(StrEnum):
    open = 'open'
    received = 'received'
    closed = 'closed'
    cancelled = 'cancelled'


type CreatedBy = Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]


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
    PAYEE_VERIFICATION_REQUIRED = 'PAYEE_VERIFICATION_REQUIRED'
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


type Sku = Annotated[str, Field(min_length=1)]


type Quantity = Annotated[
    Decimal, Field(description='Số lượng theo đơn vị `pack_spec`.')
]


type UnitPrice = Annotated[
    Decimal, Field(description='Giá hợp đồng một `pack_spec`, CHƯA VAT.')
]


class GoodsReceiptPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[GoodsReceipt]
    next_cursor: str | None


class Status6(StrEnum):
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
    purchase_order_id: Annotated[
        str | None, Field(pattern='^po_[0-9A-HJKMNP-TV-Z]{26}$')
    ] = None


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


class Status7(StrEnum):
    pending = 'pending'
    completed = 'completed'
    failed = 'failed'


class Kind5(StrEnum):
    invoice = 'invoice'
    purchase_order = 'purchase_order'
    vendor = 'vendor'
    stats = 'stats'
    payments = 'payments'
    cashflow = 'cashflow'


class CitationOpen(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    kind: Kind5
    id: str | None = None
    from_: Annotated[date_aliased | None, Field(alias='from')] = None
    to: date_aliased | None = None


class CitationSource(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    label: str
    open: Annotated[CitationOpen | None, Field(title='CitationOpen')] = None


class MessageCitation(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    tool_call_id: Annotated[str, Field(pattern='^tcl_[0-9A-HJKMNP-TV-Z]{26}$')]
    values: list[str]
    source: Annotated[
        CitationSource | None,
        Field(
            description='Construit par Core depuis le tool_call stocké, projection merchant uniquement.',
            title='CitationSource',
        ),
    ] = None


class MessageTable(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    title: str | None
    columns: list[str]
    rows: list[list[str | float]]
    tool_call_id: Annotated[str, Field(pattern='^tcl_[0-9A-HJKMNP-TV-Z]{26}$')]


class SubjectType(StrEnum):
    vendor = 'vendor'
    store = 'store'


class BotMemoryReference(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    memory_id: Annotated[str, Field(pattern='^mem_[0-9A-HJKMNP-TV-Z]{26}$')]
    bot_id: Annotated[str, Field(max_length=64, min_length=1)]
    subject_type: SubjectType
    subject_id: Annotated[str, Field(pattern='^(ven|sto)_[0-9A-HJKMNP-TV-Z]{26}$')]
    content: Annotated[str, Field(max_length=500, min_length=1)]
    provenance: Literal['untrusted']
    expires_at: Timestamp


class Kind6(StrEnum):
    open_invoice = 'open_invoice'
    open_approval_queue = 'open_approval_queue'
    open_blocked_list = 'open_blocked_list'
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
    kind: Kind6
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


class BusinessClock(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
    )
    today: date_aliased
    now: AwareDatetime
    money_max_range_days: Annotated[int, Field(ge=1)]


class WalletResponse(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
    )
    balance_vnd: Annotated[int, Field(ge=0, le=9007199254740991)]
    as_of: AwareDatetime


class ExpenseRecordRequest(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
    )
    store_id: str | None = None
    amount_vnd: Annotated[int, Field(ge=1, le=9007199254740991)]
    payee_name: Annotated[str, Field(max_length=120, min_length=1)]
    reason: Annotated[str, Field(max_length=200, min_length=1)]
    spent_on: date_aliased


class ExpenseRecord(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
    )
    expense_id: str
    store_id: str | None
    store_name: str | None
    amount_vnd: Annotated[int, Field(ge=0, le=9007199254740991)]
    payee_name: str
    reason: str
    spent_on: date_aliased
    recorded_by: str
    created_at: AwareDatetime


class ExpenseRecordsResponse(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
    )
    items: list[ExpenseRecord]
    next_cursor: None
    month_total_vnd: Annotated[int, Field(ge=0, le=9007199254740991)]


class MoneyCount(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
    )
    count: Annotated[int, Field(ge=0)]
    total_vnd: Annotated[int | None, Field(ge=-9007199254740991, le=9007199254740991)]


class Source1(StrEnum):
    gate = 'gate'
    prior_payable = 'prior_payable'


class MerchantPayment(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
    )
    rail_txn_id: Annotated[
        str | None,
        Field(
            description='Mã giao dịch thực từ rail; null khi nguồn lịch sử không có.'
        ),
    ] = None
    transfer_memo: Annotated[
        str | None,
        Field(description='Nội dung chuyển khoản từ intent; null khi nguồn không có.'),
    ] = None
    payment_id: str | None
    payment_intent_id: str | None
    invoice_id: str
    vendor_id: str | None
    vendor_name: str
    symbol: str | None
    number: str | None
    paid_on: date_aliased
    settled_at: AwareDatetime
    amount_vnd: Annotated[int, Field(ge=0, le=9007199254740991)]
    channel: str | None
    source: Source1
    source_label: str


class PaymentHistoryResponse(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
    )
    from_: Annotated[date_aliased, Field(alias='from')]
    to: date_aliased
    payments: list[MerchantPayment]
    invoice_count: int
    scope_note: str
    total_vnd: Annotated[int, Field(ge=0, le=9007199254740991)]
    gate_total_vnd: Annotated[int, Field(ge=0, le=9007199254740991)]
    prior_payables_total_vnd: Annotated[int, Field(ge=0, le=9007199254740991)]


class MoneyInvoice(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
    )
    due_on: date_aliased | None = None
    invoice_id: str
    vendor_name: str
    number: str
    received_on: date_aliased
    amount_vnd: Annotated[int | None, Field(ge=-9007199254740991, le=9007199254740991)]


class ApprovedMoneyInvoice(MoneyInvoice):
    model_config = ConfigDict(
        populate_by_name=True,
    )
    method_label: str
    approved_at: AwareDatetime


class VendorSpending(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
    )
    vendor_name: str
    amount_vnd: Annotated[int, Field(ge=-9007199254740991, le=9007199254740991)]
    share_pct: float
    invoice_count: int


class PaidDay(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
    )
    date: date_aliased
    amount_vnd: Annotated[int, Field(ge=-9007199254740991, le=9007199254740991)]
    height_pct: float
    invoice_count: int


class DueDay(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
    )
    date: date_aliased
    due: MoneyCount
    invoices: list[MoneyInvoice]


class CashFlowResponse(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
    )
    from_: Annotated[date_aliased, Field(alias='from')]
    to: date_aliased
    balance_vnd: Annotated[int, Field(ge=-9007199254740991, le=9007199254740991)]
    as_of: AwareDatetime
    due: MoneyCount
    remaining_vnd: Annotated[
        int | None, Field(ge=-9007199254740991, le=9007199254740991)
    ]
    days: list[DueDay]
    blocked: MoneyCount
    blocked_invoices: list[MoneyInvoice]
    undated: MoneyCount
    undated_invoices: list[MoneyInvoice]
    scope_note: str


class AutoPayBudgetResponse(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
    )
    date: date_aliased
    as_of: AwareDatetime
    auto_pay_limit_vnd: Annotated[int, Field(ge=-9007199254740991, le=9007199254740991)]
    auto_pay_used_vnd: Annotated[int, Field(ge=-9007199254740991, le=9007199254740991)]
    auto_pay_reserved_vnd: Annotated[
        int, Field(ge=-9007199254740991, le=9007199254740991)
    ]
    auto_pay_remaining_vnd: Annotated[
        int, Field(ge=-9007199254740991, le=9007199254740991)
    ]


class PriceTrendPoint(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    month: Annotated[str, Field(pattern='^\\d{4}-\\d{2}$')]
    line_count: Annotated[int, Field(ge=1)]
    avg_unit_price: Decimal
    min_unit_price: Decimal
    max_unit_price: Decimal
    delta_vs_contract_pct: Decimal


class PriceTrendSeries(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    item_name: str
    sku: str
    vendor_id: Annotated[str, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    vendor_name: str
    base_unit: str
    contract_unit_price: Annotated[
        Decimal, Field(description='Đơn giá hợp đồng trên một đơn vị cơ sở.')
    ]
    has_history: bool
    points: list[PriceTrendPoint]
    latest_month: Annotated[str | None, Field(pattern='^\\d{4}-\\d{2}$')]
    previous_month: Annotated[
        str | None,
        Field(
            description='Tháng có dữ liệu liền trước `latest_month`; null khi chỉ có một tháng.',
            pattern='^\\d{4}-\\d{2}$',
        ),
    ]
    change_vs_previous_pct: Annotated[
        Decimal | None,
        Field(
            description='Chênh lệch % đơn giá trung bình tháng mới nhất so với `previous_month`.'
        ),
    ]
    latest_vs_contract_pct: Annotated[
        Decimal | None,
        Field(
            description='Chênh lệch % đơn giá trung bình tháng mới nhất so với hợp đồng.'
        ),
    ]
    went_up: Annotated[
        bool, Field(description='true khi `change_vs_previous_pct > 0`.')
    ]
    above_contract: Annotated[
        bool, Field(description='true khi `latest_vs_contract_pct > 0`.')
    ]
    unparsed_line_count: Annotated[
        int,
        Field(
            description='Số dòng hóa đơn bị bỏ vì không đọc được quy cách nên không quy về cùng đơn vị.',
            ge=0,
        ),
    ]


class PriceTrendOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    from_: Annotated[date_aliased, Field(alias='from')]
    to: date_aliased
    sku: str | None
    months: Annotated[int, Field(ge=1, le=12)]
    from_month: Annotated[str, Field(pattern='^\\d{4}-\\d{2}$')]
    to_month: Annotated[str, Field(pattern='^\\d{4}-\\d{2}$')]
    series_count: Annotated[
        int,
        Field(description='Số cặp (NCC, SKU) có hợp đồng đang hiệu lực đã xét.', ge=0),
    ]
    with_history_count: Annotated[
        int,
        Field(
            description='Số cặp đã xét có ít nhất một dòng hóa đơn trong khoảng tháng.',
            ge=0,
        ),
    ]
    comparable_count: Annotated[
        int, Field(description='Số cặp có ít nhất hai tháng dữ liệu để so sánh.', ge=0)
    ]
    comparison_note: str
    series: list[PriceTrendSeries]


class InvoiceSummary1(BaseModel):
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


class V1ToolId(StrEnum):
    invoices = 'invoices'
    vendor_contracts = 'vendor_contracts'
    price_check = 'price_check'
    price_history = 'price_history'
    purchase_orders = 'purchase_orders'
    goods_receipts = 'goods_receipts'
    payables_ledger = 'payables_ledger'
    three_way_match = 'three_way_match'
    inbox = 'inbox'
    chat_messages = 'chat_messages'
    vendor_registry = 'vendor_registry'
    cross_alerts = 'cross_alerts'
    official_fraud_list = 'official_fraud_list'
    einvoice_portal = 'einvoice_portal'
    tax_id_lookup = 'tax_id_lookup'
    tax_risk_list = 'tax_risk_list'
    utility_bills = 'utility_bills'
    utility_baseline = 'utility_baseline'
    momo_revenue = 'momo_revenue'
    account_balance = 'account_balance'
    spending_limits = 'spending_limits'
    payment_policy_preview = 'payment_policy_preview'
    invoice_search = 'invoice_search'
    invoice_explain = 'invoice_explain'
    spending_summary = 'spending_summary'
    vendor_stats = 'vendor_stats'
    price_trend = 'price_trend'
    queue_status = 'queue_status'
    utility_summary = 'utility_summary'
    payment_history = 'payment_history'
    daily_digest = 'daily_digest'


class ClaimJobRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    worker_id: Annotated[str, Field(min_length=1)]
    task_types: Annotated[list[TaskType] | None, Field(min_length=1)] = None


class ClaimedInvoiceSubject(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: Annotated[str, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]


class ClaimedQuestionSubject(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    conversation_id: Annotated[str, Field(pattern='^cnv_[0-9A-HJKMNP-TV-Z]{26}$')]
    message_id: Annotated[str, Field(pattern='^cmg_[0-9A-HJKMNP-TV-Z]{26}$')]


class ClaimedReportSubject(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    report_id: Annotated[str, Field(pattern='^rpt_[0-9A-HJKMNP-TV-Z]{26}$')]


class ClaimedJobResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    job_id: Annotated[str, Field(pattern='^job_[0-9A-HJKMNP-TV-Z]{26}$')]
    task_type: TaskType
    tenant_id: Annotated[str, Field(pattern='^ten_[0-9A-HJKMNP-TV-Z]{26}$')]
    attempt: Annotated[int, Field(ge=1)]
    lease_expires_at: Timestamp
    subject: ClaimedInvoiceSubject | ClaimedQuestionSubject | ClaimedReportSubject


class OpenJobSessionRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    worker_id: Annotated[str, Field(min_length=1)]
    attempt: Annotated[int, Field(ge=1)]


class SessionBudget(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    seconds: Annotated[int, Field(ge=1)]
    max_steps: Annotated[int, Field(ge=1)]


class Provenance(StrEnum):
    trusted = 'trusted'
    untrusted = 'untrusted'


class BotSkillContent(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    skill_id: Annotated[str, Field(min_length=1)]
    version: Annotated[int, Field(ge=1)]
    content_md: str


type PrefetchItem = Annotated[str, Field(pattern='^[a-z][a-z0-9_]*$')]


class Reason(StrEnum):
    KILL_SWITCH = 'KILL_SWITCH'
    DISABLED = 'DISABLED'


class SkippedBotItem(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    bot_id: Annotated[str, Field(min_length=1)]
    reason: Reason


class Role3(StrEnum):
    owner = 'owner'
    accountant = 'accountant'
    store_manager = 'store_manager'


class SessionUserContext(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    role: Role3
    store_ids: list[StoreId]


class InvestigateSessionContext(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: Annotated[str, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]
    invoice_type: InvoiceType


class QuestionHistoryUserMessage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    role: Literal['user']
    text_trusted: str


class QuestionTurnRefKind(StrEnum):
    invoice = 'invoice'
    purchase_order = 'purchase_order'


class QuestionTurnRef(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    kind: QuestionTurnRefKind
    id: Annotated[str, Field(pattern='^(inv|po)_[0-9A-HJKMNP-TV-Z]{26}$')]


class Resolution(StrEnum):
    as_is = 'as_is'
    resolved = 'resolved'
    needs_clarification = 'needs_clarification'


class Kind7(StrEnum):
    daily_summary = 'daily_summary'
    spending_by_vendor = 'spending_by_vendor'
    spending_by_store = 'spending_by_store'
    price_changes = 'price_changes'


class ReportSessionContext(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    report_id: Annotated[str, Field(pattern='^rpt_[0-9A-HJKMNP-TV-Z]{26}$')]
    kind: Kind7
    from_: Annotated[LocalDate, Field(alias='from')]
    to: LocalDate
    user: SessionUserContext


class Purpose(StrEnum):
    bot = 'bot'
    brief = 'brief'


class ModelConfig(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    purpose: Purpose
    primary_model: Annotated[str, Field(min_length=1)]
    fallback_model: Annotated[str, Field(min_length=1)]
    max_tokens: Annotated[int, Field(ge=1)]
    timeout_s: Annotated[int, Field(ge=1)]
    etag: Annotated[str, Field(min_length=1)]


class JobHeartbeatRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    worker_id: Annotated[str, Field(min_length=1)]
    attempt: Annotated[int, Field(ge=1)]


class RenewedCapabilityToken(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    holder: Annotated[
        str, Field(description="'supervisor' hoặc '<bot_id>'.", min_length=1)
    ]
    capability_token: Annotated[str, Field(min_length=1)]
    token_exp: Timestamp


class JobHeartbeatResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    lease_expires_at: Timestamp
    tokens: list[RenewedCapabilityToken]


class Type(StrEnum):
    supervisor_step = 'supervisor.step'
    supervisor_tool_called = 'supervisor.tool_called'
    bot_started = 'bot.started'
    bot_tool_called = 'bot.tool_called'
    bot_finished = 'bot.finished'
    bot_failed = 'bot.failed'
    answer_delta = 'answer.delta'


class JobProgressEventItem(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    type: Type
    step: Annotated[int | None, Field(ge=1)] = None
    bot_id: str | None = None
    tool_id: str | None = None
    severity: Severity | None = None
    reason_code: ReasonCode | None = None
    text_delta: Annotated[
        str | None,
        Field(
            description='Chỉ được phép (và bắt buộc dạng chuỗi) khi `type = answer.delta`.'
        ),
    ] = None
    at: Timestamp


class JobProgressRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    worker_id: Annotated[str, Field(min_length=1)]
    attempt: Annotated[int, Field(ge=1)]
    events: Annotated[list[JobProgressEventItem], Field(min_length=1)]


class FactKey(StrEnum):
    unit_price_invoice = 'unit_price_invoice'
    unit_price_contract = 'unit_price_contract'
    price_delta_pct = 'price_delta_pct'
    pack_qty_contract = 'pack_qty_contract'
    pack_qty_parsed = 'pack_qty_parsed'
    invoice_total_vnd = 'invoice_total_vnd'
    po_total_vnd = 'po_total_vnd'
    quantity_delta = 'quantity_delta'
    payables_open_vnd = 'payables_open_vnd'
    invoice_count = 'invoice_count'
    invoice_due_on = 'invoice_due_on'
    verified_account_id = 'verified_account_id'
    cross_alert_count = 'cross_alert_count'
    fraud_list_match_count = 'fraud_list_match_count'
    tax_status_code = 'tax_status_code'
    portal_invoice_status_code = 'portal_invoice_status_code'
    portal_processing_status_code = 'portal_processing_status_code'
    tax_risk_listed_on = 'tax_risk_listed_on'
    utility_amount_vnd = 'utility_amount_vnd'
    utility_median_vnd = 'utility_median_vnd'
    utility_ratio_to_median = 'utility_ratio_to_median'
    store_revenue_vnd = 'store_revenue_vnd'
    wallet_balance_vnd = 'wallet_balance_vnd'
    auto_pay_used_vnd = 'auto_pay_used_vnd'
    auto_pay_limit_vnd = 'auto_pay_limit_vnd'
    auto_pay_remaining_vnd = 'auto_pay_remaining_vnd'
    spending_total_vnd = 'spending_total_vnd'
    pending_approval_total_vnd = 'pending_approval_total_vnd'
    pending_approval_count = 'pending_approval_count'
    gate_decision = 'gate_decision'
    gate_channel = 'gate_channel'


type Line = Annotated[str, Field(max_length=200)]


class BriefSubmission(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    lines: Annotated[list[Line], Field(max_length=5, min_length=1)]
    cited_evidence: list[EvidenceRef]
    model: Annotated[str, Field(min_length=1)]
    prompt_hash: Annotated[str, Field(min_length=1)]


class CompleteInvestigateResult(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    brief: BriefSubmission


class AnswerCitationInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    tool_call_id: Annotated[str, Field(pattern='^tcl_[0-9A-HJKMNP-TV-Z]{26}$')]
    values: list[str]


class AnswerTableInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    title: str | None = None
    columns: list[str]
    rows: list[list[str | float]]
    tool_call_id: Annotated[str, Field(pattern='^tcl_[0-9A-HJKMNP-TV-Z]{26}$')]


class AnswerSubmission(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    text: str
    citations: list[AnswerCitationInput]
    tables: list[AnswerTableInput] | None = None
    proposed_actions: list[ProposedAction]


class CompleteAnswerResult(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    answer: AnswerSubmission


class CompleteJobRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    worker_id: Annotated[str, Field(min_length=1)]
    attempt: Annotated[int, Field(ge=1)]
    result: CompleteInvestigateResult | CompleteAnswerResult


class CompleteInvestigateResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    status: Literal['completed']
    final_severity: Severity
    invoice_status: InvoiceStatus


class CompleteAnswerResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    status: Literal['completed']
    message_id: Annotated[str, Field(pattern='^cmg_[0-9A-HJKMNP-TV-Z]{26}$')]
    unverified_values: list[str]


type CompleteJobResponse = Annotated[
    CompleteInvestigateResponse | CompleteAnswerResponse,
    Field(title='CompleteJobResponse'),
]


class FailJobRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    worker_id: Annotated[str, Field(min_length=1)]
    attempt: Annotated[int, Field(ge=1)]
    error_code: Annotated[str, Field(min_length=1)]
    detail: str


class FailJobResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    will_retry: bool


class ToolInvokeRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    input: dict[str, Any]
    invoice_id: Annotated[
        str | None,
        Field(
            description='Hóa đơn mà câu hỏi nhắc tới (job `question`/`report`, token `invoice_id = null`). Core kiểm hóa đơn thuộc tenant và, với store_manager, thuộc `store_ids` của token rồi mới cho tool chạy trên hóa đơn đó; không thấy, hoặc khác hóa đơn đã gắn trong token điều tra → `ToolResult.error` `NOT_FOUND`.',
            pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$',
        ),
    ] = None


class Reason1(StrEnum):
    wrong_merchant = 'wrong_merchant'
    already_used = 'already_used'
    over_amount = 'over_amount'


class CardAuthorizationDeclinedWebhookData(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    card_id: Annotated[str, Field(min_length=1)]
    merchant_id: Annotated[str, Field(min_length=1)]
    reason: Reason1


class TransferSettledWebhookData(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    rail_txn_id: Annotated[str, Field(min_length=1)]
    idempotency_key: Annotated[str, Field(min_length=1)]
    status: Literal['settled']
    failure_code: None


class TransferFailedWebhookData(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    rail_txn_id: Annotated[str, Field(min_length=1)]
    idempotency_key: Annotated[str, Field(min_length=1)]
    status: Literal['failed']
    failure_code: str | None


class CardAuthorizationDeclinedWebhookRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    event_id: Annotated[str, Field(pattern='^evt_[0-9A-HJKMNP-TV-Z]{26}$')]
    type: Literal['card.authorization_declined']
    occurred_at: Timestamp
    data: CardAuthorizationDeclinedWebhookData


class TransferSettledWebhookRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    event_id: Annotated[str, Field(pattern='^evt_[0-9A-HJKMNP-TV-Z]{26}$')]
    type: Literal['transfer.settled']
    occurred_at: Timestamp
    data: TransferSettledWebhookData


class TransferFailedWebhookRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    event_id: Annotated[str, Field(pattern='^evt_[0-9A-HJKMNP-TV-Z]{26}$')]
    type: Literal['transfer.failed']
    occurred_at: Timestamp
    data: TransferFailedWebhookData


type RailsWebhookRequest = Annotated[
    CardAuthorizationDeclinedWebhookRequest
    | TransferSettledWebhookRequest
    | TransferFailedWebhookRequest,
    Field(discriminator='type', title='RailsWebhookRequest'),
]


class InvoicesInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_ids: list[InvoiceId] | None = None
    purchase_order_id: Annotated[
        str | None,
        Field(
            description='Đọc hóa đơn gắn đúng đơn nhập hàng, theo tenant và quán.',
            pattern='^po_[0-9A-HJKMNP-TV-Z]{26}$',
        ),
    ] = None


class ManualFieldsMeta(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    entered_by: Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]
    entered_at: Timestamp


class InvoiceDocumentMeta1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    document_id: Annotated[str, Field(pattern='^doc_[0-9A-HJKMNP-TV-Z]{26}$')]
    format: Format
    sha256: Annotated[str, Field(pattern='^[0-9a-f]{64}$')]
    received_at: Timestamp


class VatBreakdownItem(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    vat_rate: str
    taxable_vnd: SignedMoneyVnd
    vat_vnd: SignedMoneyVnd


class RelatedInvoice1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    relation: Relation
    symbol: str
    number: str
    issued_on: LocalDate


class UntrustedOtherInfoItem(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    field: str
    value: UntrustedText


class Channel2(StrEnum):
    email = 'email'
    chat = 'chat'


class UntrustedMessageItem1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    message_id: Annotated[str, Field(pattern='^msg_[0-9A-HJKMNP-TV-Z]{26}$')]
    channel: Channel2
    received_at: Timestamp
    body: UntrustedText


class InvoiceUntrustedFields1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    seller_name: UntrustedText
    seller_address: UntrustedText
    seller_phone: Annotated[
        UntrustedText | None,
        Field(
            description='NBan/SDThoai. Chỉ dùng để băm thành indicator `phone` cho cảnh báo chéo; KHÔNG BAO GIỜ là số gọi lại xác minh (luôn dùng `phone_on_file` của registry).'
        ),
    ] = None
    seller_bank_account: UntrustedSellerBankAccount | None
    payment_terms: UntrustedText | None
    other_info: list[UntrustedOtherInfoItem]
    messages: list[UntrustedMessageItem1]


class FindingSummaryItem(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    bot_id: str
    severity: Severity
    reason_codes: Annotated[list[ReasonCode], Field(min_length=1)]


class InvoicePaymentSummary(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    payment_intent_id: Annotated[str, Field(pattern='^pi_[0-9A-HJKMNP-TV-Z]{26}$')]
    status: PaymentIntentStatus
    channel: Channel1
    settled_at: Timestamp | None


class InvoiceEscrowSummary(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    escrow_id: Annotated[str, Field(pattern='^esc_[0-9A-HJKMNP-TV-Z]{26}$')]
    status: EscrowStatus


class VendorContractsInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    vendor_id: Annotated[str | None, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')] = (
        None
    )


class ActiveVendorContract(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    contract_id: Annotated[str, Field(pattern='^ctr_[0-9A-HJKMNP-TV-Z]{26}$')]
    vendor_id: Annotated[str, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    valid_from: LocalDate
    valid_to: LocalDate | None
    items: list[ContractItem]


class VendorContractsOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    contracts: list[ActiveVendorContract]


class PriceCheckMapping(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    line_id: Annotated[str, Field(pattern='^lin_[0-9A-HJKMNP-TV-Z]{26}$')]
    sku: Annotated[str, Field(min_length=1)]


class PriceCheckInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    mappings: Annotated[list[PriceCheckMapping], Field(min_length=1)]


class PriceCheckLineResult(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    line_id: Annotated[str, Field(pattern='^lin_[0-9A-HJKMNP-TV-Z]{26}$')]
    sku: Annotated[str, Field(min_length=1)]
    contract_item_id: Annotated[
        str | None, Field(pattern='^itm_[0-9A-HJKMNP-TV-Z]{26}$')
    ]
    unit_price_invoice: Annotated[
        Decimal,
        Field(description='Đơn giá trên hóa đơn quy về một `base_unit`, CHƯA VAT.'),
    ]
    unit_price_contract: Annotated[
        Decimal, Field(description='Đơn giá hợp đồng quy về một `base_unit`, CHƯA VAT.')
    ]
    delta_pct: Decimal
    pack_qty_contract: Decimal
    pack_qty_parsed: Decimal | None


class PriceCheckOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[PriceCheckLineResult]


class PriceHistoryInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    sku: Annotated[str, Field(min_length=1)]
    months: Annotated[int | None, Field(ge=1, le=12)] = 6


class PriceHistoryPoint(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: Annotated[str, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]
    issued_on: LocalDate
    quantity: Decimal
    unit_price: Decimal


class PriceHistoryOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    sku: Annotated[str, Field(min_length=1)]
    points: list[PriceHistoryPoint]


class PurchaseOrdersInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    vendor_id: Annotated[str | None, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')] = (
        None
    )
    purchase_order_id: Annotated[
        str | None, Field(pattern='^po_[0-9A-HJKMNP-TV-Z]{26}$')
    ] = None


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


class Status8(StrEnum):
    open = 'open'
    received = 'received'
    closed = 'closed'
    cancelled = 'cancelled'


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
    status: Status8
    created_by: Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]
    created_at: Timestamp


class GoodsReceiptsInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    vendor_id: Annotated[str | None, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')] = (
        None
    )
    purchase_order_id: Annotated[
        str | None, Field(pattern='^po_[0-9A-HJKMNP-TV-Z]{26}$')
    ] = None


class GoodsReceiptsOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    goods_receipts: list[GoodsReceipt]


class PayablesLedgerInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    vendor_id: Annotated[str | None, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')] = (
        None
    )
    purchase_order_id: Annotated[
        str | None, Field(pattern='^po_[0-9A-HJKMNP-TV-Z]{26}$')
    ] = None


class PayableLedgerEntry(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: Annotated[str, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]
    vendor_id: Annotated[str | None, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    symbol: str
    number: str
    issued_on: LocalDate | None
    due_on: LocalDate | None
    amount_vnd: SignedMoneyVnd
    status: InvoiceStatus
    paid_at: Timestamp | None
    is_this_invoice: Annotated[
        bool | None,
        Field(
            description='Code-computed (trusted) — true on the entry that is the invoice in scope. Absent when no invoice is in scope.'
        ),
    ] = None


class PayablesLedgerOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    entries: list[PayableLedgerEntry]


class ThreeWayMatchInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )


type GoodsReceiptId = Annotated[str, Field(pattern='^grn_[0-9A-HJKMNP-TV-Z]{26}$')]


class ThreeWayMatchLine(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    line_id: Annotated[str, Field(pattern='^lin_[0-9A-HJKMNP-TV-Z]{26}$')]
    sku: str | None
    po_quantity: Decimal | None
    grn_quantity: Decimal | None
    invoice_quantity: Decimal | None
    delta_quantity: Decimal | None
    within_norm: bool


class ThreeWayMatchOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    matched: bool
    missing_goods_receipt: bool
    quantity_above_norm: bool
    purchase_order_id: Annotated[
        str | None, Field(pattern='^po_[0-9A-HJKMNP-TV-Z]{26}$')
    ]
    goods_receipt_ids: list[GoodsReceiptId]
    lines: list[ThreeWayMatchLine]


class InboxInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    since: Timestamp | None = None


class InboxToolMessage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    about_this_invoice: Annotated[
        bool | None,
        Field(
            description='Code-computed (trusted) — the text names this invoice symbol/number or its exact total. Absent when no invoice is in scope; a missing flag never lowers a red code.'
        ),
    ] = None
    message_id: Annotated[str, Field(pattern='^msg_[0-9A-HJKMNP-TV-Z]{26}$')]
    from_address: str
    received_at: Timestamp
    subject: UntrustedText
    body: UntrustedText


class InboxOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    messages: list[InboxToolMessage]


class ChatMessagesInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    since: Timestamp | None = None


class Sender(StrEnum):
    tenant = 'tenant'
    counterparty = 'counterparty'


class ChatToolMessage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    message_id: Annotated[str, Field(pattern='^msg_[0-9A-HJKMNP-TV-Z]{26}$')]
    sender: Sender
    sent_at: Timestamp
    text: UntrustedText


class ChatToolThread(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    about_this_invoice: Annotated[
        bool | None,
        Field(
            description='Code-computed (trusted) — the text names this invoice symbol/number or its exact total. Absent when no invoice is in scope; a missing flag never lowers a red code.'
        ),
    ] = None
    thread_id: str
    counterparty_phone: str
    counterparty_name: UntrustedText
    messages: list[ChatToolMessage]


class ChatMessagesOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    threads: list[ChatToolThread]


class VendorRegistryInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )


class InvoiceAccountMatch(StrEnum):
    matches_verified = 'matches_verified'
    escrow_only = 'escrow_only'
    not_in_registry = 'not_in_registry'
    not_on_invoice = 'not_on_invoice'


class ApprovedVendorVerificationSummary(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    verification_id: Annotated[str, Field(pattern='^vvf_[0-9A-HJKMNP-TV-Z]{26}$')]
    vendor_account_id: Annotated[str, Field(pattern='^vac_[0-9A-HJKMNP-TV-Z]{26}$')]
    target_status: TargetStatus
    decided_at: Timestamp


class Status9(StrEnum):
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
    status: Status9
    created_at: Timestamp


class CrossAlertsInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )


class IndicatorKind(StrEnum):
    account_hash = 'account_hash'
    tax_id = 'tax_id'
    phone = 'phone'
    card_id = 'card_id'
    merchant_id = 'merchant_id'


class OfficialFraudListInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )


class Kind8(StrEnum):
    account_hash = 'account_hash'
    phone = 'phone'
    tax_id = 'tax_id'


class OfficialFraudListMatch(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    kind: Kind8
    listed: bool
    list_ref: str | None


class OfficialFraudListOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    listed: bool
    matches: list[OfficialFraudListMatch]


class EinvoicePortalInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )


class PortalRelatedInvoice(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    symbol: str
    number: str
    issued_on: LocalDate


class EinvoicePortalOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    found: bool
    invoice_status_code: Annotated[int | None, Field(ge=1, le=6)]
    invoice_status_label: str | None
    processing_status_code: Annotated[int | None, Field(ge=0, le=8)]
    processing_status_label: str | None
    illegal_flag: bool | None
    tax_authority_code: str | None
    total_vnd: SignedMoneyVnd | None
    related_invoice: PortalRelatedInvoice | None


class TaxIdLookupInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    tax_id: Annotated[
        str | None,
        Field(
            description='Bỏ trống khi điều tra hóa đơn (core luôn tra MST người bán của hóa đơn đang điều tra, bỏ qua giá trị gửi lên); bắt buộc ở các loại việc khác.',
            min_length=1,
        ),
    ] = None


class StatusCode(StrEnum):
    field_00 = '00'
    field_01 = '01'
    field_02 = '02'
    field_03 = '03'
    field_04 = '04'
    field_05 = '05'
    field_06 = '06'
    field_07 = '07'
    field_09 = '09'
    field_10 = '10'


class TaxIdLookupOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    tax_id: str
    name: str
    status_code: StatusCode
    status_label: str
    status_reason_code: str | None
    address: str


class TaxRiskListInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    tax_id: Annotated[
        str | None,
        Field(
            description='Bỏ trống khi điều tra hóa đơn (core luôn tra MST người bán của hóa đơn đang điều tra, bỏ qua giá trị gửi lên); bắt buộc ở các loại việc khác.',
            min_length=1,
        ),
    ] = None


class TaxRiskListOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    tax_id: str
    listed: bool
    list_name: str | None
    listed_on: LocalDate | None


class UtilityBillsInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    store_id: Annotated[str | None, Field(pattern='^sto_[0-9A-HJKMNP-TV-Z]{26}$')] = (
        None
    )
    months: Annotated[int | None, Field(ge=1, le=12)] = 12


class UtilityType(StrEnum):
    electricity = 'electricity'
    water = 'water'


class UtilityBillReadingItem(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    reading_id: Annotated[str, Field(pattern='^urd_[0-9A-HJKMNP-TV-Z]{26}$')]
    store_id: Annotated[str, Field(pattern='^sto_[0-9A-HJKMNP-TV-Z]{26}$')]
    utility_type: UtilityType
    billing_period: Annotated[str, Field(pattern='^\\d{4}-\\d{2}$')]
    period_start: LocalDate
    period_end: LocalDate
    total_usage: Decimal
    usage_unit: str
    total_vnd: MoneyVnd


class UtilityBillsOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    readings: list[UtilityBillReadingItem]


class UtilityBaselineInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    store_id: Annotated[str | None, Field(pattern='^sto_[0-9A-HJKMNP-TV-Z]{26}$')] = (
        None
    )
    months: Annotated[int | None, Field(ge=1, le=12)] = 12


class UtilityType1(Enum):
    electricity = 'electricity'
    water = 'water'
    NoneType_None = None


type ReadingId = Annotated[str, Field(pattern='^urd_[0-9A-HJKMNP-TV-Z]{26}$')]


class UtilityBaselineOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    store_id: Annotated[str | None, Field(pattern='^sto_[0-9A-HJKMNP-TV-Z]{26}$')]
    utility_type: UtilityType1 | None
    months: Annotated[int, Field(ge=1, le=12)]
    median_usage: Decimal | None
    normal_min_usage: Decimal | None
    normal_max_usage: Decimal | None
    median_amount_vnd: MoneyVnd | None
    normal_min_vnd: MoneyVnd | None
    normal_max_vnd: MoneyVnd | None
    current_usage: Decimal | None
    current_amount_vnd: MoneyVnd | None
    ratio_to_median: Decimal | None
    out_of_range: bool
    reading_ids: list[ReadingId]


class MomoRevenueInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    store_id: Annotated[str, Field(pattern='^sto_[0-9A-HJKMNP-TV-Z]{26}$')]
    month: Annotated[str, Field(pattern='^\\d{4}-\\d{2}$')]


class MomoRevenueOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    store_id: Annotated[str, Field(pattern='^sto_[0-9A-HJKMNP-TV-Z]{26}$')]
    month: Annotated[str, Field(pattern='^\\d{4}-\\d{2}$')]
    revenue_vnd: MoneyVnd
    transaction_count: Annotated[int, Field(ge=0)]


class AccountBalanceInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )


class AccountBalanceOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    wallet_id: Annotated[str, Field(pattern='^wal_[0-9A-HJKMNP-TV-Z]{26}$')]
    balance_vnd: MoneyVnd
    as_of: Timestamp


class SpendingLimitsInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )


class SpendingLimitsDailyBudget(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    date: LocalDate
    auto_pay_used_vnd: MoneyVnd
    auto_pay_reserved_vnd: MoneyVnd
    auto_pay_limit_vnd: MoneyVnd
    auto_pay_remaining_vnd: Annotated[
        MoneyVnd,
        Field(
            description='Hạn mức tự chi còn lại hôm nay, code tính = max(0, auto_pay_limit_vnd − auto_pay_used_vnd − auto_pay_reserved_vnd).'
        ),
    ]
    total_paid_vnd: MoneyVnd


class PaymentPolicyPreviewInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )


class Decision(StrEnum):
    ALLOW = 'ALLOW'
    REQUIRE_APPROVAL = 'REQUIRE_APPROVAL'
    DENY = 'DENY'


class AllowedMethod(StrEnum):
    single = 'single'
    bulk = 'bulk'


class PaymentPolicyPreviewOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    decision: Decision
    allowed_methods: list[AllowedMethod]
    verification_required: bool
    intent_hash: Annotated[str, Field(pattern='^[0-9a-f]{64}$')]
    payee_account_id: Annotated[
        str | None,
        Field(
            description='Null chỉ khi `decision = DENY` và người bán chưa có tài khoản trong vendor registry.',
            pattern='^vac_[0-9A-HJKMNP-TV-Z]{26}$',
        ),
    ]
    amount_vnd: MoneyVnd
    channel: Channel1
    reasons: list[GateReason]
    evaluated_at: Timestamp


class InvoiceSearchInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    status: InvoiceStatus | None = None
    severity: Severity | None = None
    vendor_id: Annotated[str | None, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')] = (
        None
    )
    store_id: Annotated[str | None, Field(pattern='^sto_[0-9A-HJKMNP-TV-Z]{26}$')] = (
        None
    )
    reason_code: ReasonCode | None = None
    issued_from: LocalDate | None = None
    issued_to: LocalDate | None = None
    due_from: Annotated[
        LocalDate | None,
        Field(
            description='Hạn trả từ ngày này (gồm cả ngày này, ngày theo giờ Việt Nam).'
        ),
    ] = None
    due_to: Annotated[
        LocalDate | None,
        Field(
            description='Hạn trả tới ngày này (gồm cả ngày này, ngày theo giờ Việt Nam).'
        ),
    ] = None
    unpaid_only: Annotated[
        bool | None,
        Field(
            description='Chỉ hóa đơn còn phải trả (new, investigating, auto_pay_eligible, pending_approval, blocked, approved, scheduled, payment_failed); bỏ paying, paid, escrow_held, no_payment_due, rejected.'
        ),
    ] = False
    limit: Annotated[int | None, Field(ge=1, le=50)] = 20


class InvoiceSearchStatusTotal(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    status: InvoiceStatus
    count: Annotated[int, Field(ge=0)]
    total_vnd: SignedMoneyVnd


class InvoiceSearchOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    summary: Annotated[
        str | None,
        Field(
            description='Kết luận tiếng Việt do code dựng; kết quả rỗng thành công là không có hóa đơn khớp, không phải thiếu dữ liệu.'
        ),
    ] = None
    next_due_invoice: Annotated[
        InvoiceSummary1 | None,
        Field(
            description='Hóa đơn chưa thanh toán đến hạn sớm nhất sau kỳ khi kỳ không có khoản phải trả; giữ nguyên phạm vi quán và bộ lọc khác.'
        ),
    ] = None
    issued_from: date_aliased | None
    issued_to: date_aliased | None
    due_from: date_aliased | None
    due_to: date_aliased | None
    items: list[InvoiceSummary1]
    total_count: Annotated[int, Field(ge=0)]
    total_vnd: SignedMoneyVnd
    by_status: list[InvoiceSearchStatusTotal]


class InvoiceExplainInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: Annotated[str, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]


class BotMemoryInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )


class BotMemoryOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    memories: list[BotMemoryReference]


class QuestionReasonLabel(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    code: ReasonCode
    label: str


class QuestionFinding(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    finding_id: str
    bot_id: str
    severity: Severity
    reason_codes: list[ReasonCode]
    reason_labels: list[QuestionReasonLabel]
    evidence: list[EvidenceRef]


class InvoiceExplainOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice: InvoiceSummary1
    findings: list[QuestionFinding]


class GroupBy(StrEnum):
    vendor = 'vendor'
    store = 'store'
    invoice_type = 'invoice_type'
    month = 'month'


class SpendingSummaryInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    from_: Annotated[LocalDate, Field(alias='from')]
    to: LocalDate
    group_by: GroupBy
    store_id: Annotated[str | None, Field(pattern='^sto_[0-9A-HJKMNP-TV-Z]{26}$')] = (
        None
    )
    vendor_id: Annotated[str | None, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')] = (
        None
    )


class SpendingSummaryGroup(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    key: str
    label: str
    invoice_count: Annotated[int, Field(ge=0)]
    total_vnd: SignedMoneyVnd
    gate_total_vnd: Annotated[
        MoneyVnd, Field(description='Tiền thực trả qua PayMatch.')
    ]
    prior_payables_total_vnd: Annotated[
        MoneyVnd, Field(description='Công nợ đã trả trước PayMatch.')
    ]


class SpendingSummaryOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    from_: Annotated[LocalDate, Field(alias='from')]
    to: LocalDate
    group_by: GroupBy
    total_vnd: SignedMoneyVnd
    invoice_count: Annotated[int, Field(ge=0)]
    groups: list[SpendingSummaryGroup]
    gate_total_vnd: Annotated[
        MoneyVnd, Field(description='Tiền thực trả qua PayMatch.')
    ]
    prior_payables_total_vnd: Annotated[
        MoneyVnd, Field(description='Công nợ đã trả trước PayMatch.')
    ]
    scope_note: str


class VendorStatsInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    vendor_id: Annotated[str, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    months: Annotated[int | None, Field(ge=1, le=12)] = 6


class VendorStatsOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    from_: Annotated[date_aliased, Field(alias='from')]
    to: date_aliased
    vendor_id: Annotated[str, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    vendor_name: str
    months: Annotated[int, Field(ge=1, le=12)]
    invoice_count: Annotated[int, Field(ge=0)]
    total_vnd: SignedMoneyVnd
    above_contract_count: Annotated[int, Field(ge=0)]
    yellow_count: Annotated[int, Field(ge=0)]
    red_count: Annotated[int, Field(ge=0)]


class PriceTrendInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    sku: Annotated[str | None, Field(min_length=1)] = None
    vendor_id: Annotated[str | None, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')] = (
        None
    )
    months: Annotated[int | None, Field(ge=1, le=12)] = 6


class QueueStatusInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )


CountsByStatusAdditionalProperty = TypeAliasType(
    "CountsByStatusAdditionalProperty", Annotated[int, Field(ge=0)]
)


class QueueStatusOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    pending_approval_summary: Annotated[
        str,
        Field(
            description='Câu tiếng Việt do code dựng, ghi đúng số hóa đơn và tổng tiền chờ duyệt.'
        ),
    ]
    blocked_summary: Annotated[
        str,
        Field(
            description='Câu tiếng Việt do code dựng, ghi đúng số hóa đơn và tổng tiền bị chặn, không phải khoản chờ duyệt.'
        ),
    ]
    counts_by_status: dict[str, CountsByStatusAdditionalProperty]
    pending_approval_count: Annotated[
        int, Field(description='Số hóa đơn ở trạng thái `pending_approval`.', ge=0)
    ]
    pending_approval_total_vnd: Annotated[
        SignedMoneyVnd | None,
        Field(
            description='Tổng tiền hóa đơn ở trạng thái `pending_approval` (null khi có hóa đơn chưa có số tiền để không giả tổng đầy đủ).'
        ),
    ]
    pending_approval_missing_amount_count: Annotated[
        int | None,
        Field(
            description='Số hóa đơn `pending_approval` chưa có số tiền (ví dụ PDF/ảnh chưa nhập tay).',
            ge=0,
        ),
    ] = 0
    pending_approval_known_total_vnd: Annotated[
        SignedMoneyVnd | None,
        Field(
            description='Tổng tiền riêng các hóa đơn `pending_approval` đã có số tiền (chỉ mang tính từng phần nếu `pending_approval_missing_amount_count > 0`).'
        ),
    ] = 0
    blocked_count: Annotated[
        int,
        Field(
            description='Số hóa đơn ở trạng thái `blocked` (bị chặn, không chờ duyệt).',
            ge=0,
        ),
    ]
    blocked_total_vnd: Annotated[
        SignedMoneyVnd | None,
        Field(
            description='Tổng tiền hóa đơn ở trạng thái `blocked` (null khi có hóa đơn chưa có số tiền).'
        ),
    ]
    blocked_missing_amount_count: Annotated[
        int | None, Field(description='Số hóa đơn `blocked` chưa có số tiền.', ge=0)
    ] = 0
    blocked_known_total_vnd: Annotated[
        SignedMoneyVnd | None,
        Field(description='Tổng tiền riêng các hóa đơn `blocked` đã có số tiền.'),
    ] = 0
    nearest_due_on: Annotated[
        LocalDate | None,
        Field(
            description='Hạn trả sớm nhất trong các hóa đơn `pending_approval`; null khi không có.'
        ),
    ]


class UtilitySummaryInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    store_id: Annotated[str | None, Field(pattern='^sto_[0-9A-HJKMNP-TV-Z]{26}$')] = (
        None
    )
    months: Annotated[int | None, Field(ge=1, le=12)] = 12


class UtilityType2(StrEnum):
    electricity = 'electricity'
    water = 'water'


class UtilitySummaryStoreItem(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    from_month: Annotated[str, Field(pattern='^\\d{4}-\\d{2}$')]
    to_month: Annotated[str, Field(pattern='^\\d{4}-\\d{2}$')]
    store_id: Annotated[str, Field(pattern='^sto_[0-9A-HJKMNP-TV-Z]{26}$')]
    store_name: str
    utility_type: UtilityType2
    latest_amount_vnd: MoneyVnd
    median_amount_vnd: Annotated[
        MoneyVnd | None,
        Field(
            description='Trung vị tối đa 12 kỳ trước kỳ mới nhất, không phụ thuộc cửa sổ hiển thị.'
        ),
    ]
    comparable_months: Annotated[int, Field(ge=0)]
    comparison_note: str
    out_of_range_months: Annotated[
        int | None,
        Field(
            description='Số kỳ vượt khoảng bình thường trong các kỳ so được; null khi không kỳ nào so được.',
            ge=0,
        ),
    ]


class UtilitySummaryOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    current_month: Annotated[
        str | None,
        Field(
            description='Tháng hiện tại theo giờ Việt Nam.', pattern='^\\d{4}-\\d{2}$'
        ),
    ] = None
    stores_with_current_data_count: Annotated[
        int | None,
        Field(description='Số quán có ít nhất một số đo tháng hiện tại.', ge=0),
    ] = None
    stores_without_current_data_count: Annotated[
        int | None,
        Field(description='Số quán được phép xem không có số đo tháng hiện tại.', ge=0),
    ] = None
    readings_with_current_data_count: Annotated[
        int | None, Field(description='Số bản ghi điện nước tháng hiện tại.', ge=0)
    ] = None
    readings_without_current_data_count: Annotated[
        int | None,
        Field(
            description='Số cặp quán và loại điện nước đã đăng ký thiếu số đo tháng hiện tại.',
            ge=0,
        ),
    ] = None
    compared_stores_count: Annotated[
        int | None,
        Field(
            description='Số quán có ít nhất một bản ghi tháng hiện tại so được với lịch sử.',
            ge=0,
        ),
    ] = None
    not_comparable_stores_count: Annotated[
        int | None,
        Field(
            description='Số quán có ít nhất một bản ghi tháng hiện tại chưa đủ lịch sử; có thể trùng quán so được ở loại điện nước khác.',
            ge=0,
        ),
    ] = None
    compared_readings_count: Annotated[
        int | None,
        Field(
            description='Số bản ghi tháng hiện tại có lịch sử trước đó để so sánh.',
            ge=0,
        ),
    ] = None
    not_comparable_readings_count: Annotated[
        int | None,
        Field(
            description='Số bản ghi tháng hiện tại chưa đủ lịch sử để so sánh.', ge=0
        ),
    ] = None
    months: Annotated[int, Field(ge=1, le=12)]
    stores: list[UtilitySummaryStoreItem]


class PaymentHistoryInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    from_: Annotated[LocalDate, Field(alias='from')]
    to: LocalDate
    vendor_id: Annotated[str | None, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')] = (
        None
    )


class PaymentHistoryItem(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    payment_intent_id: Annotated[
        str | None, Field(pattern='^pi_[0-9A-HJKMNP-TV-Z]{26}$')
    ]
    invoice_id: Annotated[str, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]
    vendor_id: Annotated[str | None, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    vendor_name: str | None
    paid_on: LocalDate
    settled_at: Timestamp
    amount_vnd: MoneyVnd
    channel: Channel1 | None
    payment_id: str | None
    source: Source1
    source_label: Annotated[
        str,
        Field(
            description='Nhãn nguồn để hiển thị; dùng PayMatch cho nguồn thanh toán trong ứng dụng.'
        ),
    ]
    symbol: str | None
    number: str | None


class PaymentHistoryOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    from_: Annotated[date_aliased, Field(alias='from')]
    to: date_aliased
    payments: list[PaymentHistoryItem]
    total_vnd: MoneyVnd
    invoice_count: Annotated[int, Field(ge=0)]
    scope_note: str
    gate_total_vnd: Annotated[
        MoneyVnd, Field(description='Tiền thực trả qua PayMatch.')
    ]
    prior_payables_total_vnd: MoneyVnd


class DailyDigestInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    date: LocalDate | None = None
    due_days: Annotated[int | None, Field(ge=1, le=30)] = 7


class Severity3(Enum):
    green = 'green'
    yellow = 'yellow'
    red = 'red'
    NoneType_None = None


class DigestUpcomingPayment(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: str
    vendor_name: str
    number: str
    amount_vnd: int | None
    scheduled_for: Annotated[
        date_aliased | None,
        Field(
            description='Business day the money leaves the wallet (VN date); null while the approval waits to be scheduled.'
        ),
    ]
    by_mandate: bool
    store_name: str | None
    severity: Severity3 | None


class DigestMoneyCount(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    count: Annotated[int, Field(ge=0)]
    total_vnd: SignedMoneyVnd | None


class Source3(StrEnum):
    email = 'email'
    bill_pay = 'bill_pay'
    upload = 'upload'
    scenario = 'scenario'


class DigestSourceBucket(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    source: Source3
    source_label: str
    count: Annotated[int, Field(ge=0)]
    total_vnd: SignedMoneyVnd | None


class Severity4(StrEnum):
    green = 'green'
    yellow = 'yellow'
    red = 'red'
    pending = 'pending'


class DigestSeverityBucket(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    severity: Severity4
    label: str
    count: Annotated[int, Field(ge=0)]
    total_vnd: SignedMoneyVnd | None
    share_pct: Annotated[float, Field(ge=0.0, le=100.0)]


class DigestPayment(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: str
    vendor_name: str
    number: str
    amount_vnd: MoneyVnd
    settled_at: Timestamp
    source_label: str


class DigestBlockedInvoice(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: str
    vendor_name: str
    symbol: str
    number: str
    amount_vnd: SignedMoneyVnd | None
    received_on: LocalDate
    due_on: LocalDate | None
    store_name: str | None
    reason_labels: list[str]


class DigestApprovalInvoice(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: str
    vendor_name: str
    symbol: str
    number: str
    amount_vnd: SignedMoneyVnd | None
    severity: Severity | None
    received_on: LocalDate
    due_on: LocalDate | None
    store_name: str | None
    reason_labels: list[str]
    bulk_eligible: bool


class DigestDueDay(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    date: LocalDate
    count: Annotated[int, Field(ge=0)]
    total_vnd: SignedMoneyVnd | None
    height_pct: Annotated[float, Field(ge=0.0, le=100.0)]


class DigestDueVsBalance(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    window_days: Annotated[int, Field(ge=1, le=30)]
    from_: Annotated[LocalDate, Field(alias='from')]
    to: LocalDate
    due: DigestMoneyCount
    undated: DigestMoneyCount
    wallet_balance_vnd: MoneyVnd | None
    wallet_as_of: Timestamp | None
    remaining_vnd: SignedMoneyVnd | None
    sufficient: bool | None
    days: list[DigestDueDay]


class DigestMissingAmountCounts(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    new_today: Annotated[int, Field(ge=0)]
    awaiting_approval: Annotated[int, Field(ge=0)]
    blocked: Annotated[int, Field(ge=0)]
    due_window: Annotated[int, Field(ge=0)]


class DigestSummaryRow(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    group: str
    label: str
    invoice_count: Annotated[int | None, Field(ge=0)]
    total_vnd: SignedMoneyVnd | None
    total_vnd_label: str
    missing_amount_count: Annotated[int, Field(ge=0)]


class DailyDigestOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    date: LocalDate
    as_of: Timestamp
    new_today: DigestMoneyCount
    new_by_source: list[DigestSourceBucket]
    by_severity: list[DigestSeverityBucket]
    auto_paid_today: DigestMoneyCount
    auto_paid_payments: list[DigestPayment]
    upcoming: DigestMoneyCount | None = None
    upcoming_payments: Annotated[
        list[DigestUpcomingPayment] | None,
        Field(
            description='Approved or scheduled invoices that will be paid on a coming day, earliest first; by_mandate marks those the auto-pay rule approved without anyone tapping approve.'
        ),
    ] = None
    blocked: DigestMoneyCount
    blocked_invoices: list[DigestBlockedInvoice]
    awaiting_approval: DigestMoneyCount
    awaiting_approval_invoices: list[DigestApprovalInvoice]
    bulk_eligible: DigestMoneyCount
    bulk_eligible_invoice_ids: list[str]
    approval_guidance: str
    can_approve: bool
    can_bulk_approve: bool
    due_vs_balance: DigestDueVsBalance
    summary_lines: list[str]
    scope_note: str
    suggested_actions: list[ProposedAction]
    missing_amount_counts: DigestMissingAmountCounts | None = None
    summary_table_rows: Annotated[
        list[DigestSummaryRow] | None, Field(validate_default=True)
    ] = []


class FindingForSupervisor(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    finding_id: Annotated[str, Field(pattern='^fnd_[0-9A-HJKMNP-TV-Z]{26}$')]
    bot_id: Annotated[str, Field(min_length=1)]
    severity: Severity
    reason_codes: Annotated[list[ReasonCode], Field(min_length=1)]
    evidence: list[EvidenceRef]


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


class TraceEventPhase(StrEnum):
    start = 'start'
    end = 'end'
    point = 'point'


class TraceSpanKind(StrEnum):
    supervisor = 'supervisor'
    bot = 'bot'
    tool = 'tool'
    rewrite = 'rewrite'
    load_skill = 'load_skill'


class TraceSpanName(StrEnum):
    supervisor_run = 'supervisor.run'
    supervisor_step = 'supervisor.step'
    bot_run = 'bot.run'
    tool_invoke = 'tool.invoke'
    tool_local_denied = 'tool.local_denied'
    skill_load = 'skill.load'
    query_rewrite = 'query.rewrite'


class TraceEventSource(StrEnum):
    runtime = 'runtime'
    runtime_local = 'runtime_local'


class TraceSpanStatus(StrEnum):
    running = 'running'
    ok = 'ok'
    error = 'error'
    denied = 'denied'
    timeout = 'timeout'
    invalid_output = 'invalid_output'
    incomplete = 'incomplete'


class TraceSkillUsed(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    skill_id: Annotated[str, Field(max_length=80, min_length=1)]
    version: Annotated[int, Field(ge=1)]
    content_sha256: Annotated[str | None, Field(pattern='^[0-9a-f]{64}$')] = None


class SourceCounts(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    all: Annotated[int, Field(ge=0)]
    email: Annotated[int, Field(ge=0)]
    utility_bill: Annotated[int, Field(ge=0)]
    chat: Annotated[int, Field(ge=0)]
    upload: Annotated[int, Field(ge=0)]


class SourceType(StrEnum):
    email = 'email'
    utility_bill = 'utility_bill'
    chat = 'chat'
    upload = 'upload'


class SourceItem(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    source_id: str
    source_type: SourceType
    source_label: str
    received_at: Timestamp | None
    period_label: str | None = None
    sender: UntrustedText | None
    title: UntrustedText
    content: UntrustedText | None
    untrusted_notice: str
    invoice_id: str | None
    invoice_number: str | None
    invoice_symbol: str | None
    invoice_status: InvoiceStatus | None
    invoice_severity: Severity | None
    store_id: str | None
    store_name: str | None
    vendor_name: str | None


class MerchantSourcesResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[SourceItem]
    next_cursor: str | None
    counts: SourceCounts
    truncated: bool | None = False
    truncation_notice: str | None = None


type DailyDigestResponse = DailyDigestOutput


class BotState(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
    )
    bot_id: str
    state: str
    severity: str | None = None


class JobStatus(StrEnum):
    queued = 'queued'
    running = 'running'
    completed = 'completed'
    failed = 'failed'


class AnalysisProposal(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_ids: list[str]
    count: Annotated[int, Field(ge=1)]
    total_vnd: int
    unknown_amount_count: Annotated[int, Field(ge=0)]
    source_labels: list[str]
    summary: str
    label: str


class MemorySubjectType(StrEnum):
    vendor = 'vendor'
    store = 'store'


class BotMemoryStatus(StrEnum):
    active = 'active'
    expired = 'expired'
    superseded = 'superseded'
    revoked = 'revoked'


class MemoryProposalStatus(StrEnum):
    pending = 'pending'
    approved = 'approved'
    rejected = 'rejected'
    expired = 'expired'


class BotMemorySourceKind(StrEnum):
    merchant_note = 'merchant_note'
    merchant_proposal = 'merchant_proposal'
    finding_proposal = 'finding_proposal'


class MemoryProposalSourceKind(StrEnum):
    merchant_proposal = 'merchant_proposal'
    finding_proposal = 'finding_proposal'


class BotMemoryRevisionAction(StrEnum):
    created = 'created'
    edited = 'edited'
    superseded = 'superseded'
    revoked = 'revoked'


class MemoryEvidenceRef(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    tool_call_id: Annotated[
        str | None, Field(pattern='^tcl_[0-9A-HJKMNP-TV-Z]{26}$')
    ] = None
    finding_id: Annotated[str | None, Field(pattern='^fnd_[0-9A-HJKMNP-TV-Z]{26}$')] = (
        None
    )
    label: Annotated[str, Field(max_length=200, min_length=1)]
    where: Annotated[str | None, Field(max_length=200)] = None


class BotMemoryRevision(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    revision_id: Annotated[str, Field(pattern='^mrv_[0-9A-HJKMNP-TV-Z]{26}$')]
    memory_id: Annotated[str, Field(pattern='^mem_[0-9A-HJKMNP-TV-Z]{26}$')]
    version: Annotated[int, Field(ge=1)]
    action: BotMemoryRevisionAction
    content: str
    expires_at: Timestamp
    actor_id: Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]
    actor_name: str
    note: str | None
    created_at: Timestamp


class BotMemory(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    memory_id: Annotated[str, Field(pattern='^mem_[0-9A-HJKMNP-TV-Z]{26}$')]
    bot_id: Annotated[str, Field(max_length=64, min_length=1)]
    subject_type: MemorySubjectType
    subject_id: Annotated[str, Field(pattern='^(ven|sto)_[0-9A-HJKMNP-TV-Z]{26}$')]
    subject_name: str
    content: Annotated[str, Field(max_length=500, min_length=1)]
    provenance: Provenance
    source_kind: BotMemorySourceKind
    source_finding_id: Annotated[
        str | None, Field(pattern='^fnd_[0-9A-HJKMNP-TV-Z]{26}$')
    ]
    source_proposal_id: Annotated[
        str | None, Field(pattern='^mpr_[0-9A-HJKMNP-TV-Z]{26}$')
    ]
    source_evidence_refs: list[MemoryEvidenceRef]
    status: BotMemoryStatus
    version: Annotated[int, Field(ge=1)]
    etag: str
    supersedes_memory_id: Annotated[
        str | None, Field(pattern='^mem_[0-9A-HJKMNP-TV-Z]{26}$')
    ]
    superseded_by_memory_id: Annotated[
        str | None, Field(pattern='^mem_[0-9A-HJKMNP-TV-Z]{26}$')
    ]
    created_by: str
    created_by_name: str
    approved_by: Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]
    approved_by_name: str
    approved_at: Timestamp
    updated_by: Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]
    updated_by_name: str
    revoked_by: Annotated[str | None, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]
    revoked_by_name: str | None
    revoked_at: Timestamp | None
    revoke_reason: str | None
    expires_at: Timestamp
    created_at: Timestamp
    updated_at: Timestamp


class BotMemoryDetail(BotMemory):
    model_config = ConfigDict(
        populate_by_name=True,
    )
    revisions: list[BotMemoryRevision]


class BotMemoryListResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[BotMemory]
    next_cursor: str | None


class CreateBotMemoryRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    subject_type: MemorySubjectType
    subject_id: Annotated[str, Field(pattern='^(ven|sto)_[0-9A-HJKMNP-TV-Z]{26}$')]
    content: Annotated[str, Field(max_length=500, min_length=1)]
    ttl_days: Annotated[int | None, Field(ge=1, le=365)] = None
    supersedes_memory_id: Annotated[
        str | None, Field(pattern='^mem_[0-9A-HJKMNP-TV-Z]{26}$')
    ] = None


class UpdateBotMemoryRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    content: Annotated[str, Field(max_length=500, min_length=1)]
    ttl_days: Annotated[int | None, Field(ge=1, le=365)] = None
    note: Annotated[str | None, Field(max_length=300)] = None


class RevokeBotMemoryRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    reason: Annotated[str | None, Field(max_length=300)] = None


class ProposedByType(StrEnum):
    user = 'user'
    bot = 'bot'


class MemoryProposal(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    proposal_id: Annotated[str, Field(pattern='^mpr_[0-9A-HJKMNP-TV-Z]{26}$')]
    bot_id: Annotated[str, Field(max_length=64, min_length=1)]
    subject_type: MemorySubjectType
    subject_id: Annotated[str, Field(pattern='^(ven|sto)_[0-9A-HJKMNP-TV-Z]{26}$')]
    subject_name: str
    content: Annotated[str, Field(max_length=500, min_length=1)]
    provenance: Provenance
    source_kind: MemoryProposalSourceKind
    source_finding_id: Annotated[
        str | None, Field(pattern='^fnd_[0-9A-HJKMNP-TV-Z]{26}$')
    ]
    source_job_id: Annotated[str | None, Field(pattern='^job_[0-9A-HJKMNP-TV-Z]{26}$')]
    source_attempt: Annotated[int | None, Field(ge=1)]
    source_evidence_refs: list[MemoryEvidenceRef]
    supersedes_memory_id: Annotated[
        str | None, Field(pattern='^mem_[0-9A-HJKMNP-TV-Z]{26}$')
    ]
    proposed_ttl_days: Annotated[int | None, Field(ge=1, le=365)]
    status: MemoryProposalStatus
    version: Annotated[int, Field(ge=1)]
    etag: str
    proposed_by_type: ProposedByType
    proposed_by_id: str
    proposed_by_name: str
    reviewed_by: Annotated[str | None, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]
    reviewed_by_name: str | None
    reviewed_at: Timestamp | None
    decision_note: str | None
    approved_memory_id: Annotated[
        str | None, Field(pattern='^mem_[0-9A-HJKMNP-TV-Z]{26}$')
    ]
    expires_at: Timestamp
    created_at: Timestamp
    updated_at: Timestamp


class MemoryProposalListResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[MemoryProposal]
    next_cursor: str | None


class CreateMemoryProposalRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    subject_type: MemorySubjectType
    subject_id: Annotated[str, Field(pattern='^(ven|sto)_[0-9A-HJKMNP-TV-Z]{26}$')]
    content: Annotated[str, Field(max_length=500, min_length=1)]
    ttl_days: Annotated[int | None, Field(ge=1, le=365)] = None
    supersedes_memory_id: Annotated[
        str | None, Field(pattern='^mem_[0-9A-HJKMNP-TV-Z]{26}$')
    ] = None


class ApproveMemoryProposalRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    ttl_days: Annotated[int | None, Field(ge=1, le=365)] = None
    note: Annotated[str | None, Field(max_length=300)] = None


class RejectMemoryProposalRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    note: Annotated[str | None, Field(max_length=300)] = None


class MemoryProposalDecisionResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    proposal: MemoryProposal
    memory: BotMemory | None


type StoreName = Annotated[str, Field(min_length=1)]


type VendorName = Annotated[str, Field(min_length=1)]


class InvoiceTrace(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[InvoiceTraceStep]


class InvoiceDocumentMeta(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    document_id: Annotated[str, Field(pattern='^doc_[0-9A-HJKMNP-TV-Z]{26}$')]
    format: Format
    sha256: Annotated[str, Field(pattern='^[0-9a-f]{64}$')]
    received_at: Timestamp


class RelatedInvoice(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    relation: Relation
    symbol: str
    number: str
    issued_on: LocalDate


class UntrustedMessageItem(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    message_id: Annotated[str, Field(pattern='^msg_[0-9A-HJKMNP-TV-Z]{26}$')]
    channel: Channel
    received_at: Timestamp
    body: UntrustedText


class InvoiceUntrustedFields(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    seller_name: UntrustedText
    seller_address: UntrustedText
    seller_phone: Annotated[
        UntrustedText | None,
        Field(
            description='NBan/SDThoai. Chỉ dùng để băm thành indicator `phone` cho cảnh báo chéo; KHÔNG BAO GIỜ là số gọi lại xác minh (luôn dùng `phone_on_file` của registry).'
        ),
    ] = None
    seller_bank_account: UntrustedSellerBankAccount | None
    payment_terms: UntrustedText | None
    other_info: list[UntrustedOtherInfoItem]
    messages: list[UntrustedMessageItem]


class InvoiceRejection(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    reason_code: str
    at: Timestamp


class InvoiceLine(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    line_id: Annotated[str, Field(pattern='^lin_[0-9A-HJKMNP-TV-Z]{26}$')]
    position: Annotated[int, Field(ge=1)]
    kind: Kind
    item_code: UntrustedText | None
    name: UntrustedText
    unit: UntrustedText | None
    quantity: Decimal | None
    unit_price: Decimal | None
    discount_vnd: SignedMoneyVnd | None
    amount_vnd: SignedMoneyVnd | None
    vat_rate: str | None
    arithmetic_ok: bool


class Brief(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    brief_id: Annotated[str, Field(pattern='^brf_[0-9A-HJKMNP-TV-Z]{26}$')]
    job_id: Annotated[str, Field(pattern='^job_[0-9A-HJKMNP-TV-Z]{26}$')]
    lines: Annotated[list[UntrustedText], Field(max_length=5)]
    cited_evidence: list[EvidenceRef]
    model: str
    prompt_hash: str


class ApprovalSummary(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    approval_id: Annotated[str, Field(pattern='^apv_[0-9A-HJKMNP-TV-Z]{26}$')]
    method: ApprovalMethod
    status: Status
    approver_user_id: Annotated[
        str | None, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')
    ]
    created_at: Timestamp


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


class MerchantVendorSummary(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    vendor_id: VendorId
    name: Name
    tax_id: TaxId
    phone_on_file_masked: PhoneOnFileMasked
    status: StatusModel
    created_at: CreatedAt
    account_status: AccountStatus | None


class VendorAccount(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    vendor_account_id: Annotated[str, Field(pattern='^vac_[0-9A-HJKMNP-TV-Z]{26}$')]
    vendor_id: Annotated[str, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    kind: Kind2
    bank_code: str | None
    bank_name: str | None
    account_number_masked: str | None
    merchant_id: str | None
    account_name: Annotated[str, Field(min_length=1)]
    status: VendorAccountStatus
    verified_at: Timestamp | None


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


class CreateVendorRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: InvoiceId
    phone_on_file: Annotated[
        str,
        Field(
            description='Số liên hệ do chủ chuỗi lấy từ hợp đồng, không lấy từ hóa đơn hay tin nhắn.',
            min_length=1,
            pattern='.*\\S.*',
        ),
    ]
    email: str | None = None


class ApproveVendorVerificationResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    verification: VendorVerification
    account: VendorAccount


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


class InvoicePage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[InvoiceSummary]
    next_cursor: str | None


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


class ApproveInvoiceResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    approval: Approval
    invoice: InvoiceSummary


class RejectInvoiceResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice: InvoiceSummary
    adjustment_request: AdjustmentRequest | None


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


class EscrowPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[Escrow]
    next_cursor: str | None


class MerchantPurchaseOrderLine(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    sku: Sku
    name: Annotated[
        str,
        Field(
            description='Tên mặt hàng theo hợp đồng của nhà cung cấp, để hiển thị thay cho SKU.',
            min_length=1,
        ),
    ]
    quantity: Quantity
    unit_price: UnitPrice


class MerchantPurchaseOrder(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    purchase_order_id: PurchaseOrderId
    vendor_id: VendorId
    vendor_name: Annotated[str, Field(min_length=1)]
    store_id: StoreId
    store_name: Annotated[str, Field(min_length=1)]
    lines: Annotated[list[MerchantPurchaseOrderLine], Field(min_length=1)]
    total_vnd: TotalVnd
    status: StatusModel1
    created_by: CreatedBy
    created_at: CreatedAt


class PurchaseOrderPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[MerchantPurchaseOrder]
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
    status: Status6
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
    memory_references: list[BotMemoryReference] | None = None
    status: Annotated[
        Status7 | None, Field(description='Chỉ tin assistant; tin user luôn null.')
    ]
    citations: list[MessageCitation]
    unverified_values: list[str]
    tables: list[MessageTable]
    proposed_actions: list[ProposedAction]
    job_id: Annotated[str | None, Field(pattern='^job_[0-9A-HJKMNP-TV-Z]{26}$')]
    created_at: Timestamp


class StatisticsResponse(PaymentHistoryResponse):
    model_config = ConfigDict(
        populate_by_name=True,
    )
    pending: MoneyCount
    blocked: MoneyCount
    pending_invoices: list[MoneyInvoice]
    blocked_invoices: list[MoneyInvoice]
    rejected: MoneyCount
    rejected_invoices: list[MoneyInvoice]
    by_vendor: list[VendorSpending]
    by_day: list[PaidDay]


class DailySummaryResponse(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
    )
    auto_paid_payments: list[MerchantPayment]
    approved_invoices: list[ApprovedMoneyInvoice]
    date: date_aliased
    auto_paid: MoneyCount
    bulk_approved: MoneyCount
    single_approved: MoneyCount
    pending: MoneyCount
    blocked_count: int
    failed_payments: list[InvoiceSummary]
    payments: list[MerchantPayment]
    pending_invoices: list[MoneyInvoice]
    blocked_invoices: list[MoneyInvoice]


type MerchantPriceTrends = PriceTrendOutput


class ToolDefinition(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    tool_id: Annotated[str, Field(pattern='^[a-z][a-z0-9_]*$')]
    description: Annotated[str, Field(min_length=1)]
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    default_provenance: Provenance
    scope: Literal['tenant']


class BotSessionGrant(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    bot_id: Annotated[str, Field(min_length=1)]
    bot_version: Annotated[int, Field(ge=1)]
    description: str
    manifest: BotManifest
    skills: list[BotSkillContent]
    role_md: str | None = None
    prompt_skills: Annotated[list[BotSkillContent] | None, Field(max_length=32)] = None
    prefetch: list[PrefetchItem]
    capability_token: Annotated[str, Field(min_length=1)]
    token_exp: Timestamp


class QuestionHistoryAssistantMessage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    role: Literal['assistant']
    message_id: Annotated[str, Field(pattern='^cmg_[0-9A-HJKMNP-TV-Z]{26}$')]
    citations: list[AnswerCitationInput]
    turn_refs: Annotated[
        list[QuestionTurnRef] | None,
        Field(description='Chứng từ theo thứ tự xuất hiện trong nguồn của lượt này.'),
    ] = None


type QuestionHistoryMessage = Annotated[
    QuestionHistoryUserMessage | QuestionHistoryAssistantMessage,
    Field(discriminator='role', title='QuestionHistoryMessage'),
]


class QuestionSessionContext(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    messages: list[QuestionHistoryMessage]
    user: SessionUserContext
    today: Annotated[
        LocalDate,
        Field(
            description='Ngày hiện tại theo đồng hồ của core (giờ VN; đồng hồ sim-world khi demo).'
        ),
    ]
    invoice_id: Annotated[
        str | None,
        Field(
            description='Hóa đơn gắn với hội thoại hoặc tham chiếu đã phân giải và kiểm quyền.',
            pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$',
        ),
    ] = None
    purchase_order_id: Annotated[
        str | None,
        Field(
            description='Đơn nhập hàng gắn với hội thoại hoặc tham chiếu đã phân giải và kiểm quyền.',
            pattern='^po_[0-9A-HJKMNP-TV-Z]{26}$',
        ),
    ] = None
    resolution: Annotated[
        Resolution | None,
        Field(description='Kết quả phân giải do Core xác định trước khi gọi model.'),
    ] = None


class ProfessionalPromptContext(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    revision: Annotated[str, Field(pattern='^sha256:[0-9a-f]{64}$')]
    safety_frame_md: str
    business_context_md: str
    chief_accountant_role_md: str
    chief_accountant_md: str
    chief_accountant_question_md: str
    bot_question_md: str
    max_skill_loads: Annotated[int, Field(ge=1, le=32)]
    selected_model_config: ModelConfig | None = None


class BotAnswerFactInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    key: FactKey
    value: str | int | float
    tool_call_id: Annotated[str, Field(pattern='^tcl_[0-9A-HJKMNP-TV-Z]{26}$')]


class BotAnswerSubmission(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    bot_id: Annotated[str, Field(min_length=1)]
    facts: list[BotAnswerFactInput]
    reason_codes: list[ReasonCode]


class Invoice(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: Annotated[str, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]
    store_id: Annotated[str | None, Field(pattern='^sto_[0-9A-HJKMNP-TV-Z]{26}$')]
    vendor_id: Annotated[str | None, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    purchase_order_id: Annotated[
        str | None, Field(pattern='^po_[0-9A-HJKMNP-TV-Z]{26}$')
    ]
    vendor_name: str | None
    seller_tax_id: str
    symbol: str
    number: str
    issued_on: LocalDate | None
    invoice_type: InvoiceType
    total_vnd: SignedMoneyVnd | None
    status: InvoiceStatus
    severity: Severity | None
    reason_codes: list[ReasonCode]
    verification_required: bool
    due_on: LocalDate | None
    scheduled_for: LocalDate | None
    updated_at: Timestamp
    source: InvoiceSource
    duplicate_of: Annotated[str | None, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]
    manual_fields: ManualFieldsMeta | None
    document: Annotated[InvoiceDocumentMeta1, Field(title='InvoiceDocumentMeta')]
    buyer_tax_id: str
    currency: Literal['VND']
    subtotal_vnd: SignedMoneyVnd | None
    vat_total_vnd: SignedMoneyVnd | None
    vat_breakdown: list[VatBreakdownItem]
    tax_authority_code: str | None
    einvoice_provider_tax_id: str | None
    related_invoice: RelatedInvoice1 | None
    lines: list[InvoiceLine]
    untrusted: Annotated[InvoiceUntrustedFields1, Field(title='InvoiceUntrustedFields')]
    brief: Brief | None
    findings_summary: list[FindingSummaryItem]
    approval: ApprovalSummary | None
    payment: InvoicePaymentSummary | None
    escrow: InvoiceEscrowSummary | None
    allowed_actions: list[AllowedAction]
    etag: str


class PurchaseOrdersOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    purchase_orders: list[PurchaseOrder]


class VendorRegistryOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_account_match: Annotated[
        InvoiceAccountMatch,
        Field(
            description='Code so số TK in trên hóa đơn (untrusted) với số TK đầy đủ trong danh bạ (bot chỉ thấy số đã che). matches_verified = mọi số trên HĐ là TK verified; escrow_only = có số chỉ khớp TK escrow_only; not_in_registry = có số không có trong danh bạ; not_on_invoice = HĐ không in số TK.'
        ),
    ]
    vendor: Vendor | None
    accounts: list[VendorAccount]
    approved_verifications: list[ApprovedVendorVerificationSummary]


class CrossAlertHitItem(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    cross_alert_id: Annotated[str, Field(pattern='^cxa_[0-9A-HJKMNP-TV-Z]{26}$')]
    indicator_kind: IndicatorKind
    reason_codes: list[ReasonCode]
    published_at: Timestamp


class CrossAlertsOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    matched: bool
    hits: list[CrossAlertHitItem]


class SpendingLimitsOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    mandate: Mandate1 | None
    platform_limits: PlatformLimits1
    daily_budget: Annotated[
        SpendingLimitsDailyBudget, Field(title='SpendingLimitsDailyBudget')
    ]


class JobTraceEventItem(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    event_id: Annotated[str, Field(max_length=80, min_length=1)]
    span_id: Annotated[str, Field(max_length=80, min_length=1)]
    parent_span_id: Annotated[str | None, Field(max_length=80)] = None
    phase: TraceEventPhase
    kind: TraceSpanKind
    name: TraceSpanName
    source: TraceEventSource
    bot_id: Annotated[str | None, Field(max_length=64)] = None
    bot_version: Annotated[int | None, Field(ge=1)] = None
    tool_id: Annotated[str | None, Field(max_length=64)] = None
    tool_call_id: Annotated[
        str | None, Field(pattern='^tcl_[0-9A-HJKMNP-TV-Z]{26}$')
    ] = None
    correlation_id: Annotated[str | None, Field(max_length=80)] = None
    model: Annotated[str | None, Field(max_length=128)] = None
    prompt_hash: Annotated[
        str | None, Field(pattern='^(sha256:[0-9a-f]{64}|system)$')
    ] = None
    skills_used: Annotated[
        list[TraceSkillUsed] | None, Field(max_length=32, validate_default=True)
    ] = []
    status: TraceSpanStatus
    error_code: TraceErrorCode | None = None
    provenance: Provenance | None = None
    at: Timestamp
    duration_ms: Annotated[int | None, Field(ge=0)] = None


class JobTraceEventsRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    worker_id: Annotated[str, Field(max_length=128, min_length=1)]
    attempt: Annotated[int, Field(ge=1)]
    events: Annotated[list[JobTraceEventItem], Field(max_length=100, min_length=1)]


class AnalysisRow(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: str
    job_id: str
    vendor_name: str
    total_vnd: int | None
    source_label: str
    status: InvoiceStatus
    severity: Severity | None
    job_status: JobStatus
    bot_states: list[BotState]
    reason: str
    reason_labels: Annotated[
        list[str],
        Field(
            description='Vietnamese reason labels excluding OK, deduplicated by code and ordered by descending severity floor; ties preserve source order. Legacy reason is unchanged.'
        ),
    ]
    auto_paid_vnd: int | None
    primary_action: str


class AnalysisBatch(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    batch_id: str
    created_at: Timestamp
    completed_count: Annotated[int, Field(ge=0)]
    total_count: Annotated[int, Field(ge=1)]
    rows: list[AnalysisRow]
    bulk_candidate_invoice_ids: Annotated[
        list[str],
        Field(
            description='Code-selected mandate-eligible completed invoices; existing bulk preview rechecks Gate before approval.'
        ),
    ]


class ConversationAnalysis(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    proposal: AnalysisProposal | None
    batches: list[AnalysisBatch]


type LinesModel = Annotated[list[MerchantPurchaseOrderLine], Field(min_length=1)]


class MerchantInvoice(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoice_id: Annotated[str, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]
    store_id: Annotated[str | None, Field(pattern='^sto_[0-9A-HJKMNP-TV-Z]{26}$')]
    vendor_id: Annotated[str | None, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    purchase_order_id: Annotated[
        str | None, Field(pattern='^po_[0-9A-HJKMNP-TV-Z]{26}$')
    ]
    vendor_name: str | None
    seller_tax_id: str
    symbol: str
    number: str
    issued_on: LocalDate | None
    invoice_type: InvoiceType
    total_vnd: SignedMoneyVnd | None
    status: InvoiceStatus
    severity: Severity | None
    reason_codes: list[ReasonCode]
    verification_required: bool
    due_on: LocalDate | None
    scheduled_for: LocalDate | None
    updated_at: Timestamp
    source: InvoiceSource
    duplicate_of: Annotated[str | None, Field(pattern='^inv_[0-9A-HJKMNP-TV-Z]{26}$')]
    manual_fields: ManualFieldsMeta | None
    document: Annotated[InvoiceDocumentMeta, Field(title='InvoiceDocumentMeta')]
    buyer_tax_id: str
    currency: Literal['VND']
    subtotal_vnd: SignedMoneyVnd | None
    vat_total_vnd: SignedMoneyVnd | None
    vat_breakdown: list[VatBreakdownItem]
    tax_authority_code: str | None
    einvoice_provider_tax_id: str | None
    related_invoice: RelatedInvoice | None
    lines: list[InvoiceLine]
    untrusted: Annotated[InvoiceUntrustedFields, Field(title='InvoiceUntrustedFields')]
    brief: Brief | None
    findings_summary: list[FindingSummaryItem]
    approval: ApprovalSummary | None
    payment: InvoicePaymentSummary | None
    escrow: InvoiceEscrowSummary | None
    brief_outdated: Annotated[
        str | None,
        Field(
            description='Câu tiếng Việt do code viết khi tờ trình đã cũ so với dữ liệu hiện tại (kết luận hệ thống mới sau tờ trình, ví dụ cảnh báo chéo, hoặc phiếu nhập hàng xác nhận sau tờ trình); null khi tờ trình còn khớp.'
        ),
    ] = None
    rejection: Annotated[
        InvoiceRejection | None,
        Field(
            description='Lý do và thời điểm chủ chuỗi từ chối; null khi hóa đơn không ở trạng thái rejected. Ghi chú tự do không được lưu nên không trả.'
        ),
    ] = None
    allowed_actions: list[AllowedAction]
    etag: str
    original_filename: Annotated[
        str | None,
        Field(description='Tên file gốc từ invoice_documents, không tin cậy.'),
    ] = None
    received_at: Annotated[
        Timestamp | None, Field(description='Thời điểm máy chủ nhận chứng từ gốc.')
    ] = None


class BotVersion(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    version: Annotated[int, Field(ge=1)]
    status: Status1
    manifest: BotManifest
    created_by: str
    created_at: AwareDatetime
    reviewed_by: str | None


type Mandate = Mandate1


class VendorPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[MerchantVendorSummary]
    next_cursor: str | None


class VendorDetail(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    vendor_id: Annotated[str, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    name: Annotated[str, Field(min_length=1)]
    tax_id: Annotated[str, Field(min_length=1)]
    phone_on_file_masked: Annotated[str, Field(min_length=1)]
    status: StatusModel
    created_at: Timestamp
    accounts: list[VendorAccount]
    contracts: list[VendorContract]


class VendorVerificationPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[VendorVerification]
    next_cursor: str | None


class NotificationPage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    items: list[Notification]
    next_cursor: str | None


class PurchaseOrderDetail(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    purchase_order_id: PurchaseOrderId
    vendor_id: VendorId
    vendor_name: VendorName
    store_id: StoreId
    store_name: StoreName
    lines: LinesModel
    total_vnd: TotalVnd
    status: StatusModel1
    created_by: CreatedBy
    created_at: CreatedAt
    goods_receipts: list[GoodsReceipt]
    invoices: list[InvoiceSummary]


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
    status: Status6
    created_at: Timestamp
    updated_at: Timestamp
    messages: list[Message]


class SupervisorSessionGrant(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    capability_token: Annotated[str, Field(min_length=1)]
    token_exp: Timestamp
    tools: list[ToolDefinition]


class JobSessionResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    professional_prompt: ProfessionalPromptContext | None = None
    memory_proposals_enabled: Annotated[
        bool | None,
        Field(
            description='Cho phép bot điều tra gửi đề xuất ghi nhớ có căn cứ để chờ duyệt.'
        ),
    ] = None
    budget: SessionBudget
    supervisor: SupervisorSessionGrant
    bots: list[BotSessionGrant]
    required_bot_ids: list[str]
    skipped: list[SkippedBotItem]
    context: InvestigateSessionContext | QuestionSessionContext | ReportSessionContext


class InvoicesOutput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    invoices: list[Invoice]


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
