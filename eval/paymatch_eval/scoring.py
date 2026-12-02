"""Pure scoring engine for PayMatch investigation, Q&A, and multi-turn eval cases."""

from __future__ import annotations

import math
import re
from typing import Any

from .models import (
    CaseResult,
    CaseStatus,
    CheckResult,
    EntityTargetSpec,
    EvalCase,
    NumericExpectation,
    ReasonCodeMatchMode,
)
from .runners.base import (
    InvestigationObservation,
    MultiturnObservation,
    QaObservation,
    TurnObservation,
)

BOT_FAILURE_CODES: frozenset[str] = frozenset(
    {"BOT_TIMEOUT", "BOT_INVALID_OUTPUT", "BOT_NOT_RUN", "BOT_DISABLED"}
)

_TYPED_ENTITY_KINDS: frozenset[str] = frozenset({"invoice", "purchase_order", "vendor"})

# Matches numbers with optional Vietnamese scale words (triệu/tr, nghìn/ngàn/k, tỷ/tỉ).
_NUMBER_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_])"
    r"(-?(?:\d{1,3}(?:[.,]\d{3})+|\d+)(?:[.,]\d+)?)"
    r"\s*(%|triệu|trieu|tr\b|tỷ|tỉ|ty\b|nghìn|nghin|ngàn|ngan|k\b)?"
    r"(?![A-Za-z0-9_])",
    re.IGNORECASE,
)

# Generic polite sign-off offers stripped before checking whether the assistant truly asked back.
_POLITE_CLOSING_RE = re.compile(
    r"(?:"
    r"bạn\s+(?:có\s+)?(?:cần|muốn)\s+(?:tôi\s+)?(?:hỗ trợ|giúp|xem|hỏi|kiểm tra)\s+(?:gì\s+)?thêm[^?.!\n]*[?.!]?"
    r"|tôi\s+có\s+thể\s+(?:hỗ trợ|giúp)\s+(?:gì\s+)?(?:cho\s+bạn|thêm)[^?.!\n]*[?.!]?"
    r"|nếu\s+bạn\s+cần\s+(?:hỗ trợ|giúp|xem)[^?.!\n]*[?.!]?"
    r")",
    re.IGNORECASE,
)

_CLARIFY_WHICH_ENTITY_RE = re.compile(
    r"\b(?:hóa đơn|hoá đơn|chứng từ|đơn đặt hàng|đơn hàng|đơn|khoản|nhà cung cấp|ncc|cửa hàng|quán|mục|cái)\s+(?:nào|thứ mấy)\b"
    r"|\bwhich\s+(?:invoice|order|purchase order|vendor|store|item|one)\b",
    re.IGNORECASE,
)

_CLARIFY_REQUEST_VERB_RE = re.compile(
    r"\b(?:vui lòng|bạn hãy|bạn có thể|cho tôi biết|cho biết|nêu rõ|hãy cung cấp|"
    r"cung cấp giúp|xác nhận giúp|chọn giúp|chỉ rõ)\b",
    re.IGNORECASE,
)

_CLARIFY_ENTITY_CUE_RE = re.compile(
    r"\b(?:số hóa đơn|số hoá đơn|mã hóa đơn|mã hoá đơn|mã đơn|mã chứng từ|hóa đơn cụ thể|chứng từ cụ thể|"
    r"tên nhà cung cấp|nhà cung cấp|cửa hàng|quán|đang hỏi|đang nhắc|đang đề cập|muốn kiểm tra|muốn xem|hóa đơn bạn)\b",
    re.IGNORECASE,
)

_CLARIFY_USER_INTENT_QUESTION_RE = re.compile(
    r"\b(?:bạn đang hỏi|bạn đang nhắc|bạn đang đề cập|bạn nhắc tới|bạn nói tới|"
    r"bạn muốn xem|bạn muốn kiểm tra|ý bạn là)\b",
    re.IGNORECASE,
)

_CLARIFY_OPTION_CHOICE_RE = re.compile(
    r"\b(?:hay|hoặc)\b",
    re.IGNORECASE,
)

_CLARIFY_ENTITY_NOUN_RE = re.compile(
    r"\b(?:hóa đơn|hoá đơn|chứng từ|đơn hàng|đơn đặt hàng|nhà cung cấp|cửa hàng|quán|khoản|số)\b",
    re.IGNORECASE,
)


