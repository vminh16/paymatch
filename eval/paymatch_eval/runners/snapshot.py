"""Offline snapshot runner for deterministic scoring of recorded or synthetic test outputs."""

from __future__ import annotations

import json
import pathlib
from typing import Any

from ..models import CaseType, EvalCase
from ..redaction import redact_data, redact_text
from .base import (
    BotFindingObservation,
    InvestigationObservation,
    MultiturnObservation,
    QaObservation,
    RunOutcome,
    TurnObservation,
)

SNAPSHOT_SCHEMA_VERSION = "paymatch.eval.snapshot.v1"


def _parse_investigation(raw: dict[str, Any]) -> InvestigationObservation:
    bot_findings = [
        BotFindingObservation(
            bot_id=str(bf["bot_id"]),
            severity=bf.get("severity"),
            severity_reported=bf.get("severity_reported"),
            reason_codes=[str(c) for c in (bf.get("reason_codes") or [])],
            evidence_count=int(bf.get("evidence_count", 0)),
            proposed_channel=bf.get("proposed_channel"),
            prompt_hash=bf.get("prompt_hash"),
            skill_version=bf.get("skill_version"),
            skills_used=list(bf.get("skills_used") or []),
        )
        for bf in (raw.get("bot_findings") or [])
    ]
    return InvestigationObservation(
        severity=raw.get("severity"),
        reason_codes=[str(c) for c in (raw.get("reason_codes") or [])],
        model=str(raw.get("model") or "unknown"),
        status=str(raw.get("status") or "completed"),
        invoice_ids=[str(x) for x in (raw.get("invoice_ids") or [])],
        invoice_statuses=[str(x) for x in (raw.get("invoice_statuses") or [])],
        bots_called=[str(x) for x in (raw.get("bots_called") or [])],
        bot_findings=bot_findings,
        proposed_channel=raw.get("proposed_channel"),
        brief_prompt_hash=raw.get("brief_prompt_hash"),
        brief_lines_count=int(raw.get("brief_lines_count", 0)),
        brief_cited_evidence_count=int(raw.get("brief_cited_evidence_count", 0)),
        duration_ms=int(raw.get("duration_ms", 0)),
        job_ids=[str(x) for x in (raw.get("job_ids") or [])],
        metadata=dict(raw.get("metadata") or {}),
    )


def _parse_resolved_targets(raw: Any) -> dict[str, list[str]]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, list[str]] = {}
    for k, v in raw.items():
        if isinstance(v, list):
            ids = [str(x) for x in v if x]
            if ids:
                out[str(k)] = ids
        elif isinstance(v, str) and v.strip():
            out[str(k)] = [v.strip()]
    return out


def _parse_qa(raw: dict[str, Any]) -> QaObservation:
    return QaObservation(
        status=str(raw.get("status") or "completed"),
        text=str(raw.get("text") or ""),
        model=str(raw.get("model") or "unknown"),
        citations=list(raw.get("citations") or []),
        unverified_values=list(raw.get("unverified_values") or []),
        tables=list(raw.get("tables") or []),
        proposed_actions=list(raw.get("proposed_actions") or []),
        bots_called=[str(x) for x in (raw.get("bots_called") or [])],
        resolved_refs=[str(x) for x in (raw.get("resolved_refs") or [])],
        resolved_targets=_parse_resolved_targets(raw.get("resolved_targets")),
        duration_ms=int(raw.get("duration_ms", 0)),
        job_id=raw.get("job_id"),
        metadata=dict(raw.get("metadata") or {}),
    )


def _parse_multiturn(raw: dict[str, Any]) -> MultiturnObservation:
    turns = [
        TurnObservation(
            turn_index=int(t["turn_index"]),
            status=str(t.get("status") or "completed"),
            text=str(t.get("text") or ""),
            citations=list(t.get("citations") or []),
            unverified_values=list(t.get("unverified_values") or []),
            tables=list(t.get("tables") or []),
            proposed_actions=list(t.get("proposed_actions") or []),
            bots_called=[str(x) for x in (t.get("bots_called") or [])],
            resolved_refs=[str(x) for x in (t.get("resolved_refs") or [])],
            duration_ms=int(t.get("duration_ms", 0)),
            job_id=t.get("job_id"),
            error=t.get("error"),
        )
        for t in (raw.get("turns") or [])
    ]
    return MultiturnObservation(
        turns=turns,
        model=str(raw.get("model") or "unknown"),
        resolved_targets=_parse_resolved_targets(raw.get("resolved_targets")),
        duration_ms=int(raw.get("duration_ms", 0)),
        metadata=dict(raw.get("metadata") or {}),
    )


