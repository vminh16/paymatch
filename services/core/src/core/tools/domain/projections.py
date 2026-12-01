"""Pure supervisor-safe projections and correspondence relevance filters (B4, I6).

NO I/O, NO DB, NO network.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping
from typing import Any

# Strict format patterns for XML-derived identifiers allowed into supervisor tool results (B4)
_SAFE_TAX_ID_RE = re.compile(r"^[0-9]{10}(-[0-9]{3})?$")
_SAFE_SYMBOL_RE = re.compile(r"^[1-6][A-Z0-9]{1,10}$")
_SAFE_NUMBER_RE = re.compile(r"^[0-9]{1,12}$")


def sanitize_supervisor_tax_id(raw: str | None) -> str:
    val = (raw or "").strip()
    return val if _SAFE_TAX_ID_RE.fullmatch(val) else ""


def sanitize_supervisor_symbol(raw: str | None) -> str:
    val = (raw or "").strip().upper()
    return val if _SAFE_SYMBOL_RE.fullmatch(val) else ""


def sanitize_supervisor_number(raw: str | None) -> str:
    val = (raw or "").strip()
    return val if _SAFE_NUMBER_RE.fullmatch(val) else ""


def build_supervisor_invoice_summary(
    inv_row: Mapping[str, Any],
    *,
    vendor_name: str | None,
    fmt_date_fn: Callable[[Any], str | None],
    fmt_ts_fn: Callable[[Any], str | None],
) -> dict[str, Any]:
    """Supervisor-safe InvoiceSummary projection (B4).

    Includes ONLY system IDs, code-derived numbers, registry-derived vendor_name
    (never XML seller_name), and strictly format-checked XML identifiers (dropped to ''
    if they fail strict numeric/alphanumeric validation).
    """
    return {
        "invoice_id": inv_row["invoice_id"],
        "store_id": inv_row.get("store_id"),
        "vendor_id": inv_row.get("vendor_id"),
        "vendor_name": vendor_name if inv_row.get("vendor_id") else None,
        "seller_tax_id": sanitize_supervisor_tax_id(inv_row.get("seller_tax_id")),
        "symbol": sanitize_supervisor_symbol(inv_row.get("symbol")),
        "number": sanitize_supervisor_number(inv_row.get("number")),
        "issued_on": fmt_date_fn(inv_row.get("issued_on")),
        "invoice_type": inv_row["invoice_type"],
        "total_vnd": inv_row.get("total_vnd"),
        "status": inv_row["status"],
        "severity": inv_row.get("severity"),
        "reason_codes": list(inv_row.get("reason_codes") or []),
        "verification_required": bool(inv_row.get("verification_required", False)),
        "due_on": fmt_date_fn(inv_row.get("due_on")),
        "scheduled_for": fmt_date_fn(inv_row.get("scheduled_for")),
        "updated_at": fmt_ts_fn(inv_row["updated_at"]),
    }


def _digits_only(text: str | None) -> str:
    return "".join(ch for ch in (text or "") if ch.isdigit())


def _email_domain_root(addr: str | None) -> str:
    if not addr or "@" not in addr:
        return ""
    domain = addr.rsplit("@", 1)[1].strip().lower()
    return domain.split(".", 1)[0]


_LEGAL_FORMS = ("công ty tnhh", "công ty cổ phần", "công ty cp", "công ty", "chi nhánh", "doanh nghiệp tư nhân")


def _fold(text: str) -> str:
    """Lower-case, drop Vietnamese diacritics (đ→d) and collapse whitespace."""
    decomposed = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return " ".join("".join(ch for ch in decomposed if not unicodedata.combining(ch)).split())


def _vendor_name_core(vendor_name: str | None) -> str:
    name = " ".join((vendor_name or "").lower().split())
    for form in _LEGAL_FORMS:
        if name.startswith(form + " "):
            name = name[len(form) + 1:]
            break
    return _fold(name)


def _mentions_invoice(
    haystack: str, *, invoice_symbol: str | None, invoice_number: str | None, invoice_number_norm: str | None,
    seller_tax_id: str | None,
) -> bool:
    """This invoice's symbol, number (any leading zeros) or seller tax id as a whole token."""
    for token in (invoice_symbol, seller_tax_id):
        tok = (token or "").strip().lower()
        if len(tok) >= 3 and re.search(rf"(?<![\w-]){re.escape(tok)}(?![\w-])", haystack):
            return True
    norm = (invoice_number_norm or (invoice_number or "").lstrip("0")).strip()
    return bool(norm) and re.search(rf"(?<!\d)0*{re.escape(norm)}(?!\d)", haystack) is not None and len(norm) >= 3