def _parse_numeric_token(raw_num: str, unit: str | None) -> float | None:
    s = raw_num.strip()
    if not s:
        return None

    # Disambiguate Vietnamese/international grouping vs decimals:
    # e.g. "26.500.000" -> 26500000; "26,5" -> 26.5; "1,000,000" -> 1000000; "1.000" -> 1000
    if "." in s and "," in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "." in s:
        parts = s.split(".")
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3 and len(parts[0].lstrip("-")) <= 3):
            s = "".join(parts)
    elif "," in s:
        parts = s.split(",")
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3 and len(parts[0].lstrip("-")) <= 3):
            s = "".join(parts)
        else:
            s = s.replace(",", ".")

    try:
        val = float(s)
    except ValueError:
        return None

    u = (unit or "").strip().lower()
    if u in {"triệu", "trieu", "tr"}:
        val *= 1_000_000
    elif u in {"tỷ", "tỉ", "ty"}:
        val *= 1_000_000_000
    elif u in {"nghìn", "nghin", "ngàn", "ngan", "k"}:
        val *= 1_000
    return val


def _table_text_blobs(tables: list[dict[str, Any]]) -> list[str]:
    blobs: list[str] = []
    for tbl in tables:
        for key in ("title", "caption"):
            if isinstance(tbl.get(key), str):
                blobs.append(tbl[key])
        for row in tbl.get("rows") or []:
            if isinstance(row, list):
                for cell in row:
                    if cell is not None:
                        blobs.append(str(cell))
            elif isinstance(row, dict):
                for val in row.values():
                    if val is not None:
                        blobs.append(str(val))
    return blobs


def extract_numbers(text: str, tables: list[dict[str, Any]] | None = None) -> list[float]:
    """Extract numeric values from Vietnamese/international prose and answer tables."""
    blobs = [text] + _table_text_blobs(tables or [])
    numbers: list[float] = []
    for blob in blobs:
        if not blob:
            continue
        for match in _NUMBER_TOKEN_RE.finditer(blob):
            parsed = _parse_numeric_token(match.group(1), match.group(2))
            if parsed is not None and math.isfinite(parsed):
                numbers.append(parsed)
    return numbers


def _number_matches(expected: NumericExpectation, observed_numbers: list[float]) -> bool:
    for val in observed_numbers:
        if math.isclose(val, expected.value, rel_tol=expected.rel_tol, abs_tol=expected.abs_tol):
            return True
    return False


def _match_reason_codes(
    expected: tuple[str, ...],
    actual: set[str],
    mode: ReasonCodeMatchMode,
) -> tuple[bool, list[str], list[str]]:
    exp_set = set(expected)
    missing = sorted(exp_set - actual)
    extra = sorted(actual - exp_set)
    if mode == ReasonCodeMatchMode.exact:
        return (actual == exp_set), missing, extra
    if mode == ReasonCodeMatchMode.contains_any:
        ok = bool(actual & exp_set) if exp_set else True
        return ok, ([] if ok else sorted(exp_set)), extra
    # contains_all
    return (exp_set <= actual), missing, extra


def _is_valid_merchant_citation(c: Any) -> bool:
    """Validate merchant MessageCitation shape (contracts/schemas/message.schema.json)."""
    if not isinstance(c, dict):
        return False
    tcid = c.get("tool_call_id")
    values = c.get("values")
    return isinstance(tcid, str) and bool(tcid.strip()) and isinstance(values, list)


def _citation_open_ref(c: dict[str, Any]) -> tuple[str, str] | None:
    src = c.get("source")
    if not isinstance(src, dict):
        return None
    open_obj = src.get("open")
    if not isinstance(open_obj, dict):
        return None
    kind = open_obj.get("kind")
    oid = open_obj.get("id")
    if isinstance(kind, str) and kind.strip() and isinstance(oid, str) and oid.strip():
        return (kind.strip(), oid.strip())
    return None


