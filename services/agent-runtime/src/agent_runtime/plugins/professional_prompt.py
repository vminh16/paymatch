"""Compose versioned system prompts and load only explicitly granted skills."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass

from paymatch_contracts.internal import BotSkillContent, TraceSkillUsed

from agent_runtime.domain.safety import strip_yaml_frontmatter
from agent_runtime.plugins.loader import parse_skill_markdown

_SKILL_ID = re.compile(r"[a-z][a-z0-9_-]{0,79}")


@dataclass(frozen=True)
class PromptSkill:
    metadata: TraceSkillUsed
    description: str
    body: str

    @property
    def reference(self) -> str:
        return f"{self.metadata.skill_id}@{self.metadata.version}"


class SkillLoader:
    def __init__(self, grants: Sequence[BotSkillContent], *, max_loads: int) -> None:
        self._skills: dict[str, PromptSkill] = {}
        self._used: dict[str, TraceSkillUsed] = {}
        self._max_loads = max_loads
        for grant in grants:
            if not _SKILL_ID.fullmatch(grant.skill_id):
                raise ValueError("Invalid skill identifier in the job session")
            parsed = parse_skill_markdown(grant.content_md, fallback_skill_id=grant.skill_id)
            body = strip_yaml_frontmatter(grant.content_md).strip()
            if not body or parsed.skill_id != grant.skill_id or parsed.version != grant.version:
                raise ValueError("Skill content does not match the job session")
            digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
            metadata = TraceSkillUsed(skill_id=grant.skill_id, version=grant.version, content_sha256=digest)
            skill = PromptSkill(metadata, parsed.description, body)
            if skill.reference in self._skills:
                raise ValueError("Duplicate skill in the job session")
            self._skills[skill.reference] = skill

    @property
    def catalog(self) -> str:
        if not self._skills:
            return ""
        descriptions = [
            f"- {skill.reference}. {skill.description}".rstrip()
            for skill in self._skills.values()
        ]
        return "\n".join(
            ["## Kỹ năng có thể nạp", "Gọi load_skill với đúng mã và phiên bản trong danh sách khi cần.", *descriptions]
        )

    @property
    def skills_used(self) -> list[TraceSkillUsed]:
        return list(self._used.values())

    def load(self, skill_id: str) -> tuple[str, bool]:
        skill = self._skills.get(skill_id)
        if skill is None:
            return "Kỹ năng này không được cấp cho phiên.", False
        if skill_id in self._used:
            return "Kỹ năng này đã được nạp.", True
        if len(self._used) >= self._max_loads:
            return "Phiên đã dùng hết số kỹ năng được phép nạp.", False
        metadata = skill.metadata
        self._used[skill_id] = metadata
        return (
            f'<skill id="{metadata.skill_id}" version="{metadata.version}">\n{skill.body}\n</skill>',
            True,
        )


def compose_professional_prompt(
    safety_frame: str,
    business_context: str,
    role: str,
    catalog: str = "",
    mode_instructions: str = "",
) -> tuple[str, str]:
    parts = [
        strip_yaml_frontmatter(text).strip()
        for text in (safety_frame, business_context, role, catalog, mode_instructions)
        if text
    ]
    prompt = "\n\n---\n\n".join(part for part in parts if part)
    return prompt, f"sha256:{hashlib.sha256(prompt.encode('utf-8')).hexdigest()}"