def _amount_forms(total_vnd: int) -> list[str]:
    """Written forms of an amount: 21.000.000 / 21,000,000 / 21000000, and 21 triệu / 21tr when it is whole or .5 millions."""
    forms = [f"{total_vnd:,}".replace(",", "."), f"{total_vnd:,}", str(total_vnd)]
    millions = total_vnd / 1_000_000
    if total_vnd >= 1_000_000 and (millions * 10).is_integer():
        m = f"{millions:g}"
        forms += [rf"{re.escape(m)}\s*(?:triệu|tr)\b", rf"{re.escape(m.replace('.', ','))}\s*(?:triệu|tr)\b"]
    return forms


def is_about_invoice(text: str, *, invoice_symbol: str | None, invoice_number: str | None, invoice_number_norm: str | None,
                     total_vnd: int | None) -> bool:
    """Code-computed `about_this_invoice` (T18b): the text names this invoice's symbol/number or states its exact total.

    The vendor's name, tax id or phone only decides that a message is returned, never that it is about this invoice.
    """
    haystack = text.lower()
    if _mentions_invoice(haystack, invoice_symbol=invoice_symbol, invoice_number=invoice_number,
                         invoice_number_norm=invoice_number_norm, seller_tax_id=None):
        return True
    if not total_vnd:
        return False
    total_vnd = int(total_vnd)
    plain = [re.escape(f) for f in _amount_forms(total_vnd)[:3]]
    spoken = _amount_forms(total_vnd)[3:]
    return any(re.search(rf"(?<![\d.,]){f}(?![\d]|[.,]\d)", haystack) for f in plain) or any(
        re.search(rf"(?<![\d.,]){f}", haystack) for f in spoken)


def _mentions_vendor(haystack: str, *, vendor_name: str | None, vendor_email: str | None) -> bool:
    """The vendor's FULL name (without legal form) or its registered email brand (domain root), diacritics-folded.

    Single words of a name ('xanh', 'việt') are shared by many vendors and the tenant itself, so they never count.
    """
    folded = _fold(haystack)
    core = _vendor_name_core(vendor_name)
    if len(core.split()) >= 2 and core in folded:
        return True
    brand = _email_domain_root(vendor_email)
    return len(brand) >= 6 and brand in folded.replace(" ", "")


def is_relevant_inbox_message(
    msg: Mapping[str, Any],
    *,
    linked_external_ids: set[str],
    vendor_email: str | None,
    vendor_name: str | None,
    invoice_symbol: str | None,
    invoice_number: str | None,
    invoice_number_norm: str | None,
    seller_tax_id: str | None,
) -> bool:
    """Deterministic correspondence filter for `inbox` tool (I6), evidence-based only: the message that delivered
    the invoice; mail from the vendor's registered address or a lookalike of its domain (BEC); or mail that names
    this invoice (symbol, number, seller tax id) or this vendor (full name or email brand).
    """
    msg_id = str(msg.get("message_id") or "")
    if msg_id and msg_id in linked_external_ids:
        return True

    sender = str(msg.get("from") or "").strip().lower()
    haystack = f"{str(msg.get('subject') or '').lower()}\n{str(msg.get('body_text') or '').lower()}"

    if vendor_email:
        v_email_l = vendor_email.strip().lower()
        if sender == v_email_l:
            return True
        v_root = _email_domain_root(v_email_l)
        s_root = _email_domain_root(sender)
        # Lookalike BEC domain containing the registered one (e.g. 'suacaonguyen' vs 'suacaonguyen-vn').
        if len(v_root) >= 6 and s_root and (v_root in s_root or s_root in v_root):
            return True

    if _mentions_invoice(haystack, invoice_symbol=invoice_symbol, invoice_number=invoice_number,
                         invoice_number_norm=invoice_number_norm, seller_tax_id=seller_tax_id):
        return True
    return _mentions_vendor(haystack, vendor_name=vendor_name, vendor_email=vendor_email)


def is_relevant_chat_thread(
    thread: Mapping[str, Any],
    messages: list[Mapping[str, Any]],
    *,
    vendor_phone: str | None,
    vendor_name: str | None,
    invoice_symbol: str | None,
    invoice_number: str | None,
    invoice_number_norm: str | None,
    seller_tax_id: str | None,
    vendor_email: str | None = None,
) -> bool:
    """Deterministic correspondence filter for `chat_messages` tool (I6): the vendor's phone on file, or a
    thread naming this invoice or this vendor (full name or email brand, e.g. a fake 'Sale Sữa Đồng Xanh').
    """
    v_digits = _digits_only(vendor_phone)
    t_digits = _digits_only(str(thread.get("counterparty_phone") or ""))
    if v_digits and t_digits and (v_digits == t_digits or v_digits[-8:] == t_digits[-8:]):
        return True

    parts = [str(thread.get("counterparty_name") or "").lower()]
    parts.extend(str(m.get("text") or "").lower() for m in messages)
    haystack = "\n".join(parts)

    if _mentions_invoice(haystack, invoice_symbol=invoice_symbol, invoice_number=invoice_number,
                         invoice_number_norm=invoice_number_norm, seller_tax_id=seller_tax_id):
        return True
    return _mentions_vendor(haystack, vendor_name=vendor_name, vendor_email=vendor_email)
