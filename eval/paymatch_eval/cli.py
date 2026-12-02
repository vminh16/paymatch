"""CLI orchestration for PayMatch baseline evaluation harness."""

from __future__ import annotations

import argparse
import os
import pathlib
import sys
from collections.abc import Sequence
from typing import Any

from .catalog import SUPPORTED_SUITES, load_suite
from .models import (
    CONFIG_CAPABILITIES,
    CaseResult,
    CaseStatus,
    CaseType,
    EvalCase,
    EvalConfigId,
    EvalMode,
    EvalReport,
    ExitCode,
)
from .redaction import redact_text
from .reporter import (
    build_report,
    format_text_summary,
    report_to_json,
    write_json_report,
)
from .runners.base import (
    EvalRunner,
    InvestigationObservation,
    MultiturnObservation,
    QaObservation,
    RunnerExecutionError,
)
from .runners.live import LiveHttpEvalRunner
from .runners.replay import ReplayEvalRunner
from .runners.snapshot import SnapshotEvalRunner, write_snapshot
from .scoring import score_investigation, score_multiturn, score_qa


def _parse_configs(raw: str) -> list[str]:
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if not parts:
        raise ValueError("At least one config must be specified.")
    valid = {c.value for c in EvalConfigId}
    unknown = [p for p in parts if p not in valid]
    if unknown:
        raise ValueError(
            f"Unknown config(s): {', '.join(unknown)}. Valid configs: {', '.join(sorted(valid))}"
        )
    return list(dict.fromkeys(parts))


def _parse_bool_env(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes"}


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="paymatch-eval",
        description=(
            "PayMatch Phase 2 baseline evaluation harness "
            "(supports offline replay, offline snapshot, and guarded live runs)."
        ),
    )
    parser.add_argument(
        "--mode",
        choices=[m.value for m in EvalMode],
        default=os.environ.get("EVAL_MODE", EvalMode.replay.value),
        help="Execution mode: replay (default, offline ReplayLLM), snapshot (offline JSON), or live (dedicated demo stack).",
    )
    parser.add_argument(
        "--suite",
        choices=list(SUPPORTED_SUITES),
        default=os.environ.get("EVAL_SUITE", "brd6"),
        help="Case suite to evaluate (default: brd6).",
    )
    parser.add_argument(
        "--case",
        action="append",
        dest="cases",
        default=None,
        help="Filter to one or more specific case_id / template_id values (repeatable).",
    )
    parser.add_argument(
        "--config",
        default=os.environ.get("EVAL_CONFIG", EvalConfigId.full_system.value),
        help=(
            "Comma-separated configuration(s): full_system, single_agent, "
            "single_agent_with_hard_gates (default: full_system)."
        ),
    )
    parser.add_argument(
        "--repeat",
        type=int,
        default=int(os.environ.get("EVAL_REPEAT", "1")),
        help="Number of times to run each case (e.g. --repeat 5 for BRD_05 variance).",
    )
    parser.add_argument(
        "--cassettes-dir",
        type=pathlib.Path,
        default=None,
        help="Optional directory overriding ReplayLLM cassette lookup.",
    )
    parser.add_argument(
        "--snapshot-file",
        type=pathlib.Path,
        default=(
            pathlib.Path(os.environ["EVAL_SNAPSHOT_FILE"])
            if os.environ.get("EVAL_SNAPSHOT_FILE")
            else None
        ),
        help="Path to recorded/fixture snapshot JSON (required for --mode snapshot).",
    )
    parser.add_argument(
        "--save-snapshot",
        type=pathlib.Path,
        default=None,
        help="Optional path to save redacted raw observations as a reusable snapshot JSON.",
    )
    parser.add_argument(
        "--output",
        type=pathlib.Path,
        default=(
            pathlib.Path(os.environ["EVAL_OUTPUT"])
            if os.environ.get("EVAL_OUTPUT")
            else None
        ),
        help="Optional path to write the full redacted JSON report.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="emit_json",
        help="Print the JSON report to stdout instead of the text summary.",
    )
    # Live mode flags
    parser.add_argument(
        "--allow-live",
        action="store_true",
        default=_parse_bool_env("EVAL_ALLOW_LIVE"),
        help="Explicit opt-in required for --mode live.",
    )
    parser.add_argument(
        "--merchant-url",
        default=os.environ.get("EVAL_MERCHANT_URL"),
        help="Dedicated merchant-api URL for --mode live (e.g. http://127.0.0.1:18001).",
    )
    parser.add_argument(
        "--sim-url",
        default=os.environ.get("EVAL_SIM_URL"),
        help="Dedicated sim-world URL for --mode live (e.g. http://127.0.0.1:18200).",
    )
    parser.add_argument(
        "--allow-remote-demo",
        action="store_true",
        default=_parse_bool_env("EVAL_ALLOW_REMOTE_DEMO"),
        help="Allow non-loopback hostnames in --mode live (still enforces demo dataset & tenant guard).",
    )
    parser.add_argument(
        "--reset-demo",
        action="store_true",
        default=False,
        help="Call POST /m/demo:reset before running live cases (requires --confirm-reset).",
    )
    parser.add_argument(
        "--confirm-reset",
        action="store_true",
        default=False,
        help="Explicit confirmation required together with --reset-demo.",
    )
    parser.add_argument(
        "--model-label",
        default=os.environ.get("EVAL_MODEL_LABEL"),
        help="Optional model label for live Q&A/multi-turn reporting (e.g. gpt-6-luna).",
    )
    parser.add_argument(
        "--case-timeout",
        type=float,
        default=float(os.environ.get("EVAL_CASE_TIMEOUT", "240")),
        help="Per-case timeout in seconds for --mode live (default: 240).",
    )
    parser.add_argument(
        "--ingest-timeout",
        type=float,
        default=float(os.environ.get("EVAL_INGEST_TIMEOUT", "60")),
        help="Ingest wait timeout in seconds for --mode live (default: 60).",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=float(os.environ.get("EVAL_POLL_INTERVAL", "2.0")),
        help="Polling interval in seconds for --mode live (default: 2.0).",
    )
    return parser


