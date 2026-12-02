"""Read the system-authored prompt release and pin it under the active job lease."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

_ROOT = Path(__file__).resolve().parents[6]
_SKILL_ID = re.compile(r"^skill_id: ([a-z][a-z0-9_-]{0,79})$", re.MULTILINE)
_VERSION = re.compile(r"^version: ([1-9]\d*)$", re.MULTILINE)


def _read_skill(path: Path) -> dict[str, Any]:
    markdown = path.read_text(encoding="utf-8")
    metadata, delimiter, body = markdown.removeprefix("---\n").partition("\n---\n")
    name = _SKILL_ID.search(metadata)
    version = _VERSION.search(metadata)
    if not markdown.startswith("---\n") or not delimiter or not body.strip() or not name or not version:
        raise ValueError(f"Invalid professional skill asset: {path.name}")
    return {"skill_id": name[1], "version": int(version[1]), "content_md": markdown}


def load_professional_prompt(max_skill_loads: int) -> dict[str, Any]:
    prompts = _ROOT / "services" / "agent-runtime" / "prompts"
    shared = {
        f"{name}_md": (prompts / f"{name}.md").read_text(encoding="utf-8")
        for name in (
            "safety_frame", "business_context", "chief_accountant_role", "chief_accountant",
            "chief_accountant_question", "bot_question",
        )
    }
    safety_start, _, safety_end = shared["safety_frame_md"].partition("\n## 3b.")
    if safety_end:
        shared["safety_frame_md"] = safety_start + "\n\n## 4." + safety_end.split("\n## 4.", 1)[1]
    bots = {}
    for role in sorted((_ROOT / "plugins" / "bots").glob("*/role.md")):
        skills = [_read_skill(path) for path in sorted((role.parent / "skills").glob("*.md"))]
        if not skills or len({(s["skill_id"], s["version"]) for s in skills}) != len(skills) or len(skills) > 32:
            raise ValueError(f"Invalid professional skill inventory: {role.parent.name}")
        bots[role.parent.name] = {"role_md": role.read_text(encoding="utf-8"), "prompt_skills": skills}
    if not bots:
        raise ValueError("No professional bot assets found")
    shared["max_skill_loads"] = max_skill_loads
    manifest = json.dumps({"shared": shared, "bots": bots}, sort_keys=True, ensure_ascii=False)
    shared["revision"] = f"sha256:{hashlib.sha256(manifest.encode('utf-8')).hexdigest()}"
    return {"shared": shared, "bots": bots}


def read_attempt_prompt(
    conn: psycopg.Connection,
    job: Mapping[str, Any],
) -> tuple[dict[str, Any] | None, dict[str, int] | None]:
    row = conn.execute(
        """
        SELECT professional_prompt, bot_versions FROM core.job_attempts
        WHERE tenant_id = %s AND job_id = %s AND attempt = %s
        """,
        (job["tenant_id"], job["job_id"], job["attempt"]),
    ).fetchone()
    if not row or row.get("professional_prompt") is None:
        return None, None
    release = row["professional_prompt"]
    return release, row["bot_versions"] if release else None


def pin_attempt_prompt(
    conn: psycopg.Connection,
    job: Mapping[str, Any],
    release: dict[str, Any],
) -> None:
    conn.execute(
        """
        UPDATE core.job_attempts SET professional_prompt = %s
        WHERE tenant_id = %s AND job_id = %s AND attempt = %s AND professional_prompt IS NULL
        """,
        (Jsonb(release), job["tenant_id"], job["job_id"], job["attempt"]),
    )


def allowed_skill_hashes(
    release: dict[str, Any] | None,
    bot_id: str,
) -> dict[tuple[str, int], str]:
    bot = (release or {}).get("bots", {}).get(bot_id, {})
    return {
        (skill["skill_id"], skill["version"]): hashlib.sha256(
            skill["content_md"].partition("\n---\n")[2].strip().encode("utf-8")
        ).hexdigest()
        for skill in bot.get("prompt_skills", [])
    }