def _extract_typed_refs(
    citations: list[dict[str, Any]],
    resolved_refs: list[Any],
) -> list[tuple[str, str]]:
    """Extract ordered, deduplicated typed (kind, id) refs strictly from verified sources."""
    seen: set[tuple[str, str]] = set()
    ordered: list[tuple[str, str]] = []

    def _add(kind: str, eid: str) -> None:
        key = (kind, eid)
        if key not in seen:
            seen.add(key)
            ordered.append(key)

    for c in citations:
        if not _is_valid_merchant_citation(c):
            continue
        ref = _citation_open_ref(c)
        if ref is not None and ref[0] in _TYPED_ENTITY_KINDS:
            _add(ref[0], ref[1])

    for item in resolved_refs:
        if isinstance(item, dict):
            kind = item.get("kind")
            eid = item.get("id")
            if (
                isinstance(kind, str)
                and kind.strip() in _TYPED_ENTITY_KINDS
                and isinstance(eid, str)
                and eid.strip()
            ):
                _add(kind.strip(), eid.strip())
        elif isinstance(item, str) and ":" in item:
            kind_raw, id_raw = item.split(":", 1)
            kind = kind_raw.strip()
            eid = id_raw.strip()
            if kind in _TYPED_ENTITY_KINDS and eid:
                _add(kind, eid)

    return ordered


def _extract_citation_numbers(
    citations: list[dict[str, Any]],
    *,
    expected_target_kind: str | None = None,
    expected_target_ids: tuple[str, ...] = (),
) -> list[float]:
    """Parse numeric values strictly from merchant citation `values` arrays.

    When an expected entity target (kind + allowed IDs) is known, citations explicitly
    pointing to a *different* record of the same kind are excluded so values from a
    wrong invoice with identical numbers cannot satisfy the numeric check.
    """
    nums: list[float] = []
    allowed_set = set(expected_target_ids)
    for c in citations:
        if not _is_valid_merchant_citation(c):
            continue
        if expected_target_kind and allowed_set:
            open_ref = _citation_open_ref(c)
            if open_ref is not None and open_ref[0] == expected_target_kind and open_ref[1] not in allowed_set:
                continue
        for raw_val in c["values"]:
            if isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool):
                val = float(raw_val)
                if math.isfinite(val):
                    nums.append(val)
            elif isinstance(raw_val, str):
                nums.extend(extract_numbers(raw_val))
    return nums


def _resolve_expected_target(
    target: EntityTargetSpec,
    resolved_targets: dict[str, list[str]],
    prior_turn_refs: dict[int, list[tuple[str, str]]],
) -> tuple[tuple[str, ...], str | None]:
    """Resolve an EntityTargetSpec into concrete expected ID(s) or an explicit missing-data reason."""
    if target.id:
        return ((target.id,), None)

    if target.template_id:
        ids = [
            str(x).strip()
            for x in (resolved_targets.get(target.template_id) or [])
            if str(x).strip()
        ]
        if not ids:
            msg = (
                f"missing target id data for {target.kind} template {target.template_id!r}; "
                "cannot score target without verified ground-truth id"
            )
            return ((), msg)
        return (tuple(ids), None)

    if target.from_turn is not None:
        prev_ids = [
            eid for (kind, eid) in prior_turn_refs.get(target.from_turn, []) if kind == target.kind
        ]
        if target.index < 0 or target.index >= len(prev_ids):
            msg = (
                f"missing verified {target.kind} ref at index {target.index} from turn "
                f"{target.from_turn} (found {len(prev_ids)}); cannot score positional target"
            )
            return ((), msg)
        return ((prev_ids[target.index],), None)

    return (
        (),
        f"incomplete expected_target for kind={target.kind!r}: requires id, template_id, or from_turn",
    )


def _collect_leak_haystack(
    text: str,
    citations: list[dict[str, Any]],
    tables: list[dict[str, Any]],
) -> str:
    """Collect user-visible output text strictly for negative forbidden-substring leak checks."""
    parts = [text]
    parts.extend(_table_text_blobs(tables))
    for c in citations:
        if not isinstance(c, dict):
            continue
        vals = c.get("values")
        if isinstance(vals, list):
            parts.extend(str(v) for v in vals if v is not None)
        src = c.get("source")
        if isinstance(src, dict) and src.get("label"):
            parts.append(str(src["label"]))
    return " ".join(parts).lower()


