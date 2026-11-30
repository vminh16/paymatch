# generated — do not edit

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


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


type Timestamp = Annotated[
    AwareDatetime,
    Field(
        description='Thời điểm RFC 3339 có múi giờ (ví dụ 2026-11-26T09:15:00+07:00).',
        title='Timestamp',
    ),
]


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


class KillSwitch(BaseModel):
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
    items: list[KillSwitch]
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


class StaffSessionResponse(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    staff_jwt: Annotated[str, Field(min_length=1)]
    expires_at: Timestamp
    staff: StaffProfile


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
