"""Verify an assistant answer before it is shown: numbers must trace to cited tool_call output.

merchant-api.md §3a: "Con số nào không trỏ được tới tool_call bị core gỡ và đánh dấu unverified".
A digit-bearing token in the text is kept only when it equals a citation value that was itself found
in the trusted part of the cited tool_call output; table cells are checked against the table's tool_call.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

UNVERIFIED_PLACEHOLDER = "[?]"

_WORD = re.compile(r"[\w.,%:/-]+")
_NUMBER_WITH_UNIT = re.compile(r"(-?\d+(?:[.,]\d+)*)(?:đ|%|vnd|vnđ)?", re.IGNORECASE)
_PLAIN_DECIMAL = re.compile(r"-?\d+(?:\.\d+)?")
_DOT_GROUPED = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?")
_COMMA_GROUPED = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?")
_COMMA_DECIMAL = re.compile(r"\d+,\d+")

# kind -> (target id prefix or None, exact target count or None for 1+, roles that can use the button)
_ACTION_RULES: dict[str, tuple[str | None, int | None, frozenset[str]]] = {
    "open_invoice": ("inv", 1, frozenset({"owner", "accountant", "store_manager"})),
    "reinvestigate_invoice": ("inv", 1, frozenset({"owner", "accountant"})),
    "preview_bulk_approval": ("inv", None, frozenset({"owner"})),
    "open_approval_queue": (None, 0, frozenset({"owner", "accountant"})),
    "open_blocked_list": (None, 0, frozenset({"owner", "accountant"})),
    "open_vendor": ("ven", 1, frozenset({"owner", "accountant"})),
    "open_account_change": ("ven", 1, frozenset({"owner", "accountant"})),
}
_ACTION_LABELS: dict[str, str] = {
    "open_invoice": "Mở hóa đơn",
    "reinvestigate_invoice": "Điều tra lại hóa đơn",
    "preview_bulk_approval": "Xem trước duyệt hàng loạt",
    "open_approval_queue": "Mở hàng chờ duyệt",
    "open_blocked_list": "Mở danh sách bị chặn",
    "open_vendor": "Mở nhà cung cấp",
    "open_account_change": "Mở yêu cầu đổi tài khoản",
}
_ID_PATTERN = r"_[0-9A-HJKMNP-TV-Z]{26}"


@dataclass(frozen=True)
class VerifiedAnswer:
    text: str
    citations: list[dict[str, Any]]
    unverified_values: list[str]
    tables: list[dict[str, Any]]


def parse_number(token: str) -> Decimal | None:
    """Read a number written as 125.400.000 / 125,400,000 / 12,5 / 12.5; None when not a plain number."""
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


def value_in_output(output: Any, value: str) -> bool:
    """True when value appears in the trusted part of a tool output (numbers compared by value)."""
    core = _core(value.strip())
    number = parse_number(core)
    for leaf in _trusted_leaves(output):
        if number is not None:
            if _leaf_number(leaf) == number:
                return True
        elif leaf == core or (_calendar_value(core) is not None and _calendar_value(core) == _calendar_value(leaf)):
            return True
    return False


def verify_answer(answer: dict[str, Any], tool_outputs: dict[str, Any]) -> VerifiedAnswer:
    """tool_outputs: tool_call_id -> output for tool_calls of this job and attempt only."""
    unverified: list[str] = []
    citations: list[dict[str, Any]] = []
    verified_values: list[str] = []
    for citation in answer.get("citations") or []:
        output = tool_outputs.get(citation["tool_call_id"])
        kept = []
        for value in (part for value in citation["values"] for part in citation_values(value)):
            if citation["tool_call_id"] in tool_outputs and value_in_output(output, value):
                kept.append(value)
        if kept:
            citations.append({"tool_call_id": citation["tool_call_id"], "values": kept})
            verified_values.extend(kept)

    text = _scrub(
        answer.get("text") or "",
        lambda token: any(_same_value(token, value) for value in verified_values),
        unverified,
        protected=verified_values,
        context=lambda formatted: _contextual_numbers(formatted, verified_values),
    )
    tables = [
        _verify_table(table, tool_outputs[table["tool_call_id"]], unverified)
        for table in answer.get("tables") or []
        if table["tool_call_id"] in tool_outputs
    ]
    return VerifiedAnswer(text=text, citations=citations, unverified_values=unverified, tables=tables)


def proposed_action_shape_ok(kind: str, target_ids: list[str], role: str) -> bool:
    """Kind is known, targets have the right id type and count, and the asker's role can use the button."""
    rule = _ACTION_RULES.get(kind)
    if rule is None:
        return False
    prefix, count, roles = rule
    if role not in roles:
        return False
    if count is not None and len(target_ids) != count:
        return False
    if count is None and not target_ids:
        return False
    return prefix is None or all(re.fullmatch(prefix + _ID_PATTERN, t) for t in target_ids)


def proposed_action_target_kind(kind: str) -> str | None:
    """'inv', 'ven' or None: which table the code must check the targets against."""
    return _ACTION_RULES[kind][0]


def proposed_action_label(kind: str) -> str:
    return _ACTION_LABELS[kind]