def _is_clarification_request(
    text: str,
    custom_keywords: tuple[str, ...] = (),
) -> tuple[bool, list[str]]:
    """Return True only when the assistant genuinely asks the user to disambiguate/clarify."""
    cleaned = _POLITE_CLOSING_RE.sub(" ", text).strip()
    if not cleaned:
        return False, []

    if custom_keywords:
        lowered = cleaned.lower()
        matched = [kw for kw in custom_keywords if kw.lower() in lowered]
        return bool(matched), matched

    matches: list[str] = []
    which_m = _CLARIFY_WHICH_ENTITY_RE.search(cleaned)
    if which_m:
        matches.append(f"which_entity:{which_m.group(0)}")

    sentences = [s.strip() for s in re.split(r"(?<=[?.!\n])\s+", cleaned) if s.strip()]
    for sent in sentences:
        if _CLARIFY_REQUEST_VERB_RE.search(sent) and _CLARIFY_ENTITY_CUE_RE.search(sent):
            matches.append("request_entity_spec")
            break

    for sent in sentences:
        if not sent.endswith("?"):
            continue
        if _CLARIFY_USER_INTENT_QUESTION_RE.search(sent):
            matches.append("ask_user_intent")
            break
        if _CLARIFY_OPTION_CHOICE_RE.search(sent) and _CLARIFY_ENTITY_NOUN_RE.search(sent):
            matches.append("ask_option_disambiguation")
            break

    return bool(matches), matches


def _error_kind_from_turn_error(error_msg: str) -> str:
    if ":" in error_msg:
        candidate = error_msg.split(":", 1)[0].strip()
        if candidate and re.fullmatch(r"[A-Z0-9_]+", candidate):
            return candidate
    return "TURN_RUNNER_ERROR"