def _make_not_run_result(
    case: EvalCase,
    *,
    config_id: str,
    repeat_index: int,
    reason: str,
    model: str = "none",
) -> CaseResult:
    return CaseResult(
        case_id=case.case_id,
        title=case.title,
        suite=case.suite,
        case_type=case.case_type,
        group=case.group,
        config=config_id,
        model=model,
        status=CaseStatus.not_run,
        repeat_index=repeat_index,
        duration_ms=0,
        mt_tags=list(case.mt_tags),
        not_run_reason=reason,
    )


def _make_runner_error_result(
    case: EvalCase,
    *,
    config_id: str,
    repeat_index: int,
    error_kind: str,
    message: str,
    model: str = "unknown",
    duration_ms: int = 0,
) -> CaseResult:
    return CaseResult(
        case_id=case.case_id,
        title=case.title,
        suite=case.suite,
        case_type=case.case_type,
        group=case.group,
        config=config_id,
        model=model,
        status=CaseStatus.runner_error,
        repeat_index=repeat_index,
        duration_ms=duration_ms,
        mt_tags=list(case.mt_tags),
        error={"error_kind": error_kind, "message": redact_text(message)},
    )


def execute_eval(
    *,
    cases: list[EvalCase],
    configs: list[str],
    repeat: int,
    mode: EvalMode,
    suite: str,
    runner: EvalRunner,
    save_snapshot_path: pathlib.Path | None = None,
) -> tuple[EvalReport, tuple[str, ...]]:
    """Run cases across requested configs and repeats using the supplied runner."""
    warnings: list[str] = []
    if mode != EvalMode.live:
        warnings.append(
            f"Running in {mode.value!r} mode: results verify harness/replay/snapshot behavior and are NOT a live LLM baseline."
        )

    for cfg in configs:
        cap = CONFIG_CAPABILITIES[EvalConfigId(cfg)]
        if mode == EvalMode.live and not cap.supported_in_live:
            warnings.append(f"Config {cfg!r} unavailable in live API: {cap.limitation_note}")
        elif mode == EvalMode.replay and not cap.supported_in_replay:
            warnings.append(f"Config {cfg!r} unavailable in replay mode: {cap.limitation_note}")

    results: list[CaseResult] = []
    saved_observations: list[dict[str, Any]] = []
    extra_secrets: tuple[str, ...] = ()

    try:
        runner.prepare()
        for cfg in configs:
            for case in cases:
                for rep in range(1, repeat + 1):
                    outcome = runner.run_case(case, config_id=cfg, repeat_index=rep)
                    if outcome.not_run_reason is not None:
                        results.append(
                            _make_not_run_result(
                                case,
                                config_id=cfg,
                                repeat_index=rep,
                                reason=outcome.not_run_reason,
                                model=outcome.model,
                            )
                        )
                        saved_observations.append(
                            {
                                "case_id": case.case_id,
                                "config": cfg,
                                "repeat_index": rep,
                                "model": outcome.model,
                                "not_run_reason": outcome.not_run_reason,
                            }
                        )
                        continue

                    if outcome.error_kind is not None or outcome.observation is None:
                        results.append(
                            _make_runner_error_result(
                                case,
                                config_id=cfg,
                                repeat_index=rep,
                                error_kind=outcome.error_kind or "UNKNOWN_RUNNER_ERROR",
                                message=outcome.error_message or "Runner returned no observation",
                                model=outcome.model,
                                duration_ms=outcome.duration_ms,
                            )
                        )
                        saved_observations.append(
                            {
                                "case_id": case.case_id,
                                "config": cfg,
                                "repeat_index": rep,
                                "model": outcome.model,
                                "duration_ms": outcome.duration_ms,
                                "error": {
                                    "error_kind": outcome.error_kind or "UNKNOWN_RUNNER_ERROR",
                                    "message": outcome.error_message or "Runner returned no observation",
                                },
                            }
                        )
                        continue

                    obs = outcome.observation
                    saved_observations.append(
                        {
                            "case_id": case.case_id,
                            "config": cfg,
                            "repeat_index": rep,
                            "model": obs.model,
                            "duration_ms": obs.duration_ms,
                            "observation": obs.to_dict(),
                        }
                    )

                    if case.case_type == CaseType.investigation and isinstance(
                        obs, InvestigationObservation
                    ):
                        results.append(score_investigation(case, obs, config_id=cfg, repeat_index=rep))
                    elif case.case_type == CaseType.qa and isinstance(obs, QaObservation):
                        results.append(score_qa(case, obs, config_id=cfg, repeat_index=rep))
                    elif case.case_type == CaseType.multiturn and isinstance(
                        obs, MultiturnObservation
                    ):
                        results.append(score_multiturn(case, obs, config_id=cfg, repeat_index=rep))
                    else:
                        results.append(
                            _make_runner_error_result(
                                case,
                                config_id=cfg,
                                repeat_index=rep,
                                error_kind="OBSERVATION_TYPE_MISMATCH",
                                message=f"Expected observation for {case.case_type.value}, got {type(obs).__name__}",
                                model=outcome.model,
                                duration_ms=outcome.duration_ms,
                            )
                        )
    finally:
        extra_secrets = getattr(runner, "secrets_to_redact", ())
        runner.close()

    if save_snapshot_path is not None:
        write_snapshot(
            saved_observations,
            save_snapshot_path,
            source_mode=mode.value,
            suite=suite,
            extra_secrets=extra_secrets,
        )

    report = build_report(
        source_mode=mode,
        suite=suite,
        configs_requested=configs,
        repeat=repeat,
        results=results,
        warnings=warnings,
    )
    return report, extra_secrets


