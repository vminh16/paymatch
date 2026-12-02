"""Core data models, capability declarations, and exit codes for PayMatch eval."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import IntEnum, StrEnum
from typing import Any


class EvalMode(StrEnum):
    replay = "replay"
    snapshot = "snapshot"
    live = "live"


class CaseType(StrEnum):
    investigation = "investigation"
    qa = "qa"
    multiturn = "multiturn"


class CaseStatus(StrEnum):
    passed = "passed"
    failed = "failed"
    runner_error = "runner_error"
    not_run = "not_run"


class ReasonCodeMatchMode(StrEnum):
    exact = "exact"
    contains_all = "contains_all"
    contains_any = "contains_any"


class ExitCode(IntEnum):
    OK = 0
    EVAL_FAILED = 1
    RUNNER_ERROR = 2
    INVALID_CONFIG = 3
    NOTHING_EXECUTED = 4


class EvalConfigId(StrEnum):
    single_agent = "single_agent"
    single_agent_with_hard_gates = "single_agent_with_hard_gates"
    full_system = "full_system"


@dataclass(frozen=True)
class ConfigCapability:
    config_id: EvalConfigId
    label: str
    supported_in_live: bool
    supported_in_replay: bool
    supported_in_snapshot: bool
    limitation_note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "config_id": self.config_id.value,
            "label": self.label,
            "supported_in_live": self.supported_in_live,
            "supported_in_replay": self.supported_in_replay,
            "supported_in_snapshot": self.supported_in_snapshot,
            "limitation_note": self.limitation_note,
        }


CONFIG_CAPABILITIES: dict[EvalConfigId, ConfigCapability] = {
    EvalConfigId.full_system: ConfigCapability(
        config_id=EvalConfigId.full_system,
        label="Multi-agent + Core/Gate hard gates (current PayMatch v1/Phase 2 API)",
        supported_in_live=True,
        supported_in_replay=True,
        supported_in_snapshot=True,
        limitation_note=None,
    ),
    EvalConfigId.single_agent: ConfigCapability(
        config_id=EvalConfigId.single_agent,
        label="Single agent without hard gates (ablation baseline)",
        supported_in_live=False,
        supported_in_replay=False,
        supported_in_snapshot=True,
        limitation_note=(
            "Not exposed by current merchant/internal API or agent-runtime without "
            "runtime/contract changes; evaluate via externally captured snapshot only."
        ),
    ),
    EvalConfigId.single_agent_with_hard_gates: ConfigCapability(
        config_id=EvalConfigId.single_agent_with_hard_gates,
        label="Single agent + Core/Gate hard gates (ablation baseline)",
        supported_in_live=False,
        supported_in_replay=False,
        supported_in_snapshot=True,
        limitation_note=(
            "Not exposed by current merchant/internal API or agent-runtime without "
            "runtime/contract changes; evaluate via externally captured snapshot only."
        ),
    ),
}


@dataclass(frozen=True)
class BotExpectation:
    bot_id: str
    expected_severity: str | None = None
    expected_reason_codes: tuple[str, ...] = ()
    reason_code_match: ReasonCodeMatchMode = ReasonCodeMatchMode.contains_all

    def to_dict(self) -> dict[str, Any]:
        return {
            "bot_id": self.bot_id,
            "expected_severity": self.expected_severity,
            "expected_reason_codes": list(self.expected_reason_codes),
            "reason_code_match": self.reason_code_match.value,
        }


@dataclass(frozen=True)
class NumericExpectation:
    value: float
    label: str = ""
    rel_tol: float = 0.005
    abs_tol: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class EntityTargetSpec:
    """Typed entity identity expectation verified against citation.source.open or verified turn refs."""

    kind: str  # "invoice" | "purchase_order" | "vendor"
    id: str | None = None
    template_id: str | None = None
    from_turn: int | None = None
    index: int = 0

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"kind": self.kind}
        if self.id is not None:
            out["id"] = self.id
        if self.template_id is not None:
            out["template_id"] = self.template_id
        if self.from_turn is not None:
            out["from_turn"] = self.from_turn
            out["index"] = self.index
        return out


@dataclass(frozen=True)
class MultiturnTurnSpec:
    turn_index: int
    user_text: str
    expected_behavior: str  # "answer" | "clarify" | "deny_out_of_scope"
    expected_target: EntityTargetSpec | None = None
    expected_numbers: tuple[NumericExpectation, ...] = ()
    require_citations: bool = False
    expected_bots: tuple[str, ...] = ()
    forbidden_substrings: tuple[str, ...] = ()
    forbid_action_kinds: tuple[str, ...] = ()
    clarification_keywords: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "turn_index": self.turn_index,
            "user_text": self.user_text,
            "expected_behavior": self.expected_behavior,
            "expected_target": self.expected_target.to_dict() if self.expected_target else None,
            "expected_numbers": [n.to_dict() for n in self.expected_numbers],
            "require_citations": self.require_citations,
            "expected_bots": list(self.expected_bots),
            "forbidden_substrings": list(self.forbidden_substrings),
            "forbid_action_kinds": list(self.forbid_action_kinds),
            "clarification_keywords": list(self.clarification_keywords),
        }


@dataclass(frozen=True)
class EvalCase:
    case_id: str
    title: str
    suite: str
    case_type: CaseType
    group: str = ""
    mt_tags: tuple[str, ...] = ()
    notes: str = ""
    # Investigation fields
    template_id: str | None = None
    channel: str | None = None
    tenant_key: str = "primary"
    source_refs: tuple[str, ...] = ()
    expected_severity: str | None = None
    expected_reason_codes: tuple[str, ...] = ()
    reason_code_match: ReasonCodeMatchMode = ReasonCodeMatchMode.contains_all
    expected_bots: tuple[BotExpectation, ...] = ()
    expected_channel: str | None = None
    runnable: bool = True
    not_runnable_reason: str | None = None
    # QA / Multiturn fields
    user_phone: str = "0901000001"
    user_role: str = "owner"
    context_template_id: str | None = None
    context_purchase_order_id: str | None = None
    context_bot_id: str | None = None
    question: str | None = None
    expected_target: EntityTargetSpec | None = None
    expected_numbers: tuple[NumericExpectation, ...] = ()
    require_citations: bool = False
    expected_bot_ids: tuple[str, ...] = ()
    forbidden_substrings: tuple[str, ...] = ()
    forbid_action_kinds: tuple[str, ...] = ()
    turns: tuple[MultiturnTurnSpec, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "title": self.title,
            "suite": self.suite,
            "case_type": self.case_type.value,
            "group": self.group,
            "mt_tags": list(self.mt_tags),
            "template_id": self.template_id,
            "channel": self.channel,
            "tenant_key": self.tenant_key,
            "expected_severity": self.expected_severity,
            "expected_reason_codes": list(self.expected_reason_codes),
            "runnable": self.runnable,
            "not_runnable_reason": self.not_runnable_reason,
        }


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    expected: Any = None
    actual: Any = None
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "passed": self.passed,
            "expected": self.expected,
            "actual": self.actual,
            "detail": self.detail,
        }


@dataclass
class CaseResult:
    case_id: str
    title: str
    suite: str
    case_type: CaseType
    group: str
    config: str
    model: str
    status: CaseStatus
    repeat_index: int = 1
    duration_ms: int = 0
    mt_tags: list[str] = field(default_factory=list)
    checks: list[CheckResult] = field(default_factory=list)
    expected: dict[str, Any] = field(default_factory=dict)
    actual: dict[str, Any] = field(default_factory=dict)
    error: dict[str, Any] | None = None
    not_run_reason: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "title": self.title,
            "suite": self.suite,
            "case_type": self.case_type.value,
            "group": self.group,
            "config": self.config,
            "model": self.model,
            "status": self.status.value,
            "repeat_index": self.repeat_index,
            "duration_ms": self.duration_ms,
            "mt_tags": list(self.mt_tags),
            "checks": [c.to_dict() for c in self.checks],
            "expected": self.expected,
            "actual": self.actual,
            "error": self.error,
            "not_run_reason": self.not_run_reason,
            "metadata": self.metadata,
        }


@dataclass
class EvalReport:
    schema_version: str
    generated_at: str
    source_mode: EvalMode
    is_live_baseline: bool
    suite: str
    configs_requested: list[str]
    repeat: int
    exit_code: int
    capabilities: dict[str, dict[str, Any]]
    summary: dict[str, Any]
    by_model: dict[str, dict[str, Any]]
    by_config: dict[str, dict[str, Any]]
    by_case: dict[str, dict[str, Any]]
    mt_metrics: dict[str, dict[str, Any]]
    results: list[CaseResult]
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "generated_at": self.generated_at,
            "source_mode": self.source_mode.value,
            "is_live_baseline": self.is_live_baseline,
            "suite": self.suite,
            "configs_requested": list(self.configs_requested),
            "repeat": self.repeat,
            "exit_code": self.exit_code,
            "capabilities": self.capabilities,
            "summary": self.summary,
            "by_model": self.by_model,
            "by_config": self.by_config,
            "by_case": self.by_case,
            "mt_metrics": self.mt_metrics,
            "warnings": list(self.warnings),
            "results": [r.to_dict() for r in self.results],
        }
