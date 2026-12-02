# generated — do not edit

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from . import timestamp_schema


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
    expires_at: timestamp_schema.Timestamp