def main(argv: Sequence[str] | None = None, *, runner_override: EvalRunner | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.repeat < 1:
        sys.stderr.write("Error: --repeat must be >= 1\n")
        return int(ExitCode.INVALID_CONFIG)

    try:
        configs = _parse_configs(args.config)
        cases = load_suite(args.suite, case_ids=args.cases)
    except ValueError as exc:
        sys.stderr.write(f"Configuration error: {redact_text(str(exc))}\n")
        return int(ExitCode.INVALID_CONFIG)

    mode = EvalMode(args.mode)

    runner: EvalRunner
    if runner_override is not None:
        runner = runner_override
    elif mode == EvalMode.replay:
        runner = ReplayEvalRunner(cassettes_dir=args.cassettes_dir)
    elif mode == EvalMode.snapshot:
        if args.snapshot_file is None:
            sys.stderr.write("Configuration error: --mode snapshot requires --snapshot-file\n")
            return int(ExitCode.INVALID_CONFIG)
        runner = SnapshotEvalRunner(args.snapshot_file)
    else:
        runner = LiveHttpEvalRunner(
            allow_live=args.allow_live,
            merchant_url=args.merchant_url,
            sim_url=args.sim_url,
            allow_remote_demo=args.allow_remote_demo,
            reset_demo=args.reset_demo,
            confirm_reset=args.confirm_reset,
            case_timeout_s=args.case_timeout,
            ingest_timeout_s=args.ingest_timeout,
            poll_interval_s=args.poll_interval,
            model_label=args.model_label,
        )

    try:
        report, extra_secrets = execute_eval(
            cases=cases,
            configs=configs,
            repeat=args.repeat,
            mode=mode,
            suite=args.suite,
            runner=runner,
            save_snapshot_path=args.save_snapshot,
        )
    except RunnerExecutionError as exc:
        sys.stderr.write(f"Runner blocked/error [{exc.error_kind}]: {redact_text(str(exc))}\n")
        return int(ExitCode.RUNNER_ERROR)
    except ValueError as exc:
        sys.stderr.write(f"Invalid input: {redact_text(str(exc))}\n")
        return int(ExitCode.INVALID_CONFIG)

    if args.output is not None:
        write_json_report(report, args.output, extra_secrets=extra_secrets)

    if args.emit_json:
        sys.stdout.write(report_to_json(report, extra_secrets=extra_secrets))
    else:
        sys.stdout.write(format_text_summary(report, extra_secrets=extra_secrets))

    return report.exit_code
