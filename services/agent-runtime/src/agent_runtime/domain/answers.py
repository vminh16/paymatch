"""Question answers: output schemas, citation completion and the partial answer (agent-runtime.md §4 #6, #7).

Core replaces every digit-bearing token of the answer that does not match a verified citation with "[?]"
(merchant-api.md §3a). The model is asked to cite, but code does not trust it to be complete: every such
token is looked up in the trusted tool outputs this attempt already received and cited from there.
Matching mirrors core's rules (services/core/.../conversation_answer.py); core still checks everything.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from paymatch_contracts.internal import (
    AnswerCitationInput,
    AnswerSubmission,
    AnswerTableInput,
    BotAnswerFactInput,
    FactKey,
    Kind2 as ProposedActionKind,
    ProposedAction,
    ReasonCode,
)
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .safety import BOT_OWNED_REASON_CODES, parse_json_object

UNCITED_PLACEHOLDER = "[?]"
_TCL_PATTERN = AnswerCitationInput.model_json_schema()["properties"]["tool_call_id"]["pattern"]

# Same tokenisation as core: a "word" of letters, digits and . , % : / -, trimmed of edge punctuation.
_WORD = re.compile(r"[\w.,%:/-]+")
_NUMBER_WITH_UNIT = re.compile(r"(-?\d+(?:[.,]\d+)*)(?:đ|%|vnd|vnđ)?", re.IGNORECASE)
_PLAIN_DECIMAL = re.compile(r"-?\d+(?:\.\d+)?")
_DOT_GROUPED = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?")
_COMMA_GROUPED = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?")
_COMMA_DECIMAL = re.compile(r"\d+,\d+")

# Sources the supervisor received: tool_call_id -> trusted tool output (or the verified fact values of a bot).
type CitationSources = Mapping[str, Any]


class BotAnswerOutput(BaseModel):
    """What a specialist bot returns in a question job, before core verifies each fact."""

    model_config = ConfigDict(extra="forbid")

    facts: list[BotAnswerFactInput] = Field(default_factory=list)
    reason_codes: list[ReasonCode] = Field(default_factory=list)


class _SupervisorAnswerOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    text: str
    citations: list[dict[str, Any]] = Field(default_factory=list)
    tables: list[dict[str, Any]] | None = None
    proposed_actions: list[dict[str, Any]] = Field(default_factory=list)


@dataclass(frozen=True)
class FinalAnswer:
    submission: AnswerSubmission
    stream_text: str  # text for answer.delta: tokens code could not cite are already "[?]"


def bot_answer_json_schema(bot_id: str) -> dict[str, Any]:
    """Strict response_format for a bot in a question job: structured facts only, no free text."""
    owned = BOT_OWNED_REASON_CODES.get(bot_id)
    codes = sorted(c.value for c in (owned if owned is not None else ReasonCode))
    fact = {
        "type": "object",
        "additionalProperties": False,
        "required": ["key", "value", "tool_call_id"],
        "properties": {
            "key": {"type": "string", "enum": [k.value for k in FactKey]},
            "value": {"type": ["string", "number"]},
            "tool_call_id": {"type": "string", "pattern": _TCL_PATTERN},
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["facts", "reason_codes"],
        "properties": {
            "facts": {"type": "array", "items": fact},
            "reason_codes": {"type": "array", "items": {"type": "string", "enum": codes}},
        },
    }


def supervisor_answer_json_schema() -> dict[str, Any]:
    """Strict response_format for chief-accountant's answer (AnswerSubmission minus code-made labels)."""
    citation = {
        "type": "object",
        "additionalProperties": False,
        "required": ["tool_call_id", "values"],
        "properties": {
            "tool_call_id": {"type": "string", "pattern": _TCL_PATTERN},
            "values": {"type": "array", "items": {"type": "string"}},
        },
    }
    table = {
        "type": "object",
        "additionalProperties": False,
        "required": ["title", "columns", "rows", "tool_call_id"],
        "properties": {
            "title": {"type": ["string", "null"]},
            "columns": {"type": "array", "items": {"type": "string"}},
            "rows": {"type": "array", "items": {"type": "array", "items": {"type": ["string", "number"]}}},
            "tool_call_id": {"type": "string", "pattern": _TCL_PATTERN},
        },
    }
    action = {
        "type": "object",
        "additionalProperties": False,
        "required": ["kind", "target_ids"],
        "properties": {
            "kind": {"type": "string", "enum": [k.value for k in ProposedActionKind]},
            "target_ids": {"type": "array", "items": {"type": "string"}},
        },
    }
    props = {
        "text": {"type": "string"},
        "citations": {"type": "array", "items": citation},
        "tables": {"type": "array", "items": table},
        "proposed_actions": {"type": "array", "items": action},
    }
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


