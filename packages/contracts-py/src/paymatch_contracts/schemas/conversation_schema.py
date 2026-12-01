# generated — do not edit

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from . import timestamp_schema


class Status(StrEnum):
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


class Conversation(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    conversation_id: Annotated[str, Field(pattern='^cnv_[0-9A-HJKMNP-TV-Z]{26}$')]
    user_id: Annotated[str, Field(pattern='^usr_[0-9A-HJKMNP-TV-Z]{26}$')]
    title: Annotated[str | None, Field(max_length=200)]
    context: ConversationContext | None
    status: Status
    created_at: timestamp_schema.Timestamp
    updated_at: timestamp_schema.Timestamp
