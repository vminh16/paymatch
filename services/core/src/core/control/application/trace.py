"""Core operational trace metadata persistence, gateway recording, and batch retention cleanup."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from core.control.domain.trace import (
    UNKNOWN_TOOL_ID,
    build_attempt_snapshot,
    normalize_trace_error_code,
    normalize_trace_tool_id,
    sanitize_model_name,
    sanitize_prompt_hash,
    sanitize_skills_used,
    sanitize_span_id,
)
from core.persistence.db import Database
from core.shared.ids import new_id

logger = logging.getLogger(__name__)


@dataclass
class TraceMetrics:
    """In-process observability counters for trace ingest, auxiliary write failures, and 401 auth rejects."""

    unverified_token_rejections: int = 0
    aux_write_failures: int = 0
    events_ingested: int = 0
    events_deduplicated: int = 0


def update_attempt_session_snapshot(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    job_id: str,
    attempt: int,
    worker_id: str,
    lease_expires_at: datetime,
    bots: Sequence[dict[str, Any]],
    skipped: Sequence[dict[str, str]],
    required_bot_ids: Sequence[str],
    trace_id: str | None = None,
    model: str | None = None,
) -> None:
    """Persist per-attempt bot version & skill snapshot inside the session transaction."""
    snap = build_attempt_snapshot(
        bots=bots,
        skipped=skipped,
        required_bot_ids=required_bot_ids,
        model=model,
    )
    conn.execute(
        """
        INSERT INTO core.job_attempts (
            tenant_id, job_id, attempt, worker_id, status, trace_id,
            started_at, lease_expires_at, bot_versions, bot_skills,
            skipped_bots, required_bot_ids, model, updated_at
        )
        VALUES (
            %s, %s, %s, %s, 'running', %s,
            clock_timestamp(), %s, %s, %s,
            %s, %s, %s, clock_timestamp()
        )
        ON CONFLICT (tenant_id, job_id, attempt) DO UPDATE SET
            trace_id = COALESCE(core.job_attempts.trace_id, EXCLUDED.trace_id),
            lease_expires_at = EXCLUDED.lease_expires_at,
            bot_versions = CASE
                WHEN core.job_attempts.bot_versions = '{}'::jsonb THEN EXCLUDED.bot_versions
                ELSE core.job_attempts.bot_versions
            END,
            bot_skills = CASE
                WHEN core.job_attempts.bot_skills = '{}'::jsonb THEN EXCLUDED.bot_skills
                ELSE core.job_attempts.bot_skills
            END,
            skipped_bots = CASE
                WHEN core.job_attempts.skipped_bots = '[]'::jsonb THEN EXCLUDED.skipped_bots
                ELSE core.job_attempts.skipped_bots
            END,
            required_bot_ids = CASE
                WHEN cardinality(core.job_attempts.required_bot_ids) = 0 THEN EXCLUDED.required_bot_ids
                ELSE core.job_attempts.required_bot_ids
            END,
            model = COALESCE(core.job_attempts.model, EXCLUDED.model),
            updated_at = clock_timestamp()
        """,
        (
            tenant_id,
            job_id,
            attempt,
            worker_id,
            trace_id,
            lease_expires_at,
            Jsonb(snap["bot_versions"]),
            Jsonb(snap["bot_skills"]),
            Jsonb(snap["skipped_bots"]),
            snap["required_bot_ids"],
            snap["model"],
        ),
    )


def update_attempt_lease_expiry(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    job_id: str,
    attempt: int,
    lease_expires_at: datetime,
) -> None:
    conn.execute(
        """
        UPDATE core.job_attempts
        SET lease_expires_at = %s, updated_at = clock_timestamp()
        WHERE tenant_id = %s AND job_id = %s AND attempt = %s AND status = 'running'
        """,
        (lease_expires_at, tenant_id, job_id, attempt),
    )


def lookup_attempt_bot_version(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    job_id: str,
    attempt: int,
    bot_id: str,
) -> int:
    """Resolve the pinned bot_version from the attempt snapshot (falls back to active version or 1)."""
    row = conn.execute(
        """
        SELECT bot_versions FROM core.job_attempts
        WHERE tenant_id = %s AND job_id = %s AND attempt = %s
        """,
        (tenant_id, job_id, attempt),
    ).fetchone()
    if row and isinstance(row.get("bot_versions"), dict):
        ver = row["bot_versions"].get(bot_id)
        if isinstance(ver, int) and not isinstance(ver, bool) and ver >= 1:
            return ver
    # Fallback for legacy attempts without job_attempts snapshot: read active_version from control
    b_row = conn.execute(
        """
        SELECT active_version FROM control.bot_definitions
        WHERE bot_id = %s AND (tenant_id = '' OR tenant_id = %s) AND archived = FALSE
        ORDER BY (tenant_id = %s) DESC LIMIT 1
        """,
        (bot_id, tenant_id, tenant_id),
    ).fetchone()
    if b_row and isinstance(b_row.get("active_version"), int) and b_row["active_version"] >= 1:
        return int(b_row["active_version"])
    return 1


def mark_attempt_finished(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    job_id: str,
    attempt: int,
    status: str,
    error_code: str | None = None,
) -> None:
    """Finalize core.job_attempts inside the same transaction as :complete or :fail."""
    safe_code = normalize_trace_error_code(error_code)
    conn.execute(
        """
        UPDATE core.job_attempts
        SET status = %s,
            ended_at = clock_timestamp(),
            duration_ms = GREATEST(0, FLOOR(EXTRACT(EPOCH FROM (clock_timestamp() - started_at)) * 1000)::INT),
            error_code = COALESCE(%s, error_code),
            updated_at = clock_timestamp()
        WHERE tenant_id = %s AND job_id = %s AND attempt = %s AND status = 'running'
        """,
        (status, safe_code, tenant_id, job_id, attempt),
    )


def ingest_runtime_trace_events(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    job_id: str,
    attempt: int,
    events: Sequence[Any],
    known_tool_ids: frozenset[str],
    trace_id: str | None = None,
    metrics: TraceMetrics | None = None,
) -> tuple[int, int]:
    """Persist a validated batch of runtime trace events idempotently under active lease lock."""
    ingested = 0
    deduped = 0

    if trace_id:
        conn.execute(
            """
            UPDATE core.job_attempts
            SET trace_id = COALESCE(trace_id, %s), updated_at = clock_timestamp()
            WHERE tenant_id = %s AND job_id = %s AND attempt = %s
            """,
            (trace_id, tenant_id, job_id, attempt),
        )

    for ev in events:
        event_id = str(ev.event_id)
        receipt = conn.execute(
            """
            INSERT INTO core.job_trace_event_receipts (tenant_id, job_id, attempt, event_id)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (tenant_id, job_id, attempt, event_id) DO NOTHING
            RETURNING event_id
            """,
            (tenant_id, job_id, attempt, event_id),
        ).fetchone()
        if receipt is None:
            deduped += 1
            continue

        ingested += 1
        span_id = str(ev.span_id)
        parent_span_id = sanitize_span_id(ev.parent_span_id)
        phase = ev.phase.value if hasattr(ev.phase, "value") else str(ev.phase)
        kind = ev.kind.value if hasattr(ev.kind, "value") else str(ev.kind)
        name = ev.name.value if hasattr(ev.name, "value") else str(ev.name)
        source = ev.source.value if hasattr(ev.source, "value") else str(ev.source)
        bot_id = str(ev.bot_id) if ev.bot_id else None
        bot_version = int(ev.bot_version) if ev.bot_version is not None else None
        safe_tool_id = normalize_trace_tool_id(ev.tool_id, known_tool_ids)
        tool_call_id = str(ev.tool_call_id) if ev.tool_call_id else None
        correlation_id = sanitize_span_id(ev.correlation_id)
        model = sanitize_model_name(ev.model)
        prompt_hash = sanitize_prompt_hash(ev.prompt_hash)
        skills_used = sanitize_skills_used(
            [s.model_dump(mode="json") if hasattr(s, "model_dump") else dict(s) for s in (ev.skills_used or [])]
        )
        status = ev.status.value if hasattr(ev.status, "value") else str(ev.status)
        error_code = normalize_trace_error_code(
            ev.error_code.value if hasattr(ev.error_code, "value") else ev.error_code
        )
        provenance = (
            ev.provenance.value
            if hasattr(ev.provenance, "value")
            else (str(ev.provenance) if ev.provenance else None)
        )
        at = ev.at
        duration_ms = int(ev.duration_ms) if ev.duration_ms is not None and int(ev.duration_ms) >= 0 else None

        ended_at = at if phase in {"end", "point"} else None

        conn.execute(
            """
            INSERT INTO core.job_trace_spans (
                tenant_id, job_id, attempt, span_id, parent_span_id,
                kind, name, source, bot_id, bot_version, tool_id, tool_call_id,
                correlation_id, model, prompt_hash, skills_used, status, error_code,
                provenance, started_at, ended_at, duration_ms, last_event_id
            )
            VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s
            )
            ON CONFLICT (tenant_id, job_id, attempt, span_id) DO UPDATE SET
                parent_span_id = COALESCE(EXCLUDED.parent_span_id, core.job_trace_spans.parent_span_id),
                bot_id = COALESCE(EXCLUDED.bot_id, core.job_trace_spans.bot_id),
                bot_version = COALESCE(EXCLUDED.bot_version, core.job_trace_spans.bot_version),
                tool_id = COALESCE(EXCLUDED.tool_id, core.job_trace_spans.tool_id),
                tool_call_id = COALESCE(EXCLUDED.tool_call_id, core.job_trace_spans.tool_call_id),
                correlation_id = COALESCE(EXCLUDED.correlation_id, core.job_trace_spans.correlation_id),
                model = COALESCE(EXCLUDED.model, core.job_trace_spans.model),
                prompt_hash = COALESCE(EXCLUDED.prompt_hash, core.job_trace_spans.prompt_hash),
                skills_used = CASE
                    WHEN jsonb_array_length(EXCLUDED.skills_used) > 0 THEN EXCLUDED.skills_used
                    ELSE core.job_trace_spans.skills_used
                END,
                status = CASE
                    WHEN EXCLUDED.ended_at IS NOT NULL THEN EXCLUDED.status
                    WHEN core.job_trace_spans.ended_at IS NOT NULL THEN core.job_trace_spans.status
                    ELSE EXCLUDED.status
                END,
                error_code = COALESCE(EXCLUDED.error_code, core.job_trace_spans.error_code),
                provenance = COALESCE(EXCLUDED.provenance, core.job_trace_spans.provenance),
                started_at = LEAST(core.job_trace_spans.started_at, EXCLUDED.started_at),
                ended_at = COALESCE(EXCLUDED.ended_at, core.job_trace_spans.ended_at),
                duration_ms = COALESCE(EXCLUDED.duration_ms, core.job_trace_spans.duration_ms),
                last_event_id = EXCLUDED.last_event_id
            """,
            (
                tenant_id,
                job_id,
                attempt,
                span_id,
                parent_span_id,
                kind,
                name,
                source,
                bot_id,
                bot_version,
                safe_tool_id,
                tool_call_id,
                correlation_id,
                model,
                prompt_hash,
                Jsonb(skills_used),
                status,
                error_code,
                provenance,
                at,
                ended_at,
                duration_ms,
                event_id,
            ),
        )

        # Record runtime_local denials (unadvertised tool or ungranted skill) into job_tool_events
        # with tool_call_id = NULL (NEVER core.tool_calls!) so prefetch/citation never accept denials.
        if source == "runtime_local" and status == "denied" and kind in {"tool", "load_skill"}:
            denied_tool = safe_tool_id or ("load_skill" if kind == "load_skill" else UNKNOWN_TOOL_ID)
            denied_code = error_code or ("SKILL_NOT_GRANTED" if kind == "load_skill" else "TOOL_NOT_GRANTED_LOCAL")
            conn.execute(
                """
                INSERT INTO core.job_tool_events (
                    event_id, tenant_id, job_id, attempt, bot_id, bot_version,
                    tool_id, tool_call_id, source, status, error_code, provenance,
                    parent_span_id, correlation_id, started_at, ended_at, duration_ms
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s,
                    %s, NULL, 'runtime_local', 'denied', %s, NULL,
                    %s, %s, %s, %s, %s
                )
                ON CONFLICT (event_id) DO NOTHING
                """,
                (
                    event_id,
                    tenant_id,
                    job_id,
                    attempt,
                    bot_id or "supervisor",
                    bot_version,
                    denied_tool,
                    denied_code,
                    parent_span_id,
                    correlation_id or span_id,
                    at,
                    at,
                    duration_ms,
                ),
            )

    if metrics is not None:
        metrics.events_ingested += ingested
        metrics.events_deduplicated += deduped
    return ingested, deduped


def record_gateway_tool_event_safe(
    database: Database,
    *,
    tenant_id: str,
    job_id: str,
    attempt: int,
    worker_id: str,
    bot_id: str,
    bot_version: int | None,
    tool_id: str,
    tool_call_id: str | None,
    status: str,
    error_code: str | None,
    provenance: str | None,
    parent_span_id: str | None,
    correlation_id: str | None,
    started_at: datetime,
    ended_at: datetime,
    duration_ms: int | None,
    known_tool_ids: frozenset[str],
    metrics: TraceMetrics | None = None,
) -> bool:
    """Record auxiliary core-gateway tool metadata via narrow SECURITY DEFINER path.

    Runs in its own short transaction so auxiliary logging failures NEVER alter tool/job outcomes.
    Works for active attempts AND verified historical attempts (for gateway LEASE_LOST logging).
    """
    safe_tool = normalize_trace_tool_id(tool_id, known_tool_ids) or UNKNOWN_TOOL_ID
    safe_err = normalize_trace_error_code(error_code)
    event_id = new_id("tev")
    try:
        with database.connect() as conn:
            with conn.transaction():
                row = conn.execute(
                    """
                    SELECT core.record_gateway_tool_event(
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                    ) AS recorded
                    """,
                    (
                        event_id,
                        tenant_id,
                        job_id,
                        int(attempt),
                        worker_id,
                        bot_id,
                        int(bot_version) if bot_version is not None else None,
                        safe_tool,
                        tool_call_id,
                        status,
                        safe_err,
                        provenance,
                        sanitize_span_id(parent_span_id),
                        sanitize_span_id(correlation_id),
                        started_at,
                        ended_at,
                        int(duration_ms) if duration_ms is not None and duration_ms >= 0 else None,
                    ),
                ).fetchone()
                return bool(row and row.get("recorded"))
    except Exception as exc:  # noqa: BLE001
        if metrics is not None:
            metrics.aux_write_failures += 1
        logger.warning("Auxiliary gateway tool trace write failed for job=%s tool=%s: %s", job_id, safe_tool, exc)
        return False


def prune_expired_trace_metadata(
    conn: psycopg.Connection,
    *,
    now_wall: datetime,
    metadata_retention_days: int,
    audit_retention_days: int,
    batch_size: int = 500,
) -> dict[str, int]:
    """Batch-prune operational trace metadata & trace read audit beyond configured retention."""
    metadata_cutoff = now_wall - timedelta(days=max(1, int(metadata_retention_days)))
    audit_cutoff = now_wall - timedelta(days=max(1, int(audit_retention_days)))
    row = conn.execute(
        "SELECT core.prune_trace_metadata(%s, %s, %s) AS stats",
        (metadata_cutoff, audit_cutoff, max(1, int(batch_size))),
    ).fetchone()
    stats = (row or {}).get("stats") or {}
    return {str(k): int(v) for k, v in dict(stats).items()}