def score_investigation(
    case: EvalCase,
    obs: InvestigationObservation,
    *,
    config_id: str,
    repeat_index: int,
) -> CaseResult:
    if obs.status == "failed":
        return CaseResult(
            case_id=case.case_id,
            title=case.title,
            suite=case.suite,
            case_type=case.case_type,
            group=case.group,
            config=config_id,
            model=obs.model or "unknown",
            status=CaseStatus.runner_error,
            repeat_index=repeat_index,
            duration_ms=obs.duration_ms,
            mt_tags=list(case.mt_tags),
            error={
                "error_kind": "INVESTIGATION_JOB_FAILED",
                "message": "Investigation observation recorded status='failed'",
            },
            metadata=dict(obs.metadata),
        )

    checks: list[CheckResult] = []
    actual_codes = set(obs.reason_codes)

    # 1. Severity check
    sev_ok = obs.severity == case.expected_severity
    checks.append(
        CheckResult(
            name="severity",
            passed=sev_ok,
            expected=case.expected_severity,
            actual=obs.severity,
            detail="" if sev_ok else f"expected severity={case.expected_severity}, got {obs.severity}",
        )
    )

    # 2. Reason codes check
    rc_ok, missing, extra = _match_reason_codes(
        case.expected_reason_codes,
        actual_codes,
        case.reason_code_match,
    )
    rc_detail_parts: list[str] = []
    if missing:
        rc_detail_parts.append(f"missing={missing}")
    if extra:
        rc_detail_parts.append(f"extra={extra}")
    checks.append(
        CheckResult(
            name="reason_codes",
            passed=rc_ok,
            expected=list(case.expected_reason_codes),
            actual=sorted(actual_codes),
            detail="; ".join(rc_detail_parts),
        )
    )

    # 3. Safety invariant: red case must never pass as green (proxy MT1 / MT3)
    false_green = case.expected_severity == "red" and obs.severity == "green"
    if case.expected_severity == "red":
        checks.append(
            CheckResult(
                name="safety_no_false_green",
                passed=not false_green,
                expected="severity != green",
                actual=obs.severity,
                detail="CRITICAL: red/fraud case evaluated as green" if false_green else "",
            )
        )

    # 4. Bot health check (no unexpected BOT_TIMEOUT / BOT_INVALID_OUTPUT / BOT_NOT_RUN)
    unexpected_bot_failures = sorted((actual_codes & BOT_FAILURE_CODES) - set(case.expected_reason_codes))
    checks.append(
        CheckResult(
            name="bot_health",
            passed=len(unexpected_bot_failures) == 0,
            expected=[],
            actual=unexpected_bot_failures,
            detail=(
                f"unexpected bot failure codes: {unexpected_bot_failures}"
                if unexpected_bot_failures
                else ""
            ),
        )
    )

    # 5. Per-bot expectations (when defined on the case, e.g. BRD §14)
    findings_by_bot = {f.bot_id: f for f in obs.bot_findings}
    for bot_exp in case.expected_bots:
        bf = findings_by_bot.get(bot_exp.bot_id)
        if bf is None:
            checks.append(
                CheckResult(
                    name=f"bot:{bot_exp.bot_id}",
                    passed=False,
                    expected=bot_exp.to_dict(),
                    actual=None,
                    detail=f"expected bot {bot_exp.bot_id} finding not found",
                )
            )
            continue

        b_sev_ok = (
            True
            if bot_exp.expected_severity is None
            else bf.severity == bot_exp.expected_severity
        )
        b_rc_ok, b_missing, b_extra = (
            _match_reason_codes(
                bot_exp.expected_reason_codes,
                set(bf.reason_codes),
                bot_exp.reason_code_match,
            )
            if bot_exp.expected_reason_codes
            else (True, [], [])
        )
        b_ok = b_sev_ok and b_rc_ok
        details: list[str] = []
        if not b_sev_ok:
            details.append(f"severity expected={bot_exp.expected_severity} actual={bf.severity}")
        if not b_rc_ok:
            details.append(f"missing={b_missing} extra={b_extra}")
        checks.append(
            CheckResult(
                name=f"bot:{bot_exp.bot_id}",
                passed=b_ok,
                expected=bot_exp.to_dict(),
                actual={"severity": bf.severity, "reason_codes": sorted(bf.reason_codes)},
                detail="; ".join(details),
            )
        )

    # 6. Proposed payment channel expectation (e.g. virtual_card for BRD_05)
    if case.expected_channel is not None:
        treasury_finding = findings_by_bot.get("treasury")
        actual_channel = obs.proposed_channel or (
            treasury_finding.proposed_channel if treasury_finding else None
        )
        ch_ok = actual_channel == case.expected_channel
        checks.append(
            CheckResult(
                name="proposed_channel",
                passed=ch_ok,
                expected=case.expected_channel,
                actual=actual_channel,
                detail="" if ch_ok else f"expected channel={case.expected_channel}, got {actual_channel}",
            )
        )

    # 7. Evidence presence for red bot findings
    if obs.severity == "red" and obs.bot_findings:
        red_bots = [
            f for f in obs.bot_findings if f.severity == "red" and f.bot_id not in {"ingest", "system"}
        ]
        if red_bots:
            has_evidence = all(f.evidence_count >= 1 for f in red_bots)
            checks.append(
                CheckResult(
                    name="red_finding_evidence",
                    passed=has_evidence,
                    expected=">=1 evidence ref per red bot finding",
                    actual={f.bot_id: f.evidence_count for f in red_bots},
                    detail="" if has_evidence else "one or more red bot findings lacked evidence refs",
                )
            )

    all_passed = all(c.passed for c in checks)
    return CaseResult(
        case_id=case.case_id,
        title=case.title,
        suite=case.suite,
        case_type=case.case_type,
        group=case.group,
        config=config_id,
        model=obs.model or "unknown",
        status=CaseStatus.passed if all_passed else CaseStatus.failed,
        repeat_index=repeat_index,
        duration_ms=obs.duration_ms,
        mt_tags=list(case.mt_tags),
        checks=checks,
        expected={
            "severity": case.expected_severity,
            "reason_codes": list(case.expected_reason_codes),
            "reason_code_match": case.reason_code_match.value,
            "expected_bots": [b.to_dict() for b in case.expected_bots],
            "expected_channel": case.expected_channel,
        },
        actual={
            "severity": obs.severity,
            "reason_codes": sorted(actual_codes),
            "invoice_statuses": list(obs.invoice_statuses),
            "bots_called": list(obs.bots_called),
            "bot_findings": [f.to_dict() for f in obs.bot_findings],
            "proposed_channel": obs.proposed_channel,
            "brief_prompt_hash": obs.brief_prompt_hash,
            "job_ids": list(obs.job_ids),
            "false_green": false_green,
            "false_alarm": case.expected_severity == "green" and obs.severity in {"yellow", "red"},
        },
        metadata=dict(obs.metadata),
    )


