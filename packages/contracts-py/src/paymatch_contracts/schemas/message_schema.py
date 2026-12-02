# generated — do not edit

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from . import bot_memory_reference_schema, proposed_action_schema, timestamp_schema


class Role(StrEnum):
    user = 'user'
    assistant = 'assistant'


class Status(StrEnum):
    pending = 'pending'
    completed = 'completed'
    failed = 'failed'


class Kind(StrEnum):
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
    kind: Kind
    id: str | None = None
    from_: Annotated[date | None, Field(alias='from')] = None
    to: date | None = None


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


class Message(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    message_id: Annotated[str, Field(pattern='^cmg_[0-9A-HJKMNP-TV-Z]{26}$')]
    conversation_id: Annotated[str, Field(pattern='^cnv_[0-9A-HJKMNP-TV-Z]{26}$')]
    role: Role
    text: str
    memory_references: list[bot_memory_reference_schema.BotMemoryReference] | None = (
        None
    )
    status: Annotated[
        Status | None, Field(description='Chỉ tin assistant; tin user luôn null.')
    ]
    citations: list[MessageCitation]
    unverified_values: list[str]
    tables: list[MessageTable]
    proposed_actions: list[proposed_action_schema.ProposedAction]
    job_id: Annotated[str | None, Field(pattern='^job_[0-9A-HJKMNP-TV-Z]{26}$')]
    created_at: timestamp_schema.Timestamp