class SnapshotEvalRunner:
    """Evaluates pre-recorded or synthetic fixture observations without network or live LLM."""

    def __init__(self, snapshot_path: pathlib.Path) -> None:
        self._snapshot_path = snapshot_path
        self._by_exact: dict[tuple[str, str, int], dict[str, Any]] = {}
        self._by_case_cfg: dict[tuple[str, str], dict[str, Any]] = {}
        self._by_case: dict[str, dict[str, Any]] = {}

    def prepare(self) -> None:
        if not self._snapshot_path.is_file():
            raise ValueError(f"Snapshot file not found: {self._snapshot_path}")
        try:
            raw = json.loads(self._snapshot_path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ValueError(f"Invalid JSON in snapshot file {self._snapshot_path}: {exc}") from exc

        if not isinstance(raw, dict) or not isinstance(raw.get("observations"), list):
            msg = f"Snapshot file {self._snapshot_path} must be a JSON object with an 'observations' list"
            raise ValueError(msg)  # noqa: TRY004 - CLI treats invalid snapshot schema uniformly as ValueError -> INVALID_CONFIG

        for idx, entry in enumerate(raw["observations"]):
            if not isinstance(entry, dict) or not entry.get("case_id"):
                raise ValueError(f"Snapshot entry #{idx} missing required 'case_id'")
            cid = str(entry["case_id"])
            cfg = str(entry.get("config") or "full_system")
            rep = int(entry.get("repeat_index", 1))
            self._by_exact[(cid, cfg, rep)] = entry
            self._by_case_cfg.setdefault((cid, cfg), entry)
            self._by_case.setdefault(cid, entry)

    def _lookup(self, case_id: str, config_id: str, repeat_index: int) -> dict[str, Any] | None:
        if (case_id, config_id, repeat_index) in self._by_exact:
            return self._by_exact[(case_id, config_id, repeat_index)]
        if (case_id, config_id) in self._by_case_cfg:
            return self._by_case_cfg[(case_id, config_id)]
        # Only fall back to bare case_id when config is full_system so missing ablation configs stay not_run
        if config_id == "full_system":
            return self._by_case.get(case_id)
        return None

    def run_case(self, case: EvalCase, *, config_id: str, repeat_index: int) -> RunOutcome:
        entry = self._lookup(case.case_id, config_id, repeat_index)
        if entry is None:
            return RunOutcome(not_run_reason="MISSING_IN_SNAPSHOT", model="none")

        if entry.get("not_run_reason"):
            return RunOutcome(
                not_run_reason=str(entry["not_run_reason"]),
                model=str(entry.get("model") or "none"),
            )

        if entry.get("error"):
            err = entry["error"]
            return RunOutcome(
                error_kind=str(err.get("error_kind") or "SNAPSHOT_RECORDED_ERROR"),
                error_message=redact_text(str(err.get("message") or "recorded error")),
                model=str(entry.get("model") or "unknown"),
                duration_ms=int(entry.get("duration_ms", 0)),
            )

        obs_raw = entry.get("observation")
        if not isinstance(obs_raw, dict):
            return RunOutcome(
                error_kind="INVALID_SNAPSHOT_ENTRY",
                error_message=f"Snapshot entry for {case.case_id} missing 'observation' object",
                model=str(entry.get("model") or "unknown"),
            )

        try:
            if case.case_type == CaseType.investigation:
                obs = _parse_investigation(obs_raw)
            elif case.case_type == CaseType.qa:
                obs = _parse_qa(obs_raw)
            else:
                obs = _parse_multiturn(obs_raw)
        except (KeyError, TypeError, ValueError) as exc:
            return RunOutcome(
                error_kind="INVALID_SNAPSHOT_ENTRY",
                error_message=redact_text(f"Failed parsing snapshot entry for {case.case_id}: {exc}"),
                model=str(entry.get("model") or "unknown"),
            )

        return RunOutcome(observation=obs, model=obs.model, duration_ms=obs.duration_ms)

    def close(self) -> None:
        return None


def write_snapshot(
    observations: list[dict[str, Any]],
    output_path: pathlib.Path,
    *,
    source_mode: str,
    suite: str,
    extra_secrets: tuple[str, ...] = (),
) -> pathlib.Path:
    """Save redacted raw observations so a live run can be archived and re-scored offline."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = redact_data(
        {
            "schema_version": SNAPSHOT_SCHEMA_VERSION,
            "source_mode": source_mode,
            "suite": suite,
            "observations": observations,
        },
        extra_secrets=extra_secrets,
    )
    tmp = output_path.with_suffix(output_path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(output_path)
    return output_path