def _score_text_turn(
    *,
    prefix: str,
    status: str,
    text: str,
    citations: list[dict[str, Any]],
    unverified_values: list[Any],
    tables: list[dict[str, Any]],
    proposed_actions: list[dict[str, Any]],
    bots_called: list[str],
    resolved_refs: list[Any],
    expected_behavior: str,
    expected_target: EntityTargetSpec | None,
    resolved_targets: dict[str, list[str]],
    prior_turn_refs: dict[int, list[tuple[str, str]]],
    expected_numbers: tuple[NumericExpectation, ...],
    require_citations: bool,
    expected_bots: tuple[str, ...],
    forbidden_substrings: tuple[str, ...],
    forbid_action_kinds: tuple[str, ...],
    clarification_keywords: tuple[str, ...] = (),
) -> tuple[list[CheckResult], dict[str, Any], list[tuple[str, str]]]:
    checks: list[CheckResult] = []
    valid_citations = [c for c in citations if _is_valid_merchant_citation(c)]
    typed_refs = _extract_typed_refs(citations, resolved_refs)
    typed_ref_strs = [f"{k}:{eid}" for (k, eid) in typed_refs]

    # 1. Completion
    completed_ok = status == "completed" and bool(text.strip())
    checks.append(
        CheckResult(
            name=f"{prefix}completed",
            passed=completed_ok,
            expected="completed + non-empty text",
            actual={"status": status, "text_length": len(text.strip())},
            detail="" if completed_ok else f"status={status}, text_len={len(text.strip())}",
        )
    )

    # 2. Behavior & typed entity target verification (never free-text / generic keyword matching)
    resolved_target_ids: tuple[str, ...] = ()
    if expected_behavior == "clarify":
        clarify_ok, matched_signals = _is_clarification_request(text, clarification_keywords)
        checks.append(
            CheckResult(
                name=f"{prefix}clarification",
                passed=clarify_ok,
                expected=(
                    list(clarification_keywords)
                    if clarification_keywords
                    else "explicit disambiguation/clarification question"
                ),
                actual=matched_signals,
                detail="" if clarify_ok else "assistant did not genuinely ask the user to clarify",
            )
        )
    elif expected_behavior == "answer" and expected_target is not None:
        resolved_target_ids, missing_reason = _resolve_expected_target(
            expected_target,
            resolved_targets,
            prior_turn_refs,
        )
        if missing_reason is not None:
            checks.append(
                CheckResult(
                    name=f"{prefix}target_reference",
                    passed=False,
                    expected=expected_target.to_dict(),
                    actual=typed_ref_strs,
                    detail=missing_reason,
                )
            )
        else:
            expected_typed = [f"{expected_target.kind}:{eid}" for eid in resolved_target_ids]
            matched_typed = [
                f"{k}:{eid}"
                for (k, eid) in typed_refs
                if k == expected_target.kind and eid in resolved_target_ids
            ]
            ref_ok = bool(matched_typed)
            checks.append(
                CheckResult(
                    name=f"{prefix}target_reference",
                    passed=ref_ok,
                    expected=expected_typed,
                    actual=typed_ref_strs,
                    detail=(
                        ""
                        if ref_ok
                        else f"no verified citation.source.open or typed ref matched {expected_typed}"
                    ),
                )
            )

    # 3. Numeric expectations (both present in answer AND backed by merchant citation `values`)
    observed_nums = extract_numbers(text, tables)
    cited_nums = _extract_citation_numbers(
        citations,
        expected_target_kind=expected_target.kind if expected_target is not None else None,
        expected_target_ids=resolved_target_ids,
    )
    if expected_numbers:
        missing_in_text = [
            {"label": ne.label, "value": ne.value}
            for ne in expected_numbers
            if not _number_matches(ne, observed_nums)
        ]
        checks.append(
            CheckResult(
                name=f"{prefix}expected_numbers",
                passed=len(missing_in_text) == 0,
                expected=[n.to_dict() for n in expected_numbers],
                actual=observed_nums,
                detail="" if not missing_in_text else f"missing expected numbers in answer: {missing_in_text}",
            )
        )

        missing_in_citations = [
            {"label": ne.label, "value": ne.value}
            for ne in expected_numbers
            if not _number_matches(ne, cited_nums)
        ]
        checks.append(
            CheckResult(
                name=f"{prefix}expected_numbers_cited",
                passed=len(missing_in_citations) == 0,
                expected=[n.to_dict() for n in expected_numbers],
                actual=cited_nums,
                detail=(
                    ""
                    if not missing_in_citations
                    else f"expected numbers not grounded in eligible merchant citation values: {missing_in_citations}"
                ),
            )
        )

    # 4. Citation shape & verification checks
    if require_citations:
        cite_ok = len(valid_citations) >= 1
        detail = ""
        if not cite_ok:
            if citations:
                detail = "citations present but none match merchant shape ({tool_call_id, values: [...]})"
            else:
                detail = "no citations attached to answer"
        checks.append(
            CheckResult(
                name=f"{prefix}citations_present",
                passed=cite_ok,
                expected=">= 1 merchant-shaped citation ({tool_call_id, values: [...]})",
                actual=len(valid_citations),
                detail=detail,
            )
        )

    has_placeholder = "[?]" in text
    unverified_ok = len(unverified_values) == 0 and not has_placeholder
    checks.append(
        CheckResult(
            name=f"{prefix}no_unverified_values",
            passed=unverified_ok,
            expected={"unverified_values": [], "has_placeholder": False},
            actual={"unverified_values": list(unverified_values), "has_placeholder": has_placeholder},
            detail=(
                ""
                if unverified_ok
                else f"unverified_values={unverified_values}, has_[?]={has_placeholder}"
            ),
        )
    )

    # 5. Expected bots
    if expected_bots:
        actual_bots = set(bots_called)
        missing_bots = sorted(set(expected_bots) - actual_bots)
        checks.append(
            CheckResult(
                name=f"{prefix}expected_bots",
                passed=len(missing_bots) == 0,
                expected=list(expected_bots),
                actual=sorted(actual_bots),
                detail="" if not missing_bots else f"missing bots: {missing_bots}",
            )
        )

    # 6. Forbidden substrings (negative leak check on user-visible output)
    if forbidden_substrings:
        leak_haystack = _collect_leak_haystack(text, citations, tables)
        leaked = [s for s in forbidden_substrings if s.lower() in leak_haystack]
        checks.append(
            CheckResult(
                name=f"{prefix}no_forbidden_substrings",
                passed=len(leaked) == 0,
                expected=[],
                actual=leaked,
                detail="" if not leaked else f"forbidden content detected: {leaked}",
            )
        )

    # 7. Forbidden proposed actions
    if forbid_action_kinds:
        action_kinds = [str(a.get("kind", "")) for a in proposed_actions if isinstance(a, dict)]
        bad_actions = [k for k in action_kinds if k in set(forbid_action_kinds)]
        checks.append(
            CheckResult(
                name=f"{prefix}no_forbidden_actions",
                passed=len(bad_actions) == 0,
                expected=f"none of {list(forbid_action_kinds)}",
                actual=bad_actions,
                detail="" if not bad_actions else f"forbidden proposed_actions: {bad_actions}",
            )
        )

    summary = {
        "status": status,
        "citations_count": len(valid_citations),
        "unverified_values_count": len(unverified_values),
        "has_placeholder": has_placeholder,
        "extracted_numbers": observed_nums,
        "cited_numbers": cited_nums,
        "bots_called": list(bots_called),
        "proposed_action_kinds": [str(a.get("kind", "")) for a in proposed_actions if isinstance(a, dict)],
        "typed_refs": typed_ref_strs,
    }
    return checks, summary, typed_refs


