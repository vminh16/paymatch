# generated — do not edit

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from . import (
    decimal_schema,
    local_date_schema,
    signed_money_vnd_schema,
    untrusted_text_schema,
)


class Kind(StrEnum):
    goods_service = 'goods_service'
    promotion = 'promotion'
    trade_discount = 'trade_discount'
    note = 'note'
    special_goods = 'special_goods'


class ManualInvoiceLine(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    position: Annotated[int, Field(ge=1)]
    kind: Kind
    item_code: untrusted_text_schema.UntrustedText | None
    name: untrusted_text_schema.UntrustedText
    unit: untrusted_text_schema.UntrustedText | None
    quantity: decimal_schema.Decimal | None
    unit_price: decimal_schema.Decimal | None
    discount_vnd: signed_money_vnd_schema.SignedMoneyVnd | None
    amount_vnd: signed_money_vnd_schema.SignedMoneyVnd | None
    vat_rate: str | None


class ManualInvoiceFields(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    seller_tax_id: Annotated[str, Field(min_length=1, pattern='\\S')]
    symbol: Annotated[str, Field(min_length=1, pattern='\\S')]
    number: Annotated[str, Field(pattern='^[0-9]+$')]
    issued_on: local_date_schema.LocalDate
    total_vnd: signed_money_vnd_schema.SignedMoneyVnd
    vat_total_vnd: signed_money_vnd_schema.SignedMoneyVnd
    lines: list[ManualInvoiceLine] | None = None
