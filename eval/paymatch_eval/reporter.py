"""JSON and human-readable report formatting with mandatory sensitive-data redaction."""

from __future__ import annotations

import json
import pathlib
from datetime import UTC, datetime

from .metrics import (
    compute_by_case,
    compute_by_config,
    compute_by_model,
    compute_exit_code,
    compute_mt_metrics,
    summarize_results,
)
from .models import (
    CONFIG_CAPABILITIES,
    CaseResult,
    CaseStatus,
    EvalMode,
    EvalReport,
)
from .redaction import redact_data

SCHEMA_VERSION = "paymatch.eval.report.v1"


def build_report(
    *,
    source_mode: EvalMode,
    suite: str,
    configs_requested: list[str],
    repeat: int,
    results: list[CaseResult],
    warnings: list[str] | None = None,
) -> EvalReport:
    exit_code = int(compute_exit_code(results))
    return EvalReport(
        schema_version=SCHEMA_VERSION,
        generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
        source_mode=source_mode,
        is_live_baseline=(source_mode == EvalMode.live),
        suite=suite,
        configs_requested=list(configs_requested),
        repeat=repeat,
        exit_code=exit_code,
        capabilities={k.value: v.to_dict() for k, v in CONFIG_CAPABILITIES.items()},
        summary=summarize_results(results),
        by_model=compute_by_model(results),
        by_config=compute_by_config(results),
        by_case=compute_by_case(results),
        mt_metrics=compute_mt_metrics(results),
        results=results,
        warnings=list(warnings or []),
    )


def report_to_json(report: EvalReport, extra_secrets: tuple[str, ...] = ()) -> str:
    safe_payload = redact_data(report.to_dict(), extra_secrets=extra_secrets)
    return json.dumps(safe_payload, ensure_ascii=False, indent=2) + "\n"


def write_json_report(
    report: EvalReport,
    output_path: pathlib.Path,
    extra_secrets: tuple[str, ...] = (),
) -> pathlib.Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    rendered = report_to_json(report, extra_secrets=extra_secrets)
    tmp = output_path.with_suffix(output_path.suffix + ".tmp")
    tmp.write_text(rendered, encoding="utf-8")
    tmp.replace(output_path)
    return output_path


def format_text_summary(report: EvalReport, extra_secrets: tuple[str, ...] = ()) -> str:
    safe = redact_data(report.to_dict(), extra_secrets=extra_secrets)
    s = safe["summary"]
    lines: list[str] = []
    baseline_tag = "LIVE BASELINE" if safe["is_live_baseline"] else f"NON-LIVE ({safe['source_mode'].upper()} — NOT A LIVE LLM BASELINE)"
    lines.append(f"=== PayMatch Eval Summary [{baseline_tag}] ===")
    lines.append(
        f"suite={safe['suite']} | configs={','.join(safe['configs_requested'])} | "
        f"repeat={safe['repeat']} | exit_code={safe['exit_code']}"
    )
    pass_rate_str = f"{s['pass_rate'] * 100:.1f}%" if s["pass_rate"] is not None else "n/a"
    lines.append(
        f"totals: total={s['total']} executed={s['executed']} passed={s['passed']} "
        f"failed={s['failed']} runner_error={s['runner_error']} not_run={s['not_run']} "
        f"pass_rate={pass_rate_str}"
    )

    if safe["warnings"]:
        lines.append("")
        lines.append("Warnings:")
        for w in safe["warnings"]:
            lines.append(f"  - {w}")

    lines.append("")
    lines.append("By Model:")
    for model, mstats in safe["by_model"].items():
        mrate = f"{mstats['pass_rate'] * 100:.1f}%" if mstats["pass_rate"] is not None else "n/a"
        lines.append(
            f"  - {model}: passed={mstats['passed']}/{mstats['executed']} ({mrate}), "
            f"failed={mstats['failed']}, runner_error={mstats['runner_error']}, not_run={mstats['not_run']}"
        )

    lines.append("")
    lines.append("By Config:")
    for cfg, cstats in safe["by_config"].items():
        crate = f"{cstats['pass_rate'] * 100:.1f}%" if cstats["pass_rate"] is not None else "n/a"
        lines.append(
            f"  - {cfg}: passed={cstats['passed']}/{cstats['executed']} ({crate}), "
            f"failed={cstats['failed']}, runner_error={cstats['runner_error']}, not_run={cstats['not_run']}"
        )

    lines.append("")
    lines.append("BRD MT1-MT6 (MT1/MT3/MT5 là proxy severity/RBAC/latency — chưa quan sát Gate/ledger hay người dùng):")
    for mt_id in ("MT1", "MT2", "MT3", "MT4", "MT5", "MT6"):
        m = safe["mt_metrics"][mt_id]
        extra = ""
        if mt_id == "MT1" and m["evaluated"]:
            extra = f" (proxy_violations={m['violations']}/{m['evaluated']})"
        elif mt_id == "MT2" and m["evaluated"]:
            extra = f" ({m['detected']}/{m['evaluated']} = {m['rate'] * 100:.1f}%)"
        elif mt_id == "MT3" and m["evaluated"]:
            extra = (
                f" (non_green={m['non_green']}/{m['evaluated']}, "
                f"reason_ok={m['reason_matched']}/{m['evaluated']})"
            )
        elif mt_id == "MT4" and m["evaluated"]:
            extra = f" (false_alarms={m['false_alarms']}/{m['evaluated']})"
        elif mt_id == "MT5" and m["evaluated_green"]:
            extra = f" (green_severity={m['green_kept_green']}/{m['evaluated_green']}, median_ms={m['median_investigation_ms']})"
        elif mt_id == "MT6" and m["evaluated"]:
            extra = f" (passed={m['passed']}/{m['evaluated']})"
        lines.append(f"  - {mt_id} [{m['status']}]: {m['name']}{extra}")

    lines.append("")
    lines.append("Per Case:")
    for r in safe["results"]:
        st = r["status"]
        tag = st.upper()
        detail = ""
        if st == CaseStatus.not_run.value and r.get("not_run_reason"):
            detail = f" ({r['not_run_reason']})"
        elif st == CaseStatus.runner_error.value and r.get("error"):
            detail = f" ({r['error'].get('error_kind')}: {r['error'].get('message')})"
        elif st == CaseStatus.failed.value:
            failed_checks = [c["name"] for c in r.get("checks", []) if not c["passed"]]
            detail = f" (failed checks: {', '.join(failed_checks)})"
        elif r["case_type"] == "investigation":
            detail = f" (severity={r['actual'].get('severity')}, codes={r['actual'].get('reason_codes')})"
        rep = f"#r{r['repeat_index']}" if safe["repeat"] > 1 else ""
        lines.append(
            f"  [{tag:12}] {r['case_id']}{rep} | cfg={r['config']} | model={r['model']} | "
            f"{r['duration_ms']}ms{detail}"
        )

    return "\n".join(lines) + "\n"
