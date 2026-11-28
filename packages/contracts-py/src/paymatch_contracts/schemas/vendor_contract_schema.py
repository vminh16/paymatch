# generated — do not edit

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from . import contract_item_schema, local_date_schema


class Status(StrEnum):
    draft = 'draft'
    active = 'active'
    ended = 'ended'


type ActivatedBy = Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]


class VendorContract(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    contract_id: Annotated[str, Field(pattern='^ctr_[0-9A-HJKMNP-TV-Z]{26}$')]
    vendor_id: Annotated[str, Field(pattern='^ven_[0-9A-HJKMNP-TV-Z]{26}$')]
    status: Status
    valid_from: local_date_schema.LocalDate
    valid_to: local_date_schema.LocalDate | None
    items: list[contract_item_schema.ContractItem]
    activated_by: ActivatedBy | None
