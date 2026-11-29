"""invoice_search: one page of matching invoices plus code-computed counts and totals for the whole match."""

from __future__ import annotations

from typing import Any

import psycopg

from core.merchant.application.serializers import fmt_date, fmt_ts
from core.tools.domain.projections import build_supervisor_invoice_summary

# Still to be paid: not yet paying/paid, not held in escrow, not void (internal-api.md §2, invoice_search).
UNPAID_STATUSES: tuple[str, ...] = (
    "new",
    "investigating",
    "auto_pay_eligible",
    "pending_approval",
    "blocked",
    "approved",
    "scheduled",
    "payment_failed",
)

_EQUALS_FILTERS = (
    ("status", "i.status"),
    ("severity", "i.severity"),
    ("vendor_id", "i.vendor_id"),
    ("store_id", "i.store_id"),
)
_RANGE_FILTERS = (
    ("issued_from", "i.issued_on >= %s"),
    ("issued_to", "i.issued_on <= %s"),
    ("due_from", "i.due_on >= %s"),
    ("due_to", "i.due_on <= %s"),
)


def _where(
    tenant_id: str, store_ids: list[str] | None, inp: dict[str, Any]
) -> tuple[str, list[Any]]:
    clauses, params = ["i.tenant_id = %s"], [tenant_id]
    if store_ids is not None:
        clauses.append("i.store_id = ANY(%s)")
        params.append(store_ids)
    for key, column in _EQUALS_FILTERS:
        if inp.get(key):
            clauses.append(f"{column} = %s")
            params.append(inp[key])
    if inp.get("reason_code"):
        clauses.append("%s = ANY(i.reason_codes)")
        params.append(inp["reason_code"])
    for key, clause in _RANGE_FILTERS:
        if inp.get(key):
            clauses.append(clause)
            params.append(inp[key])
    if inp.get("unpaid_only"):
        clauses.append("i.status = ANY(%s)")
        params.append(list(UNPAID_STATUSES))
    return " AND ".join(clauses), params


def search_invoices(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    store_ids: list[str] | None,
    inp: dict[str, Any],
) -> dict[str, Any]:
    where, params = _where(tenant_id, store_ids, inp)
    rows = conn.execute(
        f"""
        SELECT i.*, v.name AS vendor_name_reg
        FROM core.invoices i
        LEFT JOIN core.vendors v ON v.tenant_id = i.tenant_id AND v.vendor_id = i.vendor_id
        WHERE {where}
        ORDER BY i.updated_at DESC
        LIMIT %s
        """,
        [*params, int(inp.get("limit", 20))],
    ).fetchall()
    totals = conn.execute(
        f"""
        SELECT i.status, COUNT(*) AS cnt, COALESCE(SUM(i.total_vnd), 0) AS total
        FROM core.invoices i
        WHERE {where}
        GROUP BY i.status
        ORDER BY i.status
        """,
        params,
    ).fetchall()
    by_status = [
        {"status": t["status"], "count": int(t["cnt"]), "total_vnd": int(t["total"])}
        for t in totals
    ]
    count = sum(s["count"] for s in by_status)
    total = sum(s["total_vnd"] for s in by_status)
    summary = f"Có {count} hóa đơn khớp bộ lọc, tổng {total:,}đ.".replace(",", ".")
    next_invoice = None
    if not count and inp.get("unpaid_only") and inp.get("due_to"):
        summary = "Không có hóa đơn chưa thanh toán đến hạn trong kỳ."
        next_input = {k: v for k, v in inp.items() if k not in {"due_from", "due_to"}}
        next_where, next_params = _where(tenant_id, store_ids, next_input)
        upcoming = conn.execute(
            f"""SELECT i.*, v.name AS vendor_name_reg FROM core.invoices i
            LEFT JOIN core.vendors v ON v.tenant_id = i.tenant_id AND v.vendor_id = i.vendor_id
            WHERE {next_where} AND i.due_on > %s
            ORDER BY i.due_on, i.invoice_id LIMIT 1""",
            [*next_params, inp["due_to"]],
        ).fetchone()
        if upcoming:
            next_invoice = build_supervisor_invoice_summary(
                upcoming, vendor_name=upcoming.get("vendor_name_reg"),
                fmt_date_fn=fmt_date, fmt_ts_fn=fmt_ts,
            )
            due = upcoming["due_on"].strftime("%d/%m/%Y")
            amount = format(upcoming["total_vnd"], ",").replace(",", ".")
            summary += f" Khoản tiếp theo: hóa đơn {next_invoice['number'] or 'chưa rõ số'}, {amount}đ, hạn trả {due}."
    return {
        "summary": summary,
        "next_due_invoice": next_invoice,
        # B4: supervisor-safe projection (drops unformatted XML seller_tax_id/symbol/number)
        "items": [
            build_supervisor_invoice_summary(
                r,
                vendor_name=r.get("vendor_name_reg"),
                fmt_date_fn=fmt_date,
                fmt_ts_fn=fmt_ts,
            )
            for r in rows
        ],
        **{key: fmt_date(inp.get(key)) for key in ("issued_from", "issued_to", "due_from", "due_to")},
        "total_count": sum(s["count"] for s in by_status),
        "total_vnd": sum(s["total_vnd"] for s in by_status),
        "by_status": by_status,
    }