def parse_bot_answer_output(raw_text: str) -> BotAnswerOutput:
    return BotAnswerOutput.model_validate(parse_json_object(raw_text))


def finalize_answer(raw_text: str, sources: CitationSources) -> FinalAnswer:
    """Turn the model's final message into an AnswerSubmission with complete citations.

    Invalid JSON keeps the raw message as the text (it is shown as untrusted and core scrubs it);
    an invalid citation, table or action is dropped on its own instead of losing the whole answer.
    """
    try:
        parsed = _SupervisorAnswerOutput.model_validate(parse_json_object(raw_text))
    except (ValueError, ValidationError):
        parsed = _SupervisorAnswerOutput(text=raw_text.strip())
    for output in sources.values():
        if isinstance(output, dict) and output.get("comparable_count") == 0 and output.get("sku") is None and "series" in output:
            lines = ["Chưa đủ lịch sử để so sánh với tháng trước.",
                     f"Có {output['with_history_count']} trên {output['series_count']} mặt hàng có dữ liệu giá."]
            if output["with_history_count"] and not any(item.get("above_contract") for item in output["series"]):
                lines.append("Trong các mặt hàng có dữ liệu, không có mặt hàng vượt hợp đồng.")
            lines.extend(
                f"- {item['item_name']} ({item['vendor_name']}): vượt hợp đồng {item['latest_vs_contract_pct']}%."
                for item in output["series"] if item.get("above_contract")
            )
            parsed.text = "\n".join(lines)
            parsed.tables = []
        if (isinstance(output, dict) and output.get("pending_approval_count") == 0
                and output.get("blocked_count", 0) > 0
                and "pending_approval_summary" in output and "blocked_summary" in output):
            # Relabel wrong claims without discarding correct facts in the same sentence.
            original_text = parsed.text
            parts = re.split(r"((?<=[.!?])\s+|[;\n]+|,\s+(?!\d))", parsed.text)
            parsed.text = "".join(
                re.sub(
                    r"khoản (?:đang chờ|chờ duyệt|chờ)|đang chờ|chờ duyệt",
                    lambda m: "khoản bị chặn" if m[0].lower().startswith("khoản") else "bị chặn",
                    part, flags=re.I,
                )
                if index % 2 == 0 and _blocked_waiting_claim(part, output["blocked_total_vnd"]) else part
                for index, part in enumerate(parts)
            )
            if parsed.text != original_text and "số dư" in raw_text.lower():
                for source in sources.values():
                    if isinstance(source, dict) and isinstance(source.get("balance_vnd"), int):
                        balance = source["balance_vnd"]
                        if not any(parse_number(token) == balance for token in digit_tokens(parsed.text)):
                            parsed.text += "\nSố dư ví: " + format(balance, ",").replace(",", ".") + "đ."
            if ((parsed.text != original_text or re.search(r"đang chờ|chờ duyệt|khoản chờ", parsed.text, re.I))
                    and not re.search(r"không phải (?:là )?khoản (?:chờ duyệt|đang chờ)", parsed.text, re.I)):
                if not re.search(r"không có khoản (?:chờ duyệt|đang chờ)", parsed.text, re.I):
                    parsed.text += "\nKhông có khoản chờ duyệt để so sánh với số dư."
                parsed.text += "\nKhoản bị chặn không phải khoản chờ duyệt."
            queue_sources = {tid for tid, source in sources.items() if source is output}
            parsed.tables = [t for t in parsed.tables or [] if not (
                isinstance(t, dict) and t.get("tool_call_id") in queue_sources
                and _blocked_waiting_claim(json.dumps(t, ensure_ascii=False), output["blocked_total_vnd"])
            )]
        # Blocking 6: never present a partial pending total as complete when invoices lack an amount.
        missing_pending = 0
        if isinstance(output, dict):
            if isinstance(output.get("pending_approval_missing_amount_count"), int):
                missing_pending = output["pending_approval_missing_amount_count"]
            elif isinstance(output.get("missing_amount_counts"), dict) and isinstance(
                output["missing_amount_counts"].get("awaiting_approval"), int
            ):
                missing_pending = output["missing_amount_counts"]["awaiting_approval"]
        if missing_pending > 0 and not re.search(
            r"chưa có số tiền|thiếu số tiền|chưa đủ số tiền|chưa có tổng đầy đủ|chưa nhập số tiền",
            parsed.text,
            re.I,
        ):
            parsed.text = (
                parsed.text.rstrip()
                + f"\nLưu ý: có {missing_pending} hóa đơn chờ duyệt chưa có số tiền nên chưa có tổng đầy đủ."
            )

    parsed.text = format_answer_dates(parsed.text)
    tables = _valid_items(parsed.tables or [], AnswerTableInput)
    for table in tables:
        table.title = format_answer_dates(table.title) if table.title is not None else None
        table.columns = [format_answer_dates(column) for column in table.columns]
        table.rows = [[format_answer_dates(cell) if isinstance(cell, str) else cell for cell in row] for row in table.rows]
    citations = _valid_items(parsed.citations, AnswerCitationInput)
    completed, uncited = complete_citations(parsed.text, citations, sources)
    # label is required by the contract but core replaces it with its own text per kind
    actions = _valid_items([{**a, "label": a.get("kind")} for a in parsed.proposed_actions], ProposedAction)
    submission = AnswerSubmission(
        text=parsed.text,
        citations=completed,
        tables=tables or None,
        proposed_actions=actions,
    )
    return FinalAnswer(submission=submission, stream_text=_mask(parsed.text, uncited, [v for c in completed for v in c.values if value_in_output(sources.get(c.tool_call_id), v)]))


