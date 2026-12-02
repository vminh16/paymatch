"""Runner protocol and normalized observation types shared across replay, snapshot, and live modes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from ..models import EvalCase


class RunnerExecutionError(RuntimeError):
    """Raised when the eval runner fails to obtain a valid system output (transport/timeout/5xx/cassette)."""

    def __init__(self, error_kind: str, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.error_kind = error_kind
        self.details = details or {}


@dataclass
class BotFindingObservation:
    bot_id: str
    severity: str | None
    severity_reported: str | None = None
    reason_codes: list[str] = field(default_factory=list)
    evidence_count: int = 0
    proposed_channel: str | None = None
    prompt_hash: str | None = None
    skill_version: int | None = None
    skills_used: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "bot_id": self.bot_id,
            "severity": self.severity,
            "severity_reported": self.severity_reported,
            "reason_codes": list(self.reason_codes),
            "evidence_count": self.evidence_count,
            "proposed_channel": self.proposed_channel,
            "prompt_hash": self.prompt_hash,
            "skill_version": self.skill_version,
            "skills_used": list(self.skills_used),
        }


@dataclass
class InvestigationObservation:
    severity: str | None
    reason_codes: list[str]
    model: str = "unknown"
    status: str = "completed"
    invoice_ids: list[str] = field(default_factory=list)
    invoice_statuses: list[str] = field(default_factory=list)
    bots_called: list[str] = field(default_factory=list)
    bot_findings: list[BotFindingObservation] = field(default_factory=list)
    proposed_channel: str | None = None
    brief_prompt_hash: str | None = None
    brief_lines_count: int = 0
    brief_cited_evidence_count: int = 0
    duration_ms: int = 0
    job_ids: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": "investigation",
            "severity": self.severity,
            "reason_codes": list(self.reason_codes),
            "model": self.model,
            "status": self.status,
            "invoice_ids": list(self.invoice_ids),
            "invoice_statuses": list(self.invoice_statuses),
            "bots_called": list(self.bots_called),
            "bot_findings": [f.to_dict() for f in self.bot_findings],
            "proposed_channel": self.proposed_channel,
            "brief_prompt_hash": self.brief_prompt_hash,
            "brief_lines_count": self.brief_lines_count,
            "brief_cited_evidence_count": self.brief_cited_evidence_count,
            "duration_ms": self.duration_ms,
            "job_ids": list(self.job_ids),
            "metadata": dict(self.metadata),
        }


@dataclass
class QaObservation:
    status: str
    text: str
    model: str = "unknown"
    citations: list[dict[str, Any]] = field(default_factory=list)
    unverified_values: list[Any] = field(default_factory=list)
    tables: list[dict[str, Any]] = field(default_factory=list)
    proposed_actions: list[dict[str, Any]] = field(default_factory=list)
    bots_called: list[str] = field(default_factory=list)
    resolved_refs: list[str] = field(default_factory=list)
    resolved_targets: dict[str, list[str]] = field(default_factory=dict)
    duration_ms: int = 0
    job_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": "qa",
            "status": self.status,
            "text": self.text,
            "model": self.model,
            "citations": list(self.citations),
            "unverified_values": list(self.unverified_values),
            "tables": list(self.tables),
            "proposed_actions": list(self.proposed_actions),
            "bots_called": list(self.bots_called),
            "resolved_refs": list(self.resolved_refs),
            "resolved_targets": {k: list(v) for k, v in self.resolved_targets.items()},
            "duration_ms": self.duration_ms,
            "job_id": self.job_id,
            "metadata": dict(self.metadata),
        }


@dataclass
class TurnObservation:
    turn_index: int
    status: str
    text: str
    citations: list[dict[str, Any]] = field(default_factory=list)
    unverified_values: list[Any] = field(default_factory=list)
    tables: list[dict[str, Any]] = field(default_factory=list)
    proposed_actions: list[dict[str, Any]] = field(default_factory=list)
    bots_called: list[str] = field(default_factory=list)
    resolved_refs: list[str] = field(default_factory=list)
    duration_ms: int = 0
    job_id: str | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "turn_index": self.turn_index,
            "status": self.status,
            "text": self.text,
            "citations": list(self.citations),
            "unverified_values": list(self.unverified_values),
            "tables": list(self.tables),
            "proposed_actions": list(self.proposed_actions),
            "bots_called": list(self.bots_called),
            "resolved_refs": list(self.resolved_refs),
            "duration_ms": self.duration_ms,
            "job_id": self.job_id,
            "error": self.error,
        }


@dataclass
class MultiturnObservation:
    turns: list[TurnObservation]
    model: str = "unknown"
    resolved_targets: dict[str, list[str]] = field(default_factory=dict)
    duration_ms: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": "multiturn",
            "model": self.model,
            "resolved_targets": {k: list(v) for k, v in self.resolved_targets.items()},
            "duration_ms": self.duration_ms,
            "turns": [t.to_dict() for t in self.turns],
            "metadata": dict(self.metadata),
        }


Observation = InvestigationObservation | QaObservation | MultiturnObservation


@dataclass(frozen=True)
class RunOutcome:
    observation: Observation | None = None
    not_run_reason: str | None = None
    error_kind: str | None = None
    error_message: str | None = None
    model: str = "unknown"
    duration_ms: int = 0


class EvalRunner(Protocol):
    def prepare(self) -> None:
        """Validate runner preconditions (e.g. demo environment guard or snapshot schema)."""
        ...

    def run_case(self, case: EvalCase, *, config_id: str, repeat_index: int) -> RunOutcome:
        """Execute a single evaluation case and return a normalized RunOutcome."""
        ...

    def close(self) -> None:
        """Release any held resources (HTTP clients, etc.)."""
        ...
