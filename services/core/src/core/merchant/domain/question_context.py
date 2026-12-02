"""Ordered references from typed tool outputs and deterministic follow-up resolution."""

import re
import unicodedata
from typing import Any

from core.merchant.domain.conversation_answer import value_in_output


CLARIFY_QUESTION = "Bạn đang hỏi về hóa đơn hay đơn nhập hàng nào? Hãy chọn chứng từ hoặc cho mình số chứng từ."
DOCUMENT_ID = re.compile(r"\b(inv|po)_([0-9A-HJKMNP-TV-Z]{26})\b", re.IGNORECASE | re.ASCII)
_INVOICE_REF = re.compile(r"\b(?:hóa đơn|hoá đơn|phiếu)\s+(?:đó|này|ấy|vừa rồi)\b")
_ORDER_REF = re.compile(r"(?<!hóa )(?<!hoá )\bđơn(?: nhập hàng)?\s+(?:đó|này|ấy|vừa rồi)\b")
_FIRST_REF = re.compile(r"\b(?:cái|mục|hóa đơn|hoá đơn|đơn|đơn nhập hàng)\s+(?:đầu tiên|thứ nhất)\b")
_FOLLOW_UP = re.compile(r"^(?:vậy\b|thế\b|còn (?:thiếu|gì|bị)\b)|\b(?:cái|chứng từ)\s+(?:đó|này|ấy)\b")


def question_text(messages: list[dict[str, Any]]) -> str:
    return next((m["text_trusted"] for m in reversed(messages) if m["role"] == "user"), "")


def resolve_question(
    text: str, candidates: list[dict[str, str]], attached: dict[str, str] | None,
) -> tuple[str, dict[str, str] | None]:
    if attached:
        return "resolved", attached
    explicit = {f"{m.group(1).lower()}_{m.group(2).upper()}" for m in DOCUMENT_ID.finditer(text)}
    if len(explicit) > 1:
        return "as_is", None
    if explicit:
        doc_id = explicit.pop()
        return "resolved", {"kind": "invoice" if doc_id.startswith("inv_") else "purchase_order", "id": doc_id}
    normalized = unicodedata.normalize("NFC", text).casefold().strip()
    first = bool(_FIRST_REF.search(normalized))
    invoice = bool(_INVOICE_REF.search(normalized)) or (first and ("hóa đơn" in normalized or "hoá đơn" in normalized))
    order = bool(_ORDER_REF.search(normalized)) or (first and "đơn nhập" in normalized)
    if not (first or invoice or order or _FOLLOW_UP.search(normalized)):
        return "as_is", None
    if invoice != order:
        kind = "invoice" if invoice else "purchase_order"
        candidates = [ref for ref in candidates if ref["kind"] == kind]
    if candidates and (first or len(candidates) == 1):
        return "resolved", candidates[0]
    return "needs_clarification", None


def cited_document_rows(
    call: dict[str, Any], values: list[str],
) -> list[tuple[str, str]]:
    """IDs come from trusted outputs. A cited row takes precedence over the source list."""
    output = call.get("output") or {}
    tool = call["tool_id"]
    if tool == "invoice_explain":
        kind, field, rows = "invoice", "invoice_id", [output.get("invoice")]
    elif tool == "invoice_search":
        kind, field, rows = "invoice", "invoice_id", output.get("items") or [output.get("next_due_invoice")]
    elif tool == "invoices":
        kind, field, rows = "invoice", "invoice_id", output.get("invoices", [])
    elif tool in {"purchase_orders", "goods_receipts", "payables_ledger"}:
        kind, field = "purchase_order", "purchase_order_id"
        rows = output.get({"purchase_orders": "purchase_orders", "goods_receipts": "goods_receipts",
                           "payables_ledger": "entries"}[tool], [])
    else:
        return []
    prefix = "inv_" if kind == "invoice" else "po_"
    records = [
        row for row in rows if isinstance(row, dict) and row.get("provenance") != "untrusted"
        and isinstance(row.get(field), str) and row[field].startswith(prefix) and DOCUMENT_ID.fullmatch(row[field])
    ]
    selected = [row for row in records if any(value_in_output(row, value) for value in values)]
    return list(dict.fromkeys((kind, row[field]) for row in selected or records))
