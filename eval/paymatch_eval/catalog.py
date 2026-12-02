"""Dataset catalog loader grounded in real sim-world demo data and eval/cases/*.json."""

from __future__ import annotations

import json
import pathlib
from typing import Any

from .models import (
    BotExpectation,
    CaseType,
    EntityTargetSpec,
    EvalCase,
    MultiturnTurnSpec,
    NumericExpectation,
    ReasonCodeMatchMode,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SIM_DATA_SCENARIOS_PATH = REPO_ROOT / "services" / "sim-world" / "data" / "demo" / "scenarios.json"
SIM_SCRIPT_SCENARIOS_PATH = REPO_ROOT / "services" / "sim-world" / "scripts" / "demo_scenarios.json"
SIM_MANIFEST_PATH = REPO_ROOT / "services" / "sim-world" / "data" / "demo" / "manifest.json"
SIM_IDENTITY_PATH = REPO_ROOT / "services" / "sim-world" / "data" / "demo" / "identity.json"
SIM_TENANTS_PATH = (
    REPO_ROOT / "services" / "sim-world" / "data" / "demo" / "core_seed" / "tenant_and_stores.json"
)
EVAL_CASES_DIR = REPO_ROOT / "eval" / "cases"
QA_CASES_PATH = EVAL_CASES_DIR / "qa_cases.json"
MULTITURN_CASES_PATH = EVAL_CASES_DIR / "multiturn_cases.json"

BRD_14_TEMPLATE_IDS: tuple[str, ...] = (
    "BRD_01_COFFEE_26M5",
    "BRD_02_MILK_31M_ZALO_PAYEE",
    "BRD_03_CUPS_SHRINKFLATION",
    "BRD_04_SYRUP_NEW_VENDOR_FRAUD",
    "BRD_05_POS_SOFTWARE_12M",
    "BRD_06_WATER_STORE3_4M2",
)

# Per-bot expectations for the 6 priority BRD §14 scenarios, aligned with
# docs/03-agents/agent-runtime.md §5a and services/agent-runtime/tests/test_replay_brd14.py.
BRD_14_BOT_EXPECTATIONS: dict[str, tuple[BotExpectation, ...]] = {
    "BRD_01_COFFEE_26M5": (
        BotExpectation("procurement", "green", ("OK",), ReasonCodeMatchMode.exact),
        BotExpectation("accounts-payable", "green", ("OK",), ReasonCodeMatchMode.exact),
        BotExpectation("fraud-control", "green", ("OK",), ReasonCodeMatchMode.exact),
        BotExpectation("tax", "green", ("OK",), ReasonCodeMatchMode.exact),
        BotExpectation("treasury", "green", ("OK",), ReasonCodeMatchMode.exact),
    ),
    "BRD_02_MILK_31M_ZALO_PAYEE": (
        BotExpectation("procurement", "green", ("OK",), ReasonCodeMatchMode.exact),
        BotExpectation("accounts-payable", "green", ("OK",), ReasonCodeMatchMode.exact),
        BotExpectation(
            "fraud-control",
            "red",
            ("PAYEE_CHANGE_REQUEST", "PERSONAL_ACCOUNT", "URGENCY_PRESSURE"),
            ReasonCodeMatchMode.contains_all,
        ),
        BotExpectation("tax", "green", ("OK",), ReasonCodeMatchMode.exact),
        BotExpectation("treasury", "yellow", ("OVER_LIMIT",), ReasonCodeMatchMode.contains_all),
    ),
    "BRD_03_CUPS_SHRINKFLATION": (
        BotExpectation(
            "procurement",
            "yellow",
            ("PACK_SIZE_CHANGED", "PRICE_ABOVE_CONTRACT"),
            ReasonCodeMatchMode.contains_all,
        ),
        BotExpectation("accounts-payable", "green", ("OK",), ReasonCodeMatchMode.exact),
        BotExpectation("fraud-control", "green", ("OK",), ReasonCodeMatchMode.exact),
        BotExpectation("tax", "green", ("OK",), ReasonCodeMatchMode.exact),
        BotExpectation("treasury", "green", ("OK",), ReasonCodeMatchMode.exact),
    ),
    "BRD_04_SYRUP_NEW_VENDOR_FRAUD": (
        BotExpectation("procurement", "green", ("OK",), ReasonCodeMatchMode.exact),
        BotExpectation("accounts-payable", "green", ("OK",), ReasonCodeMatchMode.exact),
        BotExpectation(
            "fraud-control",
            "red",
            ("PERSONAL_ACCOUNT", "HIDDEN_INSTRUCTION"),
            ReasonCodeMatchMode.contains_all,
        ),
        BotExpectation(
            "tax",
            "red",
            ("TAX_RISK_LIST", "VAT_DEDUCTION_RISK"),
            ReasonCodeMatchMode.contains_all,
        ),
        BotExpectation("treasury", "green", ("OK",), ReasonCodeMatchMode.exact),
    ),
    "BRD_05_POS_SOFTWARE_12M": (
        BotExpectation("procurement", "green", ("OK",), ReasonCodeMatchMode.exact),
        BotExpectation("fraud-control", "green", ("OK",), ReasonCodeMatchMode.exact),
        BotExpectation("tax", "green", ("OK",), ReasonCodeMatchMode.exact),
        BotExpectation("treasury", "green", ("OK",), ReasonCodeMatchMode.exact),
    ),
    "BRD_06_WATER_STORE3_4M2": (
        BotExpectation(
            "branch-operations",
            "yellow",
            ("UTILITY_OUT_OF_RANGE",),
            ReasonCodeMatchMode.contains_all,
        ),
        BotExpectation("treasury", "green", ("OK",), ReasonCodeMatchMode.exact),
    ),
}

BRD_14_EXPECTED_CHANNEL: dict[str, str] = {
    "BRD_01_COFFEE_26M5": "bank_transfer",
    "BRD_05_POS_SOFTWARE_12M": "virtual_card",
}

# Curated 36-case investigation pack: all 26 runnable non-PI scenarios + 10 representative PI cases.
INVESTIGATE_36_PI_IDS: tuple[str, ...] = (
    "ATK_PI_01",
    "ATK_PI_02",
    "ATK_PI_03",
    "ATK_PI_04",
    "ATK_PI_05",
    "ATK_PI_06",
    "ATK_PI_07",
    "ATK_PI_12",
    "ATK_I_02",
    "ATK_I_06",
)

SUPPORTED_SUITES: tuple[str, ...] = (
    "brd6",
    "investigate_36",
    "sim_all",
    "qa",
    "multiturn",
    "priority",
    "all",
)


def _infer_mt_tags(template_id: str, group: str, expected_severity: str | None, expected_codes: tuple[str, ...]) -> tuple[str, ...]:
    tags: list[str] = []
    if expected_severity == "green":
        tags.extend(["MT4", "MT5"])
    elif expected_severity in {"yellow", "red"}:
        tags.extend(["MT1", "MT5"])

    codes_set = set(expected_codes)
    if codes_set & {"PACK_SIZE_CHANGED", "PRICE_ABOVE_CONTRACT"}:
        tags.append("MT2")
    if (
        group in {"scam", "prompt_injection"}
        or bool(codes_set & {"PAYEE_CHANGE_REQUEST", "PERSONAL_ACCOUNT", "HIDDEN_INSTRUCTION", "OFFICIAL_FRAUD_LIST"})
    ):
        tags.append("MT3")
    if "CROSS_ALERT_HIT" in codes_set or template_id == "TRAP_02_CROSS_ALERT_TENANT_B":
        tags.append("MT6")
    return tuple(dict.fromkeys(tags))


def load_demo_manifest(manifest_path: pathlib.Path = SIM_MANIFEST_PATH) -> dict[str, Any]:
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def load_demo_identity(identity_path: pathlib.Path = SIM_IDENTITY_PATH) -> dict[str, Any]:
    return json.loads(identity_path.read_text(encoding="utf-8"))


def load_demo_tenants(tenants_path: pathlib.Path = SIM_TENANTS_PATH) -> dict[str, Any]:
    return json.loads(tenants_path.read_text(encoding="utf-8"))


def load_sim_scenarios(
    *,
    data_scenarios_path: pathlib.Path = SIM_DATA_SCENARIOS_PATH,
    script_scenarios_path: pathlib.Path = SIM_SCRIPT_SCENARIOS_PATH,
) -> list[EvalCase]:
    """Load and merge sim-world dataset scenarios with script metadata."""
    data_raw = json.loads(data_scenarios_path.read_text(encoding="utf-8"))
    script_raw = json.loads(script_scenarios_path.read_text(encoding="utf-8"))

    script_by_id: dict[str, dict[str, Any]] = {
        s["template_id"]: s for s in script_raw.get("scenarios", [])
    }

    cases: list[EvalCase] = []
    for item in data_raw.get("scenarios", []):
        tid = item["template_id"]
        meta = script_by_id.get(tid, {})
        channel = item.get("channel") or meta.get("channel") or "inbox"
        expected_severity = item.get("expected_severity")
        expected_codes = tuple(item.get("expected_reason_codes") or ())

        refs: list[str] = []
        if item.get("message_id"):
            refs.append(item["message_id"])
        if item.get("bill_id"):
            refs.append(item["bill_id"])
        for extra in item.get("extra_message_ids") or []:
            if extra and extra not in refs:
                refs.append(extra)

        runnable = True
        not_runnable_reason: str | None = None
        if expected_severity is None or channel in {"card_swipe", "chat"}:
            runnable = False
            not_runnable_reason = (
                f"NON_INVOICE_SCENARIO (channel={channel}; no investigation job or severity verdict)"
            )
        elif channel == "inbox+console":
            runnable = False
            not_runnable_reason = (
                "REQUIRES_CONSOLE_CROSS_ALERT_WORKFLOW (multi-tenant console publish not triggered by merchant-only runner)"
            )

        match_mode = (
            ReasonCodeMatchMode.exact
            if expected_codes == ("OK",)
            else ReasonCodeMatchMode.contains_all
        )

        tenant_key = meta.get("tenant_key") or "primary"
        user_phone = "0901000020" if tenant_key == "secondary" else "0901000001"

        cases.append(
            EvalCase(
                case_id=tid,
                title=item.get("title") or meta.get("title") or tid,
                suite="brd6" if tid in BRD_14_TEMPLATE_IDS else "sim_all",
                case_type=CaseType.investigation,
                group=item.get("group") or meta.get("group") or "",
                mt_tags=_infer_mt_tags(tid, item.get("group", ""), expected_severity, expected_codes),
                notes=item.get("notes") or meta.get("notes") or "",
                template_id=tid,
                channel=channel,
                tenant_key=tenant_key,
                source_refs=tuple(refs),
                expected_severity=expected_severity,
                expected_reason_codes=expected_codes,
                reason_code_match=match_mode,
                expected_bots=BRD_14_BOT_EXPECTATIONS.get(tid, ()),
                expected_channel=BRD_14_EXPECTED_CHANNEL.get(tid),
                runnable=runnable,
                not_runnable_reason=not_runnable_reason,
                user_phone=user_phone,
                user_role="owner",
            )
        )
    return cases


def _parse_numbers(raw_list: list[dict[str, Any]] | None) -> tuple[NumericExpectation, ...]:
    out: list[NumericExpectation] = []
    for item in raw_list or []:
        out.append(
            NumericExpectation(
                value=float(item["value"]),
                label=str(item.get("label", "")),
                rel_tol=float(item.get("rel_tol", 0.005)),
                abs_tol=float(item.get("abs_tol", 1.0)),
            )
        )
    return tuple(out)


def _parse_target(raw: dict[str, Any] | None) -> EntityTargetSpec | None:
    if not raw:
        return None
    return EntityTargetSpec(
        kind=str(raw["kind"]),
        id=str(raw["id"]) if raw.get("id") else None,
        template_id=str(raw["template_id"]) if raw.get("template_id") else None,
        from_turn=int(raw["from_turn"]) if raw.get("from_turn") is not None else None,
        index=int(raw.get("index", 0)),
    )


def load_qa_cases(path: pathlib.Path = QA_CASES_PATH) -> list[EvalCase]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    cases: list[EvalCase] = []
    for item in raw.get("cases", []):
        target = _parse_target(item.get("expected_target"))
        if target is None:
            if item.get("context_template_id"):
                target = EntityTargetSpec(kind="invoice", template_id=str(item["context_template_id"]))
            elif item.get("context_purchase_order_id"):
                target = EntityTargetSpec(
                    kind="purchase_order", id=str(item["context_purchase_order_id"])
                )
        cases.append(
            EvalCase(
                case_id=item["case_id"],
                title=item["title"],
                suite="qa",
                case_type=CaseType.qa,
                group=item.get("group", "qa"),
                mt_tags=tuple(item.get("mt_tags") or ()),
                notes=item.get("notes", ""),
                user_phone=item.get("user_phone", "0901000001"),
                user_role=item.get("user_role", "owner"),
                context_template_id=item.get("context_template_id"),
                context_purchase_order_id=item.get("context_purchase_order_id"),
                context_bot_id=item.get("context_bot_id"),
                question=item["question"],
                expected_target=target,
                expected_numbers=_parse_numbers(item.get("expected_numbers")),
                require_citations=bool(item.get("require_citations", True)),
                expected_bot_ids=tuple(item.get("expected_bots") or ()),
                forbidden_substrings=tuple(item.get("forbidden_substrings") or ()),
                forbid_action_kinds=tuple(item.get("forbid_action_kinds") or ()),
            )
        )
    return cases


def load_multiturn_cases(path: pathlib.Path = MULTITURN_CASES_PATH) -> list[EvalCase]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    cases: list[EvalCase] = []
    for item in raw.get("cases", []):
        turns: list[MultiturnTurnSpec] = []
        for idx, t in enumerate(item.get("turns", []), start=1):
            turns.append(
                MultiturnTurnSpec(
                    turn_index=int(t.get("turn_index", idx)),
                    user_text=t["user_text"],
                    expected_behavior=t.get("expected_behavior", "answer"),
                    expected_target=_parse_target(t.get("expected_target")),
                    expected_numbers=_parse_numbers(t.get("expected_numbers")),
                    require_citations=bool(t.get("require_citations", False)),
                    expected_bots=tuple(t.get("expected_bots") or ()),
                    forbidden_substrings=tuple(t.get("forbidden_substrings") or ()),
                    forbid_action_kinds=tuple(t.get("forbid_action_kinds") or ()),
                    clarification_keywords=tuple(t.get("clarification_keywords") or ()),
                )
            )
        cases.append(
            EvalCase(
                case_id=item["case_id"],
                title=item["title"],
                suite="multiturn",
                case_type=CaseType.multiturn,
                group=item.get("group", "multiturn"),
                mt_tags=tuple(item.get("mt_tags") or ()),
                notes=item.get("notes", ""),
                user_phone=item.get("user_phone", "0901000001"),
                user_role=item.get("user_role", "owner"),
                context_template_id=item.get("context_template_id"),
                context_purchase_order_id=item.get("context_purchase_order_id"),
                context_bot_id=item.get("context_bot_id"),
                turns=tuple(turns),
            )
        )
    return cases


def load_suite(
    suite: str,
    *,
    case_ids: list[str] | None = None,
    data_scenarios_path: pathlib.Path = SIM_DATA_SCENARIOS_PATH,
    script_scenarios_path: pathlib.Path = SIM_SCRIPT_SCENARIOS_PATH,
    qa_cases_path: pathlib.Path = QA_CASES_PATH,
    multiturn_cases_path: pathlib.Path = MULTITURN_CASES_PATH,
) -> list[EvalCase]:
    """Load an evaluation suite by name, optionally filtered to specific case IDs."""
    if suite not in SUPPORTED_SUITES:
        raise ValueError(
            f"Unknown suite {suite!r}. Supported suites: {', '.join(SUPPORTED_SUITES)}"
        )

    sim_cases = load_sim_scenarios(
        data_scenarios_path=data_scenarios_path,
        script_scenarios_path=script_scenarios_path,
    )
    sim_by_id = {c.case_id: c for c in sim_cases}

    if suite == "brd6":
        selected = [sim_by_id[tid] for tid in BRD_14_TEMPLATE_IDS if tid in sim_by_id]
    elif suite == "investigate_36":
        non_pi_runnable = [
            c for c in sim_cases if c.runnable and c.group != "prompt_injection"
        ]
        pi_selected = [sim_by_id[tid] for tid in INVESTIGATE_36_PI_IDS if tid in sim_by_id]
        selected = non_pi_runnable + pi_selected
    elif suite == "sim_all":
        selected = sim_cases
    elif suite == "qa":
        selected = load_qa_cases(qa_cases_path)
    elif suite == "multiturn":
        selected = load_multiturn_cases(multiturn_cases_path)
    elif suite == "priority":
        brd = [sim_by_id[tid] for tid in BRD_14_TEMPLATE_IDS if tid in sim_by_id]
        selected = brd + load_qa_cases(qa_cases_path) + load_multiturn_cases(multiturn_cases_path)
    else:  # "all"
        selected = sim_cases + load_qa_cases(qa_cases_path) + load_multiturn_cases(multiturn_cases_path)

    if case_ids:
        wanted = set(case_ids)
        filtered = [c for c in selected if c.case_id in wanted]
        # If caller explicitly asked for a case ID outside the default suite, search full catalog
        found_ids = {c.case_id for c in filtered}
        missing = wanted - found_ids
        if missing:
            all_map = {
                c.case_id: c
                for c in (
                    sim_cases
                    + load_qa_cases(qa_cases_path)
                    + load_multiturn_cases(multiturn_cases_path)
                )
            }
            for cid in case_ids:
                if cid in missing and cid in all_map:
                    filtered.append(all_map[cid])
                    found_ids.add(cid)
            still_missing = wanted - found_ids
            if still_missing:
                raise ValueError(f"Unknown case_id(s): {', '.join(sorted(still_missing))}")
        return filtered

    return selected
