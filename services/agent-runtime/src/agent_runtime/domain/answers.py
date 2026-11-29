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
    citations = _valid_items(parsed.citations, AnswerCitationInput)
    completed, uncited = complete_citations(parsed.text, citations, sources)
    # label is required by the contract but core replaces it with its own text per kind
    actions = _valid_items([{**a, "label": a.get("kind")} for a in parsed.proposed_actions], ProposedAction)
    submission = AnswerSubmission(
        text=parsed.text,
        citations=completed,
        tables=_valid_items(parsed.tables or [], AnswerTableInput) or None,
        proposed_actions=actions,
    )
    return FinalAnswer(submission=submission, stream_text=_mask(parsed.text, uncited))


def complete_citations(
    text: str, citations: list[AnswerCitationInput], sources: CitationSources
) -> tuple[list[AnswerCitationInput], set[str]]:
    """Keep the model's citations and cite every other digit token found in a source; return the rest."""
    values: dict[str, list[str]] = {c.tool_call_id: list(c.values) for c in citations}
    uncited: set[str] = set()
    for token in digit_tokens(text):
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
        elif leaf == core:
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


def _mask(text: str, uncited: set[str]) -> str:
    def replace(match: re.Match[str]) -> str:
        word = match.group(0)
        inner = _trim(word)
        if not inner or _core(inner) not in uncited:
            return word
        start = word.index(inner)
        return word[:start] + UNCITED_PLACEHOLDER + word[start + len(inner) :]

    return _WORD.sub(replace, text)


def _trim(word: str) -> str:
    return word.lstrip(".,:/").rstrip(".,:/-")


def _core(token: str) -> str:
    match = _NUMBER_WITH_UNIT.fullmatch(token)
    return match.group(1) if match else token


def _same_value(left: str, right: str) -> bool:
    left_number, right_number = parse_number(_core(left)), parse_number(_core(right))
    if left_number is not None and right_number is not None:
        return left_number == right_number
    return _core(left) == _core(right)


def _fact_text(value: str | float) -> str:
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
