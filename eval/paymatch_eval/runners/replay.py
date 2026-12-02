"""Offline deterministic ReplayLLM runner executing the real agent-runtime graph."""

from __future__ import annotations

import asyncio
import importlib.util
import pathlib
import sys
import time
from typing import Any

from agent_runtime.adapters.internal_api_http import HttpInternalApiClient
from agent_runtime.domain.budgets import RuntimeConfig
from agent_runtime.llm import CassetteMissError, ReplayLLM
from agent_runtime.session.worker import AgentWorker

from ..catalog import BRD_14_TEMPLATE_IDS, REPO_ROOT
from ..models import CaseType, EvalCase, EvalConfigId
from ..redaction import redact_text
from .base import BotFindingObservation, InvestigationObservation, RunOutcome

DEFAULT_RUNTIME_CASSETTES_DIR = (
    REPO_ROOT / "services" / "agent-runtime" / "tests" / "cassettes" / "brd14"
)
EVAL_CASSETTES_DIR = REPO_ROOT / "eval" / "cassettes"
_AGENT_TESTS_DIR = REPO_ROOT / "services" / "agent-runtime" / "tests"


class _TrackingReplayLLM(ReplayLLM):
    """Records CassetteMissError even if AgentWorker catches it internally during graph execution."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.last_miss: CassetteMissError | None = None

    async def complete(self, messages: Any, tools: Any = None, schema: Any = None) -> Any:
        try:
            return await super().complete(messages, tools=tools, schema=schema)
        except CassetteMissError as exc:
            self.last_miss = exc
            raise


def _load_brd14_test_helpers() -> tuple[Any, Any]:
    """Load FakeInternalApiServer and build_brd14_fixture from agent-runtime tests without mutating runtime."""
    tests_dir_str = str(_AGENT_TESTS_DIR)
    if tests_dir_str not in sys.path:
        sys.path.insert(0, tests_dir_str)

    def _import_from(module_name: str, file_path: pathlib.Path) -> Any:
        if module_name in sys.modules:
            return sys.modules[module_name]
        spec = importlib.util.spec_from_file_location(module_name, file_path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Cannot load helper module {module_name} from {file_path}")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = mod
        spec.loader.exec_module(mod)
        return mod

    fake_api_mod = _import_from("fake_internal_api", _AGENT_TESTS_DIR / "fake_internal_api.py")
    brd_mod = _import_from("brd14_scenarios", _AGENT_TESTS_DIR / "brd14_scenarios.py")
    return fake_api_mod.FakeInternalApiServer, brd_mod.build_brd14_fixture


class ReplayEvalRunner:
    """Runs real AgentWorker + LangGraph against deterministic ReplayLLM cassettes (zero network/LLM)."""

    def __init__(self, *, cassettes_dir: pathlib.Path | None = None) -> None:
        self._cassettes_dir = cassettes_dir
        self._fake_api_cls: Any = None
        self._build_fixture: Any = None

    def prepare(self) -> None:
        self._fake_api_cls, self._build_fixture = _load_brd14_test_helpers()

    def _resolve_cassette(self, template_id: str) -> pathlib.Path | None:
        candidates: list[pathlib.Path] = []
        if self._cassettes_dir is not None:
            candidates.append(self._cassettes_dir / f"{template_id}.json")
            candidates.append(self._cassettes_dir / "brd14" / f"{template_id}.json")
        else:
            candidates.append(EVAL_CASSETTES_DIR / f"{template_id}.json")
            candidates.append(EVAL_CASSETTES_DIR / "brd14" / f"{template_id}.json")
            candidates.append(DEFAULT_RUNTIME_CASSETTES_DIR / f"{template_id}.json")
        for path in candidates:
            if path.is_file():
                return path
        return None

    def run_case(self, case: EvalCase, *, config_id: str, repeat_index: int) -> RunOutcome:
        if config_id != EvalConfigId.full_system.value:
            return RunOutcome(
                not_run_reason="CONFIG_UNAVAILABLE_IN_API",
                model="none",
            )
        if not case.runnable:
            return RunOutcome(
                not_run_reason=case.not_runnable_reason or "NON_RUNNABLE_CASE",
                model="none",
            )
        if case.case_type != CaseType.investigation or case.template_id not in BRD_14_TEMPLATE_IDS:
            return RunOutcome(
                not_run_reason="NO_REPLAY_CASSETTE",
                model="none",
            )

        cassette_path = self._resolve_cassette(case.template_id)
        if cassette_path is None:
            return RunOutcome(
                not_run_reason="NO_REPLAY_CASSETTE",
                model="none",
            )

        started = time.monotonic()
        try:
            obs = asyncio.run(self._run_brd14_case(case.template_id, cassette_path, repeat_index))
        except CassetteMissError as exc:
            elapsed = int((time.monotonic() - started) * 1000)
            return RunOutcome(
                error_kind="CASSETTE_MISS",
                error_message=redact_text(str(exc)),
                model="replay-error",
                duration_ms=elapsed,
            )
        except Exception as exc:  # noqa: BLE001 - top-level runner boundary classifies runtime failures as runner_error
            elapsed = int((time.monotonic() - started) * 1000)
            return RunOutcome(
                error_kind="REPLAY_RUNNER_ERROR",
                error_message=redact_text(f"{type(exc).__name__}: {exc}"),
                model="replay-error",
                duration_ms=elapsed,
            )

        return RunOutcome(
            observation=obs,
            model=obs.model,
            duration_ms=obs.duration_ms,
        )

    async def _run_brd14_case(
        self,
        template_id: str,
        cassette_path: pathlib.Path,
        repeat_index: int,
    ) -> InvestigationObservation:
        started = time.monotonic()
        server = self._fake_api_cls()
        fix, _ = self._build_fixture(template_id)
        server.enqueue_job(fix)

        replay_llm = _TrackingReplayLLM.from_file(cassette_path)
        service_key = getattr(server, "service_key", "test-service-key")
        async with server.make_httpx_client() as client:
            api = HttpInternalApiClient(
                "http://internal-api.test",
                service_key,
                client=client,
            )
            worker = AgentWorker(
                api=api,
                llm=replay_llm,
                config=RuntimeConfig(worker_id="w-replay"),
            )
            outcome = await worker.run_once()

        elapsed_ms = int((time.monotonic() - started) * 1000)
        if replay_llm.last_miss is not None:
            raise replay_llm.last_miss
        if outcome is None or outcome.status != "completed":
            detail = f"Replay worker did not complete job for {template_id}: outcome={outcome}"
            raise RuntimeError(detail)

        comp = server.completed_jobs[fix.job_id]
        raw_brief = comp["raw_body"]["result"]["brief"]
        submissions = server.submitted_findings.get(fix.job_id, [])

        bot_findings: list[BotFindingObservation] = []
        proposed_channel: str | None = None
        for sub in submissions:
            ch = sub.proposed_channel.value if sub.proposed_channel is not None else None
            if sub.bot_id == "treasury" and ch is not None:
                proposed_channel = ch
            bot_findings.append(
                BotFindingObservation(
                    bot_id=sub.bot_id,
                    severity=sub.severity_reported.value,
                    severity_reported=sub.severity_reported.value,
                    reason_codes=[c.value for c in sub.reason_codes],
                    evidence_count=len(sub.evidence),
                    proposed_channel=ch,
                    prompt_hash=sub.prompt_hash,
                    skill_version=getattr(sub, "skill_version", None),
                )
            )

        return InvestigationObservation(
            severity=outcome.final_severity.value if outcome.final_severity else None,
            reason_codes=list(comp["reason_codes"]),
            model=str(raw_brief.get("model") or "demo-replay-v1"),
            status=outcome.status,
            invoice_ids=[fix.invoice_id],
            invoice_statuses=[outcome.status],
            bots_called=[s.bot_id for s in submissions],
            bot_findings=bot_findings,
            proposed_channel=proposed_channel,
            brief_prompt_hash=raw_brief.get("prompt_hash"),
            brief_lines_count=len(raw_brief.get("lines") or []),
            brief_cited_evidence_count=len(raw_brief.get("cited_evidence") or []),
            duration_ms=elapsed_ms,
            job_ids=[fix.job_id],
            metadata={
                "cassette_file": cassette_path.name,
                "played_keys_count": len(replay_llm.played_keys),
            },
        )

    def close(self) -> None:
        return None
