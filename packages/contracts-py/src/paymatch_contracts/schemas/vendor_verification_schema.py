# generated — do not edit

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from . import timestamp_schema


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
    at: timestamp_schema.Timestamp


class Status(StrEnum):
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


class Kind(StrEnum):
    invoice = 'invoice'
    message = 'message'
    manual = 'manual'


class VendorVerificationOrigin(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    kind: Kind
    ref_id: str | None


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
    status: Status
    decided_by: DecidedBy | None
    decided_at: timestamp_schema.Timestamp | None
    decision_note: str | None