def _blocked_waiting_claim(text: str, blocked_total: int | None) -> bool:
    if blocked_total is None:
        return False
    positive_claim = re.sub(r"(?:không phải|không có) (?:là )?(?:khoản )?(?:đang chờ|chờ duyệt)", "", text, flags=re.I)
    return bool(re.search(r"(?:đang chờ|chờ duyệt|khoản chờ)", positive_claim, re.I)) and any(
        parse_number(token) == blocked_total for token in digit_tokens(text)
    )


def complete_citations(
    text: str, citations: list[AnswerCitationInput], sources: CitationSources
) -> tuple[list[AnswerCitationInput], set[str]]:
    """Keep the model's citations and cite every other digit token found in a source; return the rest."""
    values: dict[str, list[str]] = {c.tool_call_id: [part for value in c.values for part in citation_values(value)] for c in citations}
    uncited: set[str] = set()
    names = {leaf: tid for tid, output in sources.items() for leaf in _trusted_leaves(output)
             if isinstance(leaf, str) and " " in leaf and any(c.isalpha() for c in leaf)
             and any(c.isdigit() for c in leaf)
             and re.search(r"(?<!\w)" + re.escape(leaf) + r"(?!\w)", text)}
    for name, tid in names.items():
        if name not in values.setdefault(tid, []):
            values[tid].append(name)
    numeric_text = text
    for name in sorted(names, key=len, reverse=True):
        numeric_text = re.sub(r"(?<!\w)" + re.escape(name) + r"(?!\w)", " ", numeric_text)
    for token in digit_tokens(numeric_text):
        if _is_cited(token, values, sources):
            continue
        source_id = next((tid for tid, output in sources.items() if value_in_output(output, token)), None)
        if source_id is None:
            uncited.add(token)
        else:
            values.setdefault(source_id, []).append(token)
    return [AnswerCitationInput(tool_call_id=tid, values=vals) for tid, vals in values.items() if vals], uncited


def build_partial_answer(sources: CitationSources, facts: list[BotAnswerFactInput]) -> FinalAnswer:
    """Budget ran out before the model answered: say so and list the verified bot facts, cited."""
    lines = ["Câu trả lời chưa đầy đủ: đã hết thời gian hoặc số bước cho phép trước khi tổng hợp xong."]
    if facts:
        lines.append("Dữ kiện đã kiểm:")
        lines.extend(f"- {fact.key.value}: {_fact_text(fact.value)}" for fact in facts)
    return finalize_answer(json.dumps({"text": "\n".join(lines)}, ensure_ascii=False), sources)


def digit_tokens(text: str) -> Iterator[str]:
    """Digit-bearing tokens exactly as core sees them (number cores without unit suffix)."""
    for match in _WORD.finditer(text):
        inner = _trim(match.group(0))
        if any(ch.isdigit() for ch in inner):
            yield _core(inner)


def value_in_output(output: Any, value: str) -> bool:
    """True when value appears in the trusted part of output (numbers compared by value)."""
    core = _core(value.strip())
    number = parse_number(core)
    for leaf in _trusted_leaves(output):
        if number is not None:
            if _leaf_number(leaf) == number:
                return True
        elif leaf == core or (_calendar_value(core) is not None and _calendar_value(core) == _calendar_value(leaf)):
            return True
    return False


def parse_number(token: str) -> Decimal | None:
    """Read 125.400.000 / 125,400,000 / 12,5 / 12.5 as a number; None when the token is not one."""
    negative = token.startswith("-")
    body = token[1:] if negative else token
    if _DOT_GROUPED.fullmatch(body):
        canonical = body.replace(".", "").replace(",", ".")
    elif _COMMA_GROUPED.fullmatch(body):
        canonical = body.replace(",", "")
    elif _COMMA_DECIMAL.fullmatch(body):
        canonical = body.replace(",", ".")
    elif _PLAIN_DECIMAL.fullmatch(body):
        canonical = body
    else:
        return None
    return -Decimal(canonical) if negative else Decimal(canonical)


