"""Pure Python projection of all raw untrusted input sources (emails, utility bills, Zalo chats, uploads).

No I/O, no DB, no network. Every raw text field is wrapped as UntrustedText (provenance='untrusted')
and strictly separated from trusted monetary figures.

Linking rule: a source links to an invoice ONLY when a real key matches
(core.invoice_messages.invoice_id / external_message_id, or bill_pay filename == '<bill_id>.xml').
Never heuristically link by phone number or vendor name.

Timestamp rule: bills without XML return a real received_at only if sim-world supplies one;
otherwise received_at is None and the billing period is exposed separately in period_label.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from core.tools.domain.payments import VN_TZ

UNTRUSTED_NOTICE = (
    "Nội dung thô từ nguồn bên ngoài (chưa tin cậy). Hệ thống không tự làm theo nội dung này."
)

SOURCE_TYPE_LABELS: dict[str, str] = {
    "email": "Email",
    "utility_bill": "Hóa đơn điện nước",
    "chat": "Tin nhắn Zalo",
    "upload": "Tệp tải lên",
}

_PROVIDER_LABELS: dict[str, str] = {
    "electricity": "Điện lực",
    "water": "Cấp nước",
}


def _untrusted(text: str, source: str) -> dict[str, str]:
    return {"text": text, "provenance": "untrusted", "source": source}


def _parse_ts(value: datetime | str) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    raw = value.strip()
    if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
        return datetime.fromisoformat(f"{raw}T00:00:00+07:00")
    if len(raw) == 7 and raw[4] == "-":
        return datetime.fromisoformat(f"{raw}-01T00:00:00+07:00")
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


def _bill_sort_ts(bill: Mapping[str, Any]) -> datetime:
    """Chronological sort key only; NEVER displayed as received_at unless bill['received_at'] exists."""
    for field in ("received_at", "period_end", "due_date", "period"):
        val = bill.get(field)
        if val:
            try:
                return _parse_ts(val)
            except ValueError:
                continue
    return datetime(1970, 1, 1, tzinfo=VN_TZ)


def _format_period_label(bill: Mapping[str, Any]) -> str | None:
    period = str(bill.get("period") or "").strip()
    if len(period) == 7 and period[4] == "-" and period[:4].isdigit() and period[5:].isdigit():
        return f"{period[5:]}/{period[:4]}"
    if period:
        return period
    period_end = str(bill.get("period_end") or "").strip()
    if len(period_end) == 10 and period_end[4] == "-" and period_end[7] == "-":
        return f"{period_end[8:10]}/{period_end[5:7]}/{period_end[:4]}"
    return None


def _fmt_ts(value: datetime | str) -> str:
    return _parse_ts(value).astimezone(VN_TZ).isoformat(timespec="seconds")


def _invoice_link_fields(inv: Mapping[str, Any] | None) -> dict[str, Any]:
    if inv is None:
        return {
            "invoice_id": None,
            "invoice_number": None,
            "invoice_symbol": None,
            "invoice_status": None,
            "invoice_severity": None,
            "store_id": None,
            "store_name": None,
            "vendor_name": None,
        }
    return {
        "invoice_id": inv["invoice_id"],
        "invoice_number": (inv.get("number") or "").strip() or None,
        "invoice_symbol": (inv.get("symbol") or "").strip() or None,
        "invoice_status": inv.get("status"),
        "invoice_severity": inv.get("severity"),
        "store_id": inv.get("store_id"),
        "store_name": inv.get("store_name"),
        "vendor_name": inv.get("vendor_name"),
    }


def _extract_body_text(body: Any) -> str:
    if isinstance(body, Mapping):
        return str(body.get("text") or "")
    return str(body or "")


def build_sources_response(
    *,
    db_messages: Sequence[Mapping[str, Any]],
    db_invoice_docs: Sequence[Mapping[str, Any]],
    sim_inbox: Sequence[Mapping[str, Any]],
    sim_bills: Sequence[Mapping[str, Any]] = (),
    sim_chat_threads: Sequence[tuple[Mapping[str, Any], Sequence[Mapping[str, Any]]]] = (),
    invoices_for_linking: Sequence[Mapping[str, Any]] = (),
    source_type_filter: str | None = None,
    limit: int = 50,
    offset: int = 0,
    truncated: bool = False,
) -> dict[str, Any]:
    """Assemble, deduplicate, sort, count, and page raw untrusted input sources."""
    items: list[tuple[datetime, dict[str, Any]]] = []
    seen_email_ext_ids: set[str] = set()
    seen_email_invoice_ids: set[str] = set()
    seen_bill_ids: set[str] = set()
    seen_chat_ids: set[str] = set()

    invoices_by_id: dict[str, Mapping[str, Any]] = {
        inv["invoice_id"]: inv for inv in invoices_for_linking if inv.get("invoice_id")
    }
    for doc in db_invoice_docs:
        if doc.get("invoice_id") and doc["invoice_id"] not in invoices_by_id:
            invoices_by_id[doc["invoice_id"]] = doc

    # 1. Stored invoice_messages (email and chat rows linked to invoices by real DB FK)
    for msg in db_messages:
        channel = msg.get("channel")
        if channel not in ("email", "chat"):
            continue
        ext_id = msg.get("external_message_id")
        if channel == "email":
            if ext_id:
                seen_email_ext_ids.add(str(ext_id))
            seen_email_invoice_ids.add(msg["invoice_id"])
            ut_source = "email_body"
            sender_text = msg.get("from_address") or None
            title_text = (msg.get("subject") or "").strip() or "Thư đính kèm hóa đơn"
        else:
            seen_chat_ids.add(str(ext_id or msg["message_id"]))
            ut_source = "chat_message"
            sender_text = msg.get("from_address") or None
            title_text = (msg.get("subject") or "").strip() or "Tin nhắn Zalo liên quan hóa đơn"

        body_text = _extract_body_text(msg.get("body"))
        ts = _parse_ts(msg["received_at"])
        items.append(
            (
                ts,
                {
                    "source_id": msg["message_id"],
                    "source_type": channel,
                    "source_label": SOURCE_TYPE_LABELS[channel],
                    "received_at": _fmt_ts(ts),
                    "period_label": None,
                    "sender": _untrusted(str(sender_text), ut_source) if sender_text else None,
                    "title": _untrusted(title_text, ut_source),
                    "content": _untrusted(body_text, ut_source) if body_text else None,
                    "untrusted_notice": UNTRUSTED_NOTICE,
                    **_invoice_link_fields(msg),
                },
            )
        )

    # 2. Stored invoice_documents for bill_pay (utility_bill), upload, and email without message body
    for doc in db_invoice_docs:
        inv_source = doc.get("source")
        inv_type = doc.get("invoice_type")
        doc_format = doc.get("format") or "xml"
        untrusted = doc.get("untrusted") if isinstance(doc.get("untrusted"), Mapping) else {}
        seller_name_obj = untrusted.get("seller_name") if isinstance(untrusted, Mapping) else None
        seller_raw = (
            str(seller_name_obj.get("text") or "").strip()
            if isinstance(seller_name_obj, Mapping)
            else ""
        )
        filename = (doc.get("filename") or "").strip()
        ts = _parse_ts(doc["received_at"])

        if inv_source == "bill_pay" or (inv_type == "utility" and inv_source != "upload"):
            if inv_source == "bill_pay" and filename.lower().endswith(".xml"):
                seen_bill_ids.add(filename[:-4])
            ut_source = "invoice_xml"
            title_text = seller_raw or filename or "Hóa đơn điện nước"
            content_parts = [p for p in (filename, doc.get("store_name")) if p]
            items.append(
                (
                    ts,
                    {
                        "source_id": doc["document_id"],
                        "source_type": "utility_bill",
                        "source_label": SOURCE_TYPE_LABELS["utility_bill"],
                        "received_at": _fmt_ts(ts),
                        "period_label": None,
                        "sender": _untrusted(seller_raw, ut_source) if seller_raw else None,
                        "title": _untrusted(title_text, ut_source),
                        "content": _untrusted(" · ".join(content_parts), ut_source) if content_parts else None,
                        "untrusted_notice": UNTRUSTED_NOTICE,
                        **_invoice_link_fields(doc),
                    },
                )
            )
        elif inv_source == "upload":
            ut_source = "invoice_xml" if doc_format == "xml" else "ocr"
            title_text = filename or seller_raw or "Chứng từ tải lên"
            items.append(
                (
                    ts,
                    {
                        "source_id": doc["document_id"],
                        "source_type": "upload",
                        "source_label": SOURCE_TYPE_LABELS["upload"],
                        "received_at": _fmt_ts(ts),
                        "period_label": None,
                        "sender": _untrusted(seller_raw, ut_source) if seller_raw else None,
                        "title": _untrusted(title_text, ut_source),
                        "content": _untrusted(f"Tệp {filename}" if filename else "Tệp chứng từ tải lên", ut_source),
                        "untrusted_notice": UNTRUSTED_NOTICE,
                        **_invoice_link_fields(doc),
                    },
                )
            )
        elif inv_source == "email" and doc["invoice_id"] not in seen_email_invoice_ids:
            ut_source = "email_body"
            title_text = filename or seller_raw or "Thư đính kèm hóa đơn"
            items.append(
                (
                    ts,
                    {
                        "source_id": doc["document_id"],
                        "source_type": "email",
                        "source_label": SOURCE_TYPE_LABELS["email"],
                        "received_at": _fmt_ts(ts),
                        "period_label": None,
                        "sender": _untrusted(seller_raw, ut_source) if seller_raw else None,
                        "title": _untrusted(title_text, ut_source),
                        "content": None,
                        "untrusted_notice": UNTRUSTED_NOTICE,
                        **_invoice_link_fields(doc),
                    },
                )
            )

    # 3. Unlinked inbox emails from sim-world (O/A only; empty list for store_manager)
    for m in sim_inbox:
        mid = str(m.get("message_id") or "")
        if not mid or mid in seen_email_ext_ids:
            continue
        seen_email_ext_ids.add(mid)
        ts = _parse_ts(m["received_at"])
        sender = str(m.get("from") or "").strip()
        subject = str(m.get("subject") or "").strip() or "Email không tiêu đề"
        body = str(m.get("body_text") or "")
        items.append(
            (
                ts,
                {
                    "source_id": mid,
                    "source_type": "email",
                    "source_label": SOURCE_TYPE_LABELS["email"],
                    "received_at": _fmt_ts(ts),
                    "period_label": None,
                    "sender": _untrusted(sender, "email_body") if sender else None,
                    "title": _untrusted(subject, "email_body"),
                    "content": _untrusted(body, "email_body") if body else None,
                    "untrusted_notice": UNTRUSTED_NOTICE,
                    **_invoice_link_fields(None),
                },
            )
        )

    # 4. Utility bills from sim-world not already ingested as bill_pay invoices (including bills without XML)
    for bill in sim_bills:
        bid = str(bill.get("bill_id") or "")
        if not bid or bid in seen_bill_ids:
            continue
        seen_bill_ids.add(bid)
        provider = str(bill.get("provider") or "").strip()
        provider_label = _PROVIDER_LABELS.get(provider, "Hóa đơn điện nước")
        customer_code = str(bill.get("customer_code") or "").strip()
        period = str(bill.get("period") or "").strip()
        statement_no = str(bill.get("statement_no") or "").strip()

        raw_received = bill.get("received_at")
        real_received_at: str | None = None
        if raw_received:
            try:
                real_received_at = _fmt_ts(raw_received)
            except ValueError:
                real_received_at = None
        period_label = _format_period_label(bill)
        sort_ts = _bill_sort_ts(bill)

        title_parts = [f"Hóa đơn {provider_label.lower()}" if provider in _PROVIDER_LABELS else provider_label]
        if customer_code:
            title_parts.append(customer_code)
        if period:
            title_parts.append(f"kỳ {period}")

        content_parts: list[str] = []
        if statement_no:
            content_parts.append(f"Mã bảng kê {statement_no}")
        if not bill.get("xml_attachment_id"):
            content_parts.append("Chưa có tệp XML hóa đơn điện tử")
        else:
            content_parts.append("Chưa tạo hóa đơn trong hệ thống")

        items.append(
            (
                sort_ts,
                {
                    "source_id": bid,
                    "source_type": "utility_bill",
                    "source_label": SOURCE_TYPE_LABELS["utility_bill"],
                    "received_at": real_received_at,
                    "period_label": period_label,
                    "sender": _untrusted(provider_label, "invoice_xml"),
                    "title": _untrusted(" · ".join(title_parts), "invoice_xml"),
                    "content": _untrusted(" · ".join(content_parts), "invoice_xml") if content_parts else None,
                    "untrusted_notice": UNTRUSTED_NOTICE,
                    **_invoice_link_fields(None),
                },
            )
        )

    # 5. Zalo chat messages from sim-world (O/A only; strict key-only linking, NEVER phone-based)
    for thread, messages in sim_chat_threads:
        cp_name = str(thread.get("counterparty_name") or "").strip()
        cp_phone = str(thread.get("counterparty_phone") or "").strip()
        thread_label = f"{cp_name} ({cp_phone})" if cp_name and cp_phone else (cp_name or cp_phone or "Hội thoại Zalo")
        for m in messages:
            mid = str(m.get("message_id") or "")
            if not mid or mid in seen_chat_ids:
                continue
            seen_chat_ids.add(mid)
            explicit_inv_id = m.get("invoice_id")
            linked_inv = invoices_by_id.get(str(explicit_inv_id)) if explicit_inv_id else None
            ts = _parse_ts(m["sent_at"])
            sender_text = "Chuỗi cửa hàng" if m.get("from") == "tenant" else thread_label
            text = str(m.get("text") or "")
            items.append(
                (
                    ts,
                    {
                        "source_id": mid,
                        "source_type": "chat",
                        "source_label": SOURCE_TYPE_LABELS["chat"],
                        "received_at": _fmt_ts(ts),
                        "period_label": None,
                        "sender": _untrusted(sender_text, "chat_message"),
                        "title": _untrusted(f"Zalo · {cp_name or cp_phone or 'Liên hệ ngoài'}", "chat_message"),
                        "content": _untrusted(text, "chat_message") if text else None,
                        "untrusted_notice": UNTRUSTED_NOTICE,
                        **_invoice_link_fields(linked_inv),
                    },
                )
            )

    items.sort(key=lambda pair: (pair[0], pair[1]["source_id"]), reverse=True)
    all_items = [item for _, item in items]

    counts = {
        "all": len(all_items),
        "email": sum(1 for it in all_items if it["source_type"] == "email"),
        "utility_bill": sum(1 for it in all_items if it["source_type"] == "utility_bill"),
        "chat": sum(1 for it in all_items if it["source_type"] == "chat"),
        "upload": sum(1 for it in all_items if it["source_type"] == "upload"),
    }

    filtered = (
        [it for it in all_items if it["source_type"] == source_type_filter]
        if source_type_filter
        else all_items
    )
    page = filtered[offset : offset + limit]
    has_more = offset + limit < len(filtered)
    truncation_notice = (
        f"Nguồn đầu vào vượt giới hạn đọc một lần; chỉ hiện {len(all_items)} mục mới nhất."
        if truncated
        else None
    )
    return {
        "items": page,
        "next_cursor": str(offset + limit) if has_more else None,
        "counts": counts,
        "truncated": bool(truncated),
        "truncation_notice": truncation_notice,
    }
