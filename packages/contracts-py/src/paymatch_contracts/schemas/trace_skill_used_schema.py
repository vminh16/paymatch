# generated — do not edit

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class TraceSkillUsed(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        populate_by_name=True,
    )
    skill_id: Annotated[str, Field(max_length=80, min_length=1)]
    version: Annotated[int, Field(ge=1)]
    content_sha256: Annotated[str | None, Field(pattern='^[0-9a-f]{64}$')] = None
