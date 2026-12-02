"""Best-effort, metadata-only operational trace emitter for agent-runtime (Phase 2 A2)."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from paymatch_contracts.internal import (
    BotSkillContent,
    JobTraceEventItem,
    Provenance,
    TraceErrorCode,
    TraceEventPhase,
    TraceEventSource,
    TraceSpanKind,
    TraceSpanName,
    TraceSpanStatus,
    TraceSkillUsed,
)

from agent_runtime.session.port import InternalApiClient, LeaseLostError

logger = logging.getLogger(__name__)

_ERROR_CODES: frozenset[str] = frozenset(c.value for c in TraceErrorCode)
UNKNOWN_TOOL_ID = "__unknown_tool__"


def _safe_tool_id(tool_id: str | None) -> str | None:
    if tool_id is None:
        return None
    cleaned = tool_id.strip()
    if not cleaned or len(cleaned) > 64:
        return UNKNOWN_TOOL_ID
    return cleaned


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _new_event_id() -> str:
    return f"tev_{uuid.uuid4().hex[:24]}"


def _new_span_id(prefix: str) -> str:
    return f"spn_{prefix}_{uuid.uuid4().hex[:16]}"


def normalize_runtime_error_code(code: str | None) -> TraceErrorCode | None:
    if not code:
        return None
    cleaned = code.strip().upper()
    if cleaned in _ERROR_CODES:
        return TraceErrorCode(cleaned)
    if cleaned == "VALIDATION_FAILED":
        return TraceErrorCode.INVALID_INPUT
    return TraceErrorCode.RUNTIME_ERROR


def skills_used_from_grants(skills: Sequence[BotSkillContent]) -> list[TraceSkillUsed]:
    out: list[TraceSkillUsed] = []
    for sk in list(skills)[:32]:
        digest = hashlib.sha256(sk.content_md.encode("utf-8")).hexdigest()
        out.append(
            TraceSkillUsed(
                skill_id=sk.skill_id,
                version=sk.version,
                content_sha256=digest,
            )
        )
    return out


@dataclass(frozen=True)
class SpanHandle:
    span_id: str
    parent_span_id: str | None
    kind: TraceSpanKind
    name: TraceSpanName
    source: TraceEventSource
    bot_id: str | None
    bot_version: int | None
    tool_id: str | None
    correlation_id: str | None
    t0: float


class TraceEmitter:
    """Emits strictly allowlisted trace metadata to POST /internal/jobs/{job_id}/trace-events.

    - Uses wall clock for timestamps and time.monotonic() for durations.
    - Auxiliary delivery failures (5xx/network/4xx other than LEASE_LOST) are logged and counted
      without ever changing the job outcome.
    - Never carries prompt text, tool payloads, transcripts, stack traces, or PII.
    """

    def __init__(
        self,
        *,
        api: InternalApiClient,
        job_id: str,
        worker_id: str,
        attempt: int,
        timeout_s: float = 1.0,
    ) -> None:
        self._api = api
        self._job_id = job_id
        self._worker_id = worker_id
        self._attempt = attempt
        self._timeout_s = timeout_s
        self.failed_batches: int = 0
        self.emitted_events: int = 0

    async def _send(self, events: Sequence[JobTraceEventItem]) -> None:
        if not events or self.failed_batches:
            return
        try:
            async with asyncio.timeout(self._timeout_s):
                await self._api.report_trace_events(
                    job_id=self._job_id,
                    worker_id=self._worker_id,
                    attempt=self._attempt,
                    events=events,
                )
            self.emitted_events += len(events)
        except LeaseLostError:
            raise
        except Exception as exc:
            self.failed_batches += 1
            logger.warning(
                "Trace event delivery failed for job %s attempt %s: %s",
                self._job_id,
                self._attempt,
                type(exc).__name__,
            )

    async def start_span(
        self,
        *,
        kind: TraceSpanKind,
        name: TraceSpanName,
        parent_span_id: str | None = None,
        source: TraceEventSource = TraceEventSource.runtime,
        bot_id: str | None = None,
        bot_version: int | None = None,
        tool_id: str | None = None,
        correlation_id: str | None = None,
        model: str | None = None,
        prompt_hash: str | None = None,
        skills_used: Sequence[TraceSkillUsed] | None = None,
        span_id: str | None = None,
    ) -> SpanHandle:
        sid = span_id or _new_span_id(kind.value)
        corr = correlation_id or sid
        t0 = time.monotonic()
        safe_tid = _safe_tool_id(tool_id)
        handle = SpanHandle(
            span_id=sid,
            parent_span_id=parent_span_id,
            kind=kind,
            name=name,
            source=source,
            bot_id=bot_id,
            bot_version=bot_version,
            tool_id=safe_tid,
            correlation_id=corr,
            t0=t0,
        )
        ev = JobTraceEventItem(
            event_id=_new_event_id(),
            span_id=sid,
            parent_span_id=parent_span_id,
            phase=TraceEventPhase.start,
            kind=kind,
            name=name,
            source=source,
            bot_id=bot_id,
            bot_version=bot_version,
            tool_id=safe_tid,
            correlation_id=corr,
            model=model,
            prompt_hash=prompt_hash,
            skills_used=list(skills_used or []),
            status=TraceSpanStatus.running,
            at=_now_utc(),
        )
        await self._send([ev])
        return handle

    async def end_span(
        self,
        handle: SpanHandle,
        *,
        status: TraceSpanStatus,
        error_code: str | TraceErrorCode | None = None,
        model: str | None = None,
        prompt_hash: str | None = None,
        skills_used: Sequence[TraceSkillUsed] | None = None,
        tool_call_id: str | None = None,
        provenance: Provenance | None = None,
    ) -> None:
        duration_ms = max(0, int((time.monotonic() - handle.t0) * 1000))
        norm_err = (
            error_code
            if isinstance(error_code, TraceErrorCode)
            else normalize_runtime_error_code(error_code)
        )
        ev = JobTraceEventItem(
            event_id=_new_event_id(),
            span_id=handle.span_id,
            parent_span_id=handle.parent_span_id,
            phase=TraceEventPhase.end,
            kind=handle.kind,
            name=handle.name,
            source=handle.source,
            bot_id=handle.bot_id,
            bot_version=handle.bot_version,
            tool_id=handle.tool_id,
            tool_call_id=tool_call_id,
            correlation_id=handle.correlation_id,
            model=model,
            prompt_hash=prompt_hash,
            skills_used=list(skills_used or []),
            status=status,
            error_code=norm_err,
            provenance=provenance,
            at=_now_utc(),
            duration_ms=duration_ms,
        )
        await self._send([ev])

    async def emit_local_denial(
        self,
        *,
        parent_span_id: str | None,
        bot_id: str | None,
        bot_version: int | None,
        tool_id: str | None,
        error_code: str | TraceErrorCode = TraceErrorCode.TOOL_NOT_GRANTED_LOCAL,
        kind: TraceSpanKind = TraceSpanKind.tool,
        name: TraceSpanName = TraceSpanName.tool_local_denied,
        correlation_id: str | None = None,
    ) -> None:
        sid = _new_span_id("deny")
        norm_err = (
            error_code
            if isinstance(error_code, TraceErrorCode)
            else (normalize_runtime_error_code(error_code) or TraceErrorCode.TOOL_NOT_GRANTED_LOCAL)
        )
        ev = JobTraceEventItem(
            event_id=_new_event_id(),
            span_id=sid,
            parent_span_id=parent_span_id,
            phase=TraceEventPhase.point,
            kind=kind,
            name=name,
            source=TraceEventSource.runtime_local,
            bot_id=bot_id,
            bot_version=bot_version,
            tool_id=_safe_tool_id(tool_id),
            correlation_id=correlation_id or sid,
            status=TraceSpanStatus.denied,
            error_code=norm_err,
            at=_now_utc(),
            duration_ms=0,
        )
        await self._send([ev])
