"""Pure payment-date filtering, source deduplication and spending totals. No I/O."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from core.tools.domain.projections import (
    sanitize_supervisor_number,
    sanitize_supervisor_symbol,
)

VN_TZ = timezone(timedelta(hours=7))

SOURCE_LABELS = {
    "gate": "Thanh toán qua PayMatch",
    "prior_payable": "Công nợ đã trả trước PayMatch",
}
INVOICE_TYPE_LABELS = {
    "goods": "Hàng hóa",
    "utility": "Điện nước",
    "software": "Phần mềm",
}


def _local_date(value: Any) -> date:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return value.astimezone(VN_TZ).date()


def _document_key(row: dict[str, Any]) -> tuple[str, str, str] | None:
    symbol = sanitize_supervisor_symbol(row.get("symbol"))
    number = sanitize_supervisor_number(row.get("number"))
    vendor = row.get("vendor_id")
    if not vendor or not symbol or not number:
        return None
    return vendor, symbol, str(int(number))


def build_payment_history(
    *,
    settled: list[dict[str, Any]],
    invoices: list[dict[str, Any]],
    prior: list[dict[str, Any]],
    store_ids: list[str] | None,
    inp: dict[str, Any],
) -> dict[str, Any]:
    start, end = inp["from"], inp["to"]
    by_id = {i["invoice_id"]: i for i in invoices}
    gate_ids = {p["invoice_id"] for p in settled}
    gate_documents = {_document_key(by_id.get(p["invoice_id"], {})) for p in settled}
    gate_documents.discard(None)
    rows = []
    seen = set()
    # Gate uq_ledger_entries_settled_invoice forbids multiple settlements/releases per invoice.
    for p in settled:
        if p["invoice_id"] in seen:
            continue
        seen.add(p["invoice_id"])
        inv = by_id.get(p["invoice_id"], {})
        rows.append({**inv, **p, "source": "gate"})
    for p in prior:
        if (
            p["invoice_id"] not in gate_ids
            and p["invoice_id"] not in seen
            and _document_key(p) not in gate_documents
        ):
            seen.add(p["invoice_id"])
            rows.append(
                {
                    **p,
                    "source": "prior_payable",
                    "payment_id": None,
                    "payment_intent_id": None,
                    "channel": None,
                    "settled_at": p["paid_at"],
                    "store_id": None,
                }
            )
    scope = set(store_ids) if store_ids is not None else None
    payments = []
    metadata = {}
    for p in rows:
        paid_on = _local_date(p["settled_at"])
        if not start <= paid_on <= end:
            continue
        if scope is not None and p.get("store_id") not in scope:
            continue
        if inp.get("store_id") and p.get("store_id") != inp["store_id"]:
            continue
        if inp.get("vendor_id") and p.get("vendor_id") != inp["vendor_id"]:
            continue
        stamp = (
            p["settled_at"].isoformat()
            if isinstance(p["settled_at"], datetime)
            else p["settled_at"]
        )
        payments.append(
            dict(
                approval_method=p.get("approval_method"),
                rail_txn_id=p.get("rail_txn_id"),
                transfer_memo=p.get("transfer_memo"),
                payment_id=p["payment_id"],
                payment_intent_id=p.get("payment_intent_id"),
                invoice_id=p["invoice_id"],
                vendor_id=p.get("vendor_id"),
                vendor_name=p.get("vendor_name") or "Chưa biết nhà cung cấp",
                symbol=sanitize_supervisor_symbol(p.get("symbol")) or None,
                number=sanitize_supervisor_number(p.get("number")) or None,
                paid_on=paid_on.isoformat(),
                settled_at=stamp,
                amount_vnd=int(p["amount_vnd"]),
                channel=p["channel"],
                source=p["source"],
                source_label=SOURCE_LABELS[p["source"]],
            )
        )
        metadata[p["invoice_id"]] = p
    payments.sort(key=lambda p: (p["settled_at"], p["invoice_id"]))
    note = (
        "Không bao gồm công nợ đã trả trước PayMatch không có quán và khoản chi không xác định được quán; "
        "chỉ tính các quán được phép xem."
        if scope is not None or inp.get("store_id")
        else "Gồm thanh toán qua PayMatch và công nợ đã trả trước PayMatch; theo ngày thanh toán giờ Việt Nam."
    )
    result = {
        "from": start.isoformat(),
        "to": end.isoformat(),
        "payments": payments,
        "invoice_count": len(payments),
        "scope_note": note,
        **_totals(payments),
    }
    if "group_by" not in inp:
        return result
    return _spending_summary(payments, metadata, inp, note)


def _spending_summary(
    payments: list[dict[str, Any]],
    metadata: dict[str, Any],
    inp: dict[str, Any],
    note: str,
) -> dict[str, Any]:
    start, end = inp["from"], inp["to"]
    groups = {}
    for p in payments:
        meta = metadata[p["invoice_id"]]
        group = inp["group_by"]
        if group == "month":
            key = p["paid_on"][:7]
            label = f"Tháng {key}"
        elif group == "vendor":
            key, label = p["vendor_id"] or "unknown", p["vendor_name"]
        elif group == "store":
            key, label = (
                meta.get("store_id") or "unknown",
                meta.get("store_name") or "Chưa xác định quán",
            )
        else:
            key = meta.get("invoice_type") or "unknown"
            label = INVOICE_TYPE_LABELS.get(key, "Chưa xác định loại hóa đơn")
        bucket = groups.setdefault(key, {"key": key, "label": label, "payments": []})
        bucket["payments"].append(p)
    return {
        "from": start.isoformat(),
        "to": end.isoformat(),
        "group_by": inp["group_by"],
        "invoice_count": len(payments),
        "scope_note": note,
        **_totals(payments),
        "groups": [
            {
                "key": g["key"],
                "label": g["label"],
                "invoice_count": len(g["payments"]),
                **_totals(g["payments"]),
            }
            for g in groups.values()
        ],
    }


def _totals(payments: list[dict[str, Any]]) -> dict[str, int]:
    gate = sum(p["amount_vnd"] for p in payments if p["source"] == "gate")
    prior = sum(p["amount_vnd"] for p in payments if p["source"] == "prior_payable")
    return {
        "total_vnd": gate + prior,
        "gate_total_vnd": gate,
        "prior_payables_total_vnd": prior,
    }