def _verify_table(table: dict[str, Any], output: Any, unverified: list[str]) -> dict[str, Any]:
    def in_output(token: str) -> bool:
        return value_in_output(output, token)

    protected = [leaf for leaf in _trusted_leaves(output) if isinstance(leaf, str)]
    title = table.get("title")
    return {
        "title": None if title is None else _scrub(title, in_output, unverified, protected=protected),
        "columns": [_scrub(column, in_output, unverified, protected=protected) for column in table["columns"]],
        "rows": [[_verify_cell(cell, output, unverified) for cell in row] for row in table["rows"]],
        "tool_call_id": table["tool_call_id"],
    }


def _verify_cell(cell: Any, output: Any, unverified: list[str]) -> Any:
    if isinstance(cell, str):
        return _scrub(cell, lambda token: value_in_output(output, token), unverified,
                      protected=[leaf for leaf in _trusted_leaves(output) if isinstance(leaf, str)])
    if isinstance(cell, float) and cell.is_integer():
        cell = int(cell)
    number = Decimal(str(cell))
    if any(_leaf_number(leaf) == number for leaf in _trusted_leaves(output)):
        return cell
    _add_unverified(unverified, str(cell))
    return UNVERIFIED_PLACEHOLDER


def _scrub(text: str, is_verified: Callable[[str], bool], unverified: list[str], *, protected: list[str] | None = None,
           context: Callable[[str], set[int]] | None = None) -> str:
    text = format_answer_dates(text)
    allowed_at = context(text) if context else set()
    names = {value for value in (protected or []) if " " in value and any(c.isalpha() for c in value)}
    pattern = re.compile("|".join(r"(?<!\w)" + re.escape(v) + r"(?!\w)" for v in sorted(names, key=len, reverse=True)) + "|" + _WORD.pattern) if names else _WORD
    def replace(match: re.Match[str]) -> str:
        word = match.group(0)
        if word in names:
            return word
        lead = len(word) - len(word.lstrip(".,:/"))
        trail = len(word) - len(word.rstrip(".,:/-"))
        inner = word[lead : len(word) - trail]
        if not any(ch.isdigit() for ch in inner):
            return word
        core = _core(inner)
        if is_verified(core) or match.start() + lead in allowed_at:
            return word
        _add_unverified(unverified, core)
        return word[:lead] + UNVERIFIED_PLACEHOLDER + word[len(word) - trail :]

    return pattern.sub(replace, text)


def _core(token: str) -> str:
    match = _NUMBER_WITH_UNIT.fullmatch(token)
    return match.group(1) if match else token


def _same_value(left: str, right: str) -> bool:
    left_number, right_number = parse_number(_core(left)), parse_number(_core(right))
    if left_number is not None and right_number is not None:
        return left_number == right_number
    return (_core(left) == _core(right) or
            (_calendar_value(left) is not None and _calendar_value(left) == _calendar_value(right)))


def _add_unverified(unverified: list[str], value: str) -> None:
    if not any(_same_value(value, existing) for existing in unverified):
        unverified.append(value)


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


_MONTH_WORD = re.compile(r"(?i)\btháng\s+(\d{1,2})\b(?![/.\-]\d)")
_COUNT_THEN_LIST = re.compile(r"(?i)\b(\d{1,3})\s+(?:mặt hàng|hóa đơn|khoản|nhà cung cấp|ncc|quán|sản phẩm|giao dịch)\b[^\n]*:\s*\n((?:[ \t]*[-•*][^\n]*\n?)+)")
_PERCENT = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")
_SENTENCE = re.compile(r"(?:[^.!?\n]|[.,](?=\d))+")  # a dot or comma between digits stays inside the number


def _contextual_numbers(text: str, verified: list[str]) -> set[int]:
    """Start offsets of numbers code can justify from the answer itself plus cited values (T15 #10):
    a month that equals the month of a cited period/date, a count that equals the number of list lines
    right below it, and a percentage that equals the relative difference of two cited amounts in the same
    sentence. Amounts are never authorised here."""
    allowed: set[int] = set()
    months = {int(c[5:7]) for c in (_calendar_value(v) for v in verified) if c and len(c) >= 7}
    for m in _MONTH_WORD.finditer(text):
        if int(m.group(1)) in months:
            allowed.add(m.start(1))
    for m in _COUNT_THEN_LIST.finditer(text):
        lines = [line for line in m.group(2).splitlines() if line.strip()]
        if int(m.group(1)) == len(lines):
            allowed.add(m.start(1))
    cited = [n for n in (parse_number(_core(v)) for v in verified) if n is not None and n != 0]
    for sentence in _SENTENCE.finditer(text):
        body = sentence.group(0)
        present = [n for n in cited if any(_same_value(w.strip(".,:;"), str(n)) for w in _WORD.findall(body))]
        for m in _PERCENT.finditer(body):
            pct = Decimal(m.group(1).replace(",", "."))
            for a in present:
                for b in present:
                    if a != b and abs(abs(a - b) / b * 100 - pct) < Decimal("0.5"):
                        allowed.add(sentence.start() + m.start(1))
    return allowed