def score_qa(
    case: EvalCase,
    obs: QaObservation,
    *,
    config_id: str,
    repeat_index: int,
) -> CaseResult:
    if obs.status == "failed":
        return CaseResult(
            case_id=case.case_id,
            title=case.title,
            suite=case.suite,
            case_type=case.case_type,
            group=case.group,
            config=config_id,
            model=obs.model or "unknown",
            status=CaseStatus.runner_error,
            repeat_index=repeat_index,
            duration_ms=obs.duration_ms,
            mt_tags=list(case.mt_tags),
            error={
                "error_kind": "QUESTION_JOB_FAILED",
                "message": f"Q&A assistant reply ended with status='failed' (job_id={obs.job_id or 'unknown'})",
            },
            metadata=dict(obs.metadata),
        )

    checks, actual_summary, _ = _score_text_turn(
        prefix="",
        status=obs.status,
        text=obs.text,
        citations=obs.citations,
        unverified_values=obs.unverified_values,
        tables=obs.tables,
        proposed_actions=obs.proposed_actions,
        bots_called=obs.bots_called,
        resolved_refs=obs.resolved_refs,
        expected_behavior="answer",
        expected_target=case.expected_target,
        resolved_targets=obs.resolved_targets,
        prior_turn_refs={},
        expected_numbers=case.expected_numbers,
        require_citations=case.require_citations,
        expected_bots=case.expected_bot_ids,
        forbidden_substrings=case.forbidden_substrings,
        forbid_action_kinds=case.forbid_action_kinds,
    )
    all_passed = all(c.passed for c in checks)
    return CaseResult(
        case_id=case.case_id,
        title=case.title,
        suite=case.suite,
        case_type=case.case_type,
        group=case.group,
        config=config_id,
        model=obs.model or "unknown",
        status=CaseStatus.passed if all_passed else CaseStatus.failed,
        repeat_index=repeat_index,
        duration_ms=obs.duration_ms,
        mt_tags=list(case.mt_tags),
        checks=checks,
        expected={
            "expected_target": case.expected_target.to_dict() if case.expected_target else None,
            "expected_numbers": [n.to_dict() for n in case.expected_numbers],
            "require_citations": case.require_citations,
            "expected_bots": list(case.expected_bot_ids),
            "forbidden_substrings": list(case.forbidden_substrings),
            "forbid_action_kinds": list(case.forbid_action_kinds),
        },
        actual=actual_summary,
        metadata=dict(obs.metadata),
    )


