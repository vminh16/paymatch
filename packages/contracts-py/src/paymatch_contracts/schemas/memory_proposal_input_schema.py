# generated — do not edit

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class SubjectType(StrEnum):
    vendor = 'vendor'
    store = 'store'


type ToolCallId = Annotated[str, Field(pattern='^tcl_[0-9A-HJKMNP-TV-Z]{26}$')]


class MemoryProposalInput(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    subject_type: SubjectType
    content: Annotated[str, Field(max_length=500, min_length=1)]
    tool_call_ids: Annotated[list[ToolCallId], Field(max_length=5, min_length=1)]
