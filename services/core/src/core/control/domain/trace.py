"""Pure domain allowlists, normalization, and projection helpers for Phase 2 A2 Console trace (no I/O)."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any

UNKNOWN_TOOL_ID = "__unknown_tool__"
LOCAL_TRACE_TOOLS: frozenset[str] = frozenset({"load_skill"})

ALLOWLISTED_TRACE_ERROR_CODES: frozenset[str] = frozenset(
    {
        "TOOL_NOT_GRANTED",
        "TOOL_NOT_GRANTED_LOCAL",
        "SKILL_NOT_GRANTED",
        "UNKNOWN_TOOL",
        "KILL_SWITCH_ACTIVE",
        "LEASE_LOST",
        "INVALID_INPUT",
        "NOT_FOUND",
        "BOT_TIMEOUT",
        "BOT_INVALID_OUTPUT",
        "BOT_NOT_RUN",
        "BOT_DISABLED",
        "UPSTREAM_TIMEOUT",
        "UPSTREAM_UNAVAILABLE",
        "UNTRUSTED_DATA_BLOCKED",
        "LLM_ERROR",
        "RUNTIME_ERROR",
        "TOOL_ERROR",
        "UNSUPPORTED_TASK_TYPE",
    }
)

ALLOWLISTED_SPAN_KINDS: frozenset[str] = frozenset({"supervisor", "bot", "tool", "rewrite", "load_skill"})
ALLOWLISTED_SPAN_STATUSES: frozenset[str] = frozenset(
    {"running", "ok", "error", "denied", "timeout", "invalid_output", "incomplete"}
)
ALLOWLISTED_MISSING_REASONS: frozenset[str] = frozenset(
    {"legacy_no_trace_rows", "incomplete_span", "missing_runtime_spans", "lease_lost"}
)

_SPAN_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")
_PROMPT_HASH_RE = re.compile(r"^(sha256:[0-9a-f]{64}|system)$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9_.:/@-]{1,128}$")
_JOB_ID_RE = re.compile(r"^job_[0-9A-HJKMNP-TV-Z]{26}$")
_TENANT_REF_RE = re.compile(r"^tref_[0-9a-f]{16}$")


def is_valid_job_id(value: str | None) -> bool:
    return bool(value and _JOB_ID_RE.fullmatch(value))


def is_valid_tenant_ref(value: str | None) -> bool:
    return bool(value and _TENANT_REF_RE.fullmatch(value))


def sanitize_span_id(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = value.strip()
    return cleaned if _SPAN_ID_RE.fullmatch(cleaned) else None


def normalize_trace_tool_id(tool_id: str | None, known_tool_ids: frozenset[str] | set[str]) -> str | None:
    """Normalize tool IDs against the registry + local allowlist; unknown tools map to fixed sentinel."""
    if tool_id is None:
        return None
    cleaned = tool_id.strip()
    if not cleaned:
        return UNKNOWN_TOOL_ID
    if cleaned in known_tool_ids or cleaned in LOCAL_TRACE_TOOLS:
        return cleaned
    return UNKNOWN_TOOL_ID


def normalize_trace_error_code(code: str | None) -> str | None:
    """Map error code strictly onto the allowlisted TraceErrorCode enum (never leak arbitrary strings)."""
    if code is None:
        return None
    cleaned = code.strip().upper()
    if not cleaned:
        return None
    if cleaned in ALLOWLISTED_TRACE_ERROR_CODES:
        return cleaned
    if cleaned == "VALIDATION_FAILED":
        return "INVALID_INPUT"
    return "RUNTIME_ERROR"


def sanitize_model_name(model: str | None) -> str | None:
    if not model:
        return None
    cleaned = model.strip()
    if not cleaned or len(cleaned) > 128 or not _MODEL_NAME_RE.fullmatch(cleaned):
        return None
    return cleaned


def sanitize_prompt_hash(prompt_hash: str | None) -> str | None:
    if not prompt_hash:
        return None
    cleaned = prompt_hash.strip()
    return cleaned if _PROMPT_HASH_RE.fullmatch(cleaned) else None


def sanitize_skills_used(skills: Sequence[Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not skills:
        return out
    for item in list(skills)[:32]:
        sid = str(item.get("skill_id") or "").strip()
        ver = item.get("version")
        if not sid or len(sid) > 80 or not isinstance(ver, int) or isinstance(ver, bool) or ver < 1:
            continue
        sha_raw = item.get("content_sha256")
        sha = str(sha_raw).strip() if isinstance(sha_raw, str) and _SHA256_RE.fullmatch(sha_raw.strip()) else None
        entry: dict[str, Any] = {"skill_id": sid, "version": ver}
        if sha is not None:
            entry["content_sha256"] = sha
        out.append(entry)
    return out


def build_attempt_snapshot(
    *,
    bots: Sequence[Mapping[str, Any]],
    skipped: Sequence[Mapping[str, Any]],
    required_bot_ids: Sequence[str],
    model: str | None = None,
) -> dict[str, Any]:
    """Build strictly allowlisted per-attempt snapshot of bot versions and pinned skills."""
    bot_versions: dict[str, int] = {}
    bot_skills: dict[str, list[dict[str, Any]]] = {}
    for b in bots:
        bid = str(b.get("bot_id") or "").strip()
        bver = b.get("bot_version")
        if not bid or not isinstance(bver, int) or isinstance(bver, bool) or bver < 1:
            continue
        bot_versions[bid] = bver
        bot_skills[bid] = sanitize_skills_used(b.get("skills"))
    safe_skipped = [
        {"bot_id": str(s["bot_id"]), "reason": str(s["reason"])}
        for s in skipped
        if s.get("bot_id") and s.get("reason") in {"KILL_SWITCH", "DISABLED"}
    ]
    return {
        "bot_versions": bot_versions,
        "bot_skills": bot_skills,
        "skipped_bots": safe_skipped,
        "required_bot_ids": [str(r) for r in required_bot_ids if r],
        "model": sanitize_model_name(model),
    }


def _nonneg_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        iv = int(value)
    except (TypeError, ValueError):
        return None
    return iv if iv >= 0 else None


def _pos_int(value: Any) -> int | None:
    iv = _nonneg_int(value)
    return iv if iv is not None and iv >= 1 else None


def project_console_job_summary(
    row: Mapping[str, Any],
    *,
    iso_fn: Callable[[datetime | str | None], str | None],
) -> dict[str, Any]:
    """Strictly project only allowlisted ConsoleJobSummary fields."""
    return {
        "job_id": str(row["job_id"]),
        "trace_id": str(row.get("trace_id") or row["job_id"]),
        "task_type": str(row["task_type"]),
        "status": str(row["status"]),
        "tenant_ref": str(row["tenant_ref"]),
        "current_attempt": max(0, int(row.get("current_attempt") or 0)),
        "attempt_count": max(0, int(row.get("attempt_count") or 0)),
        "bot_ids": [str(b) for b in (row.get("bot_ids") or []) if b],
        "denied_count": max(0, int(row.get("denied_count") or 0)),
        "error_code": normalize_trace_error_code(row.get("error_code")),
        "has_missing_logs": bool(row.get("has_missing_logs")),
        "legacy_data": bool(row.get("legacy_data")),
        "created_at": iso_fn(row.get("created_at")),
        "started_at": iso_fn(row.get("started_at")),
        "completed_at": iso_fn(row.get("completed_at")),
        "duration_ms": _nonneg_int(row.get("duration_ms")),
    }


def _project_span(
    row: Mapping[str, Any],
    *,
    known_tool_ids: frozenset[str],
    iso_fn: Callable[[datetime | str | None], str | None],
) -> dict[str, Any]:
    raw_status = str(row.get("status") or "incomplete")
    status = raw_status if raw_status in ALLOWLISTED_SPAN_STATUSES else "incomplete"
    raw_kind = str(row.get("kind") or "tool")
    kind = raw_kind if raw_kind in ALLOWLISTED_SPAN_KINDS else "tool"
    raw_source = str(row.get("source") or "runtime")
    source = raw_source if raw_source in {"core", "runtime", "runtime_local"} else "runtime"
    prov = row.get("provenance")
    return {
        "span_id": str(row["span_id"]),
        "parent_span_id": str(row["parent_span_id"]) if row.get("parent_span_id") else None,
        "kind": kind,
        "name": str(row.get("name") or ""),
        "source": source,
        "bot_id": str(row["bot_id"]) if row.get("bot_id") else None,
        "bot_version": _pos_int(row.get("bot_version")),
        "tool_id": normalize_trace_tool_id(row.get("tool_id"), known_tool_ids),
        "tool_call_id": str(row["tool_call_id"]) if row.get("tool_call_id") else None,
        "correlation_id": str(row["correlation_id"]) if row.get("correlation_id") else None,
        "model": sanitize_model_name(row.get("model")),
        "prompt_hash": sanitize_prompt_hash(row.get("prompt_hash")),
        "skills_used": sanitize_skills_used(row.get("skills_used")),
        "started_at": iso_fn(row.get("started_at")),
        "ended_at": iso_fn(row.get("ended_at")),
        "duration_ms": _nonneg_int(row.get("duration_ms")),
        "status": status,
        "error_code": normalize_trace_error_code(row.get("error_code")),
        "provenance": prov if prov in {"trusted", "untrusted"} else None,
        "missing_end": bool(row.get("missing_end")),
    }


def _project_tool_call(
    row: Mapping[str, Any],
    *,
    known_tool_ids: frozenset[str],
    iso_fn: Callable[[datetime | str | None], str | None],
) -> dict[str, Any]:
    prov = row.get("provenance")
    status = "error" if row.get("status") == "error" else "ok"
    return {
        "tool_call_id": str(row["tool_call_id"]),
        "tool_id": normalize_trace_tool_id(str(row.get("tool_id") or ""), known_tool_ids) or UNKNOWN_TOOL_ID,
        "bot_id": str(row["bot_id"]),
        "bot_version": _pos_int(row.get("bot_version")),
        "provenance": prov if prov in {"trusted", "untrusted"} else "trusted",
        "status": status,
        "error_code": normalize_trace_error_code(row.get("error_code")) if status == "error" else None,
        "started_at": iso_fn(row.get("started_at")),
        "ended_at": iso_fn(row.get("ended_at")),
        "duration_ms": _nonneg_int(row.get("duration_ms")),
        "parent_span_id": str(row["parent_span_id"]) if row.get("parent_span_id") else None,
        "correlation_id": str(row["correlation_id"]) if row.get("correlation_id") else None,
        "source": "core_evidence",
    }


def _project_denied_tool_call(
    row: Mapping[str, Any],
    *,
    known_tool_ids: frozenset[str],
    iso_fn: Callable[[datetime | str | None], str | None],
) -> dict[str, Any]:
    raw_source = str(row.get("source") or "core_gateway")
    source = raw_source if raw_source in {"core_gateway", "runtime_local"} else "core_gateway"
    return {
        "event_id": str(row["event_id"]),
        "tool_id": normalize_trace_tool_id(str(row.get("tool_id") or ""), known_tool_ids) or UNKNOWN_TOOL_ID,
        "bot_id": str(row.get("bot_id") or "supervisor"),
        "bot_version": _pos_int(row.get("bot_version")),
        "source": source,
        "status": "denied",
        "error_code": normalize_trace_error_code(row.get("error_code")) or "TOOL_NOT_GRANTED",
        "at": iso_fn(row.get("at")),
        "duration_ms": _nonneg_int(row.get("duration_ms")),
        "parent_span_id": str(row["parent_span_id"]) if row.get("parent_span_id") else None,
        "correlation_id": str(row["correlation_id"]) if row.get("correlation_id") else None,
    }


def _project_bot_summary(
    row: Mapping[str, Any],
    *,
    iso_fn: Callable[[datetime | str | None], str | None],
) -> dict[str, Any]:
    raw_status = str(row.get("status") or "ok")
    status = raw_status if raw_status in ALLOWLISTED_SPAN_STATUSES else "incomplete"
    return {
        "bot_id": str(row["bot_id"]),
        "bot_version": _pos_int(row.get("bot_version")),
        "prompt_hash": sanitize_prompt_hash(row.get("prompt_hash")),
        "skills_used": sanitize_skills_used(row.get("skills_used")),
        "model": sanitize_model_name(row.get("model")),
        "status": status,
        "error_code": normalize_trace_error_code(row.get("error_code")),
        "started_at": iso_fn(row.get("started_at")),
        "ended_at": iso_fn(row.get("ended_at")),
        "duration_ms": _nonneg_int(row.get("duration_ms")),
    }


def project_console_job_trace(
    data: Mapping[str, Any],
    *,
    known_tool_ids: frozenset[str],
    iso_fn: Callable[[datetime | str | None], str | None],
) -> dict[str, Any]:
    """Strictly project ConsoleJobTrace response against the Phase 2 A2 allowlist (zero payload/PII)."""
    attempts_out: list[dict[str, Any]] = []
    for att in data.get("attempts") or []:
        raw_status = str(att.get("status") or "legacy")
        status = (
            raw_status
            if raw_status in {"running", "completed", "failed", "lease_lost", "superseded", "legacy"}
            else "legacy"
        )
        missing_reasons = [
            str(r) for r in (att.get("missing_reasons") or []) if str(r) in ALLOWLISTED_MISSING_REASONS
        ]
        skipped_bots = [
            {"bot_id": str(s["bot_id"]), "reason": str(s["reason"])}
            for s in (att.get("skipped_bots") or [])
            if s.get("bot_id") and s.get("reason") in {"KILL_SWITCH", "DISABLED"}
        ]
        attempts_out.append(
            {
                "attempt": max(1, int(att.get("attempt") or 1)),
                "worker_id": str(att["worker_id"]) if att.get("worker_id") else None,
                "status": status,
                "started_at": iso_fn(att.get("started_at")),
                "ended_at": iso_fn(att.get("ended_at")),
                "lease_expires_at": iso_fn(att.get("lease_expires_at")),
                "duration_ms": _nonneg_int(att.get("duration_ms")),
                "error_code": normalize_trace_error_code(att.get("error_code")),
                "model": sanitize_model_name(att.get("model")),
                "required_bot_ids": [str(b) for b in (att.get("required_bot_ids") or []) if b],
                "skipped_bots": skipped_bots,
                "bots": [_project_bot_summary(b, iso_fn=iso_fn) for b in (att.get("bots") or [])],
                "has_missing_logs": bool(att.get("has_missing_logs")),
                "missing_reasons": missing_reasons,
                "spans": [
                    _project_span(s, known_tool_ids=known_tool_ids, iso_fn=iso_fn)
                    for s in (att.get("spans") or [])
                ],
                "tool_calls": [
                    _project_tool_call(tc, known_tool_ids=known_tool_ids, iso_fn=iso_fn)
                    for tc in (att.get("tool_calls") or [])
                ],
                "denied_tool_calls": [
                    _project_denied_tool_call(dn, known_tool_ids=known_tool_ids, iso_fn=iso_fn)
                    for dn in (att.get("denied_tool_calls") or [])
                ],
                "timeline_total": max(0, int(att.get("timeline_total") or 0)),
                "timeline_offset": max(0, int(att.get("timeline_offset") or 0)),
                "timeline_limit": max(1, int(att.get("timeline_limit") or 100)),
                "has_more_timeline": bool(att.get("has_more_timeline")),
            }
        )

    top_spans = [
        _project_span(s, known_tool_ids=known_tool_ids, iso_fn=iso_fn)
        for s in (data.get("spans") or [])
    ]
    top_tcs = [
        _project_tool_call(tc, known_tool_ids=known_tool_ids, iso_fn=iso_fn)
        for tc in (data.get("tool_calls") or [])
    ]
    return {
        "job_id": str(data["job_id"]),
        "trace_id": str(data.get("trace_id") or data["job_id"]),
        "task_type": str(data["task_type"]),
        "status": str(data["status"]),
        "tenant_ref": str(data["tenant_ref"]),
        "current_attempt": max(0, int(data.get("current_attempt") or 0)),
        "created_at": iso_fn(data.get("created_at")),
        "started_at": iso_fn(data.get("started_at")),
        "completed_at": iso_fn(data.get("completed_at")),
        "has_missing_logs": bool(data.get("has_missing_logs")),
        "legacy_data": bool(data.get("legacy_data")),
        "spans": top_spans,
        "tool_calls": top_tcs,
        "attempts": attempts_out,
    }