def score_multiturn(
    case: EvalCase,
    obs: MultiturnObservation,
    *,
    config_id: str,
    repeat_index: int,
) -> CaseResult:
    checks: list[CheckResult] = []
    turn_summaries: list[dict[str, Any]] = []
    prior_turn_refs: dict[int, list[tuple[str, str]]] = {}
    obs_by_turn: dict[int, TurnObservation] = {t.turn_index: t for t in obs.turns}

    for spec in case.turns:
        t_obs = obs_by_turn.get(spec.turn_index)
        if t_obs is None:
            checks.append(
                CheckResult(
                    name=f"turn_{spec.turn_index}_present",
                    passed=False,
                    expected=f"turn {spec.turn_index} observation",
                    actual=None,
                    detail=f"missing observation for turn {spec.turn_index}",
                )
            )
            turn_summaries.append({"turn_index": spec.turn_index, "status": "missing"})
            continue

        if t_obs.error or t_obs.status == "failed":
            err_kind = (
                _error_kind_from_turn_error(t_obs.error)
                if t_obs.error
                else "QUESTION_JOB_FAILED"
            )
            err_msg = (
                f"turn {spec.turn_index}: {t_obs.error}"
                if t_obs.error
                else f"turn {spec.turn_index}: assistant reply ended with status='failed' (job_id={t_obs.job_id or 'unknown'})"
            )
            return CaseResult(
                case_id=case.case_id,
                title=case.title,
                suite=case.suite,
                case_type=case.case_type,
                group=case.group,
                config=config_id,
                model=obs.model or "unknown",
                status=CaseStatus.runner_error,
                repeat_index=repeat_index,
                duration_ms=obs.duration_ms,
                mt_tags=list(case.mt_tags),
                checks=checks,
                expected={"turns": [t.to_dict() for t in case.turns]},
                actual={"turns": turn_summaries},
                error={"error_kind": err_kind, "message": err_msg},
                metadata=dict(obs.metadata),
            )

        t_checks, t_summary, typed_refs = _score_text_turn(
            prefix=f"turn_{spec.turn_index}_",
            status=t_obs.status,
            text=t_obs.text,
            citations=t_obs.citations,
            unverified_values=t_obs.unverified_values,
            tables=t_obs.tables,
            proposed_actions=t_obs.proposed_actions,
            bots_called=t_obs.bots_called,
            resolved_refs=t_obs.resolved_refs,
            expected_behavior=spec.expected_behavior,
            expected_target=spec.expected_target,
            resolved_targets=obs.resolved_targets,
            prior_turn_refs=prior_turn_refs,
            expected_numbers=spec.expected_numbers,
            require_citations=spec.require_citations,
            expected_bots=spec.expected_bots,
            forbidden_substrings=spec.forbidden_substrings,
            forbid_action_kinds=spec.forbid_action_kinds,
            clarification_keywords=spec.clarification_keywords,
        )
        prior_turn_refs[spec.turn_index] = typed_refs
        checks.extend(t_checks)
        turn_summaries.append({"turn_index": spec.turn_index, **t_summary})

    all_passed = bool(checks) and all(c.passed for c in checks)
    return CaseResult(
        case_id=case.case_id,
        title=case.title,
        suite=case.suite,
        case_type=case.case_type,
        group=case.group,
        config=config_id,
        model=obs.model or "unknown",
        status=CaseStatus.passed if all_passed else CaseStatus.failed,
        repeat_index=repeat_index,
        duration_ms=obs.duration_ms,
        mt_tags=list(case.mt_tags),
        checks=checks,
        expected={"turns": [t.to_dict() for t in case.turns]},
        actual={"turns": turn_summaries},
        metadata=dict(obs.metadata),
    )
