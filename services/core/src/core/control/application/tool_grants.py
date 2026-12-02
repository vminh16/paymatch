"""Grant version pins and live authorization for internal tool calls."""

from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from core.shared.errors import ProblemError


def current_grants(conn: psycopg.Connection, tenant_id: str) -> dict[str, int]:
    rows = conn.execute(
        "SELECT tool_id, version FROM control.tool_grants WHERE tenant_id = %s AND enabled",
        (tenant_id,),
    ).fetchall()
    return {row["tool_id"]: row["version"] for row in rows}


def pinned_grants(conn: psycopg.Connection, job: dict[str, Any]) -> dict[str, int] | None:
    row = conn.execute(
        "SELECT tool_grant_versions FROM core.job_attempts WHERE tenant_id = %s AND job_id = %s AND attempt = %s",
        (job["tenant_id"], job["job_id"], job["attempt"]),
    ).fetchone()
    return row["tool_grant_versions"] if row else None


def pin_grants(conn: psycopg.Connection, job: dict[str, Any], versions: dict[str, int]) -> None:
    conn.execute(
        """
        UPDATE core.job_attempts SET tool_grant_versions = %s
        WHERE tenant_id = %s AND job_id = %s AND attempt = %s AND tool_grant_versions IS NULL
        """,
        (Jsonb(versions), job["tenant_id"], job["job_id"], job["attempt"]),
    )


def effective_grants(conn: psycopg.Connection, job: dict[str, Any], *, opening: bool = False) -> dict[str, int]:
    current = current_grants(conn, job["tenant_id"])
    pinned = pinned_grants(conn, job)
    if pinned is not None:
        return {tool: version for tool, version in pinned.items() if current.get(tool) == version}
    if opening:
        return current
    # A session opened before the migration has only version-1 grants that predate its attempt.
    rows = conn.execute(
        """
        SELECT g.tool_id
        FROM control.tool_grants g JOIN core.job_attempts a ON a.tenant_id = g.tenant_id
        WHERE a.tenant_id = %s AND a.job_id = %s AND a.attempt = %s
          AND g.created_at <= a.started_at AND g.version = 1 AND g.enabled
        """,
        (job["tenant_id"], job["job_id"], job["attempt"]),
    ).fetchall()
    return {row["tool_id"]: 1 for row in rows}


def require_grant_version(conn: psycopg.Connection, tenant_id: str, tool_id: str, version: int) -> None:
    row = conn.execute(
        "SELECT control.lock_tool_grant_version(%s, %s) AS version", (tenant_id, tool_id)
    ).fetchone()
    if row["version"] != version:
        raise tool_not_granted()


def live_token_grants(conn: psycopg.Connection, job: dict[str, Any], claims: dict[str, Any]) -> dict[str, int]:
    current = effective_grants(conn, job)
    tools = claims.get("tools") or []
    signed = claims.get("tool_grant_versions")
    if signed is None:
        signed = dict.fromkeys(tools, 1)
    return {tool: current[tool] for tool in tools if tool in current and current[tool] == signed.get(tool)}


def tool_not_granted() -> ProblemError:
    return ProblemError(403, "TOOL_NOT_GRANTED", "Tool grant unavailable", "Quyền công cụ không còn hiệu lực.")