def _is_cited(token: str, values: dict[str, list[str]], sources: CitationSources) -> bool:
    return any(
        tid in sources and _same_value(token, value) and value_in_output(sources[tid], value)
        for tid, vals in values.items()
        for value in vals
    )


def _valid_items[M: BaseModel](items: list[Any], model: type[M]) -> list[M]:
    valid: list[M] = []
    for item in items:
        try:
            valid.append(model.model_validate(item))
        except ValidationError:
            continue
    return valid


def _mask(text: str, uncited: set[str], protected: list[str] | None = None) -> str:
    names = {value for value in (protected or []) if " " in value and any(c.isalpha() for c in value)}
    pattern = re.compile("|".join(r"(?<!\w)" + re.escape(v) + r"(?!\w)" for v in sorted(names, key=len, reverse=True)) + "|" + _WORD.pattern) if names else _WORD
    def replace(match: re.Match[str]) -> str:
        word = match.group(0)
        if word in names:
            return word
        inner = _trim(word)
        if not inner or _core(inner) not in uncited:
            return word
        start = word.index(inner)
        return word[:start] + UNCITED_PLACEHOLDER + word[start + len(inner) :]

    return pattern.sub(replace, text)


def _trim(word: str) -> str:
    return word.lstrip(".,:/").rstrip(".,:/-")


def _core(token: str) -> str:
    match = _NUMBER_WITH_UNIT.fullmatch(token)
    return match.group(1) if match else token


def _same_value(left: str, right: str) -> bool:
    left_number, right_number = parse_number(_core(left)), parse_number(_core(right))
    if left_number is not None and right_number is not None:
        return left_number == right_number
    return (_core(left) == _core(right) or
            (_calendar_value(left) is not None and _calendar_value(left) == _calendar_value(right)))


def _fact_text(value: str | int | float) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _leaf_number(leaf: Any) -> Decimal | None:
    if isinstance(leaf, bool):
        return None
    if isinstance(leaf, (int, float)):
        return Decimal(str(leaf))
    if isinstance(leaf, str) and _PLAIN_DECIMAL.fullmatch(leaf):
        return Decimal(leaf)
    return None


def _trusted_leaves(obj: Any) -> Iterator[Any]:
    if isinstance(obj, dict):
        if obj.get("provenance") == "untrusted":
            return
        for key, value in obj.items():
            if key != "untrusted":
                yield from _trusted_leaves(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from _trusted_leaves(value)
    else:
        yield obj


def _calendar_value(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})", value):
        try:
            return datetime.fromisoformat(value).date().isoformat()
        except ValueError:
            return None
    for pattern, fmt, output in (
        (r"\d{4}-\d{2}-\d{2}", "%Y-%m-%d", "%Y-%m-%d"),
        (r"\d{2}/\d{2}/\d{4}", "%d/%m/%Y", "%Y-%m-%d"),
        (r"\d{4}-\d{2}", "%Y-%m", "%Y-%m"),
        (r"\d{2}/\d{4}", "%m/%Y", "%Y-%m"),
    ):
        if re.fullmatch(pattern, value):
            try:
                return datetime.strptime(value, fmt).strftime(output)
            except ValueError:
                return None
    return None


def format_answer_dates(text: str) -> str:
    def period(match: re.Match[str]) -> str:
        start, end = match[1], match[2]
        if _calendar_value(start) is None or _calendar_value(end) is None:
            return match[0]
        return f"{start} đến {end}"

    day = r"(?:\d{4}-\d{2}(?:-\d{2})?|(?:\d{2}/)?\d{2}/\d{4})"
    text = re.sub(rf"(?<![\w/-])({day})\s*[-–—]\s*({day})(?![\w/-])", period, text)
    def display(match: re.Match[str]) -> str:
        value = match[0]
        canonical = _calendar_value(value)
        if canonical is None:
            return value
        parts = canonical.split("-")
        return "/".join(reversed(parts))
    return re.sub(
        r"(?<![\w/-])\d{4}-\d{2}(?:-\d{2}(?:T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2}))?)?(?![\w/-])",
        display, text,
    )


def citation_values(value: str) -> list[str]:
    """Verify a calendar range by its two independently sourced endpoints."""
    parts = format_answer_dates(value).split(" đến ")
    return parts if len(parts) == 2 and all(_calendar_value(p) is not None for p in parts) else [value]
