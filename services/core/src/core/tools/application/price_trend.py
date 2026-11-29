"""price_trend: monthly unit price per (vendor, SKU) from invoice lines, compared with the active contract."""

from __future__ import annotations

from datetime import date
from typing import Any

import psycopg

from core.tools.domain.price_trend import build_price_series, month_window


def _text(value: Any) -> str | None:
    return value.get("text") if isinstance(value, dict) else value


def _contract_items(
    conn: psycopg.Connection, tenant_id: str, inp: dict[str, Any]
) -> list[dict[str, Any]]:
    clauses, params = ["ci.tenant_id = %s", "vc.status = 'active'"], [tenant_id]
    for key, column in (("sku", "ci.sku"), ("vendor_id", "vc.vendor_id")):
        if inp.get(key):
            clauses.append(f"{column} = %s")
            params.append(inp[key])
    return conn.execute(
        f"""
        SELECT DISTINCT ON (vc.vendor_id, ci.sku)
               ci.sku, ci.name, ci.base_unit, ci.pack_spec, ci.pack_qty, ci.unit_price, vc.vendor_id, v.name AS vendor_name
        FROM core.contract_items ci
        JOIN core.vendor_contracts vc ON vc.tenant_id = ci.tenant_id AND vc.contract_id = ci.contract_id
        JOIN core.vendors v ON v.tenant_id = vc.tenant_id AND v.vendor_id = vc.vendor_id
        WHERE {' AND '.join(clauses)}
        ORDER BY vc.vendor_id, ci.sku, vc.valid_from DESC, vc.contract_id DESC
        """,
        params,
    ).fetchall()


def _invoice_lines(
    conn: psycopg.Connection,
    tenant_id: str,
    store_ids: list[str] | None,
    inp: dict[str, Any],
    start: date,
    end: date,
) -> list[dict[str, Any]]:
    clauses = [
        "il.tenant_id = %s",
        "il.kind IN ('goods_service', 'special_goods')",
        "i.vendor_id IS NOT NULL",
        "i.duplicate_of IS NULL",
        "i.issued_on BETWEEN %s AND %s",
    ]
    params: list[Any] = [tenant_id, start, end]
    for key, column in (("sku", "il.item_code->>'text'"), ("vendor_id", "i.vendor_id")):
        if inp.get(key):
            clauses.append(f"{column} = %s")
            params.append(inp[key])
    if store_ids is not None:
        clauses.append("i.store_id = ANY(%s)")
        params.append(store_ids)
    return conn.execute(
        f"""
        SELECT i.vendor_id, il.item_code->>'text' AS sku, to_char(i.issued_on, 'YYYY-MM') AS month,
               il.line_id, il.name, il.unit, il.quantity, il.unit_price, il.amount_vnd
        FROM core.invoice_lines il
        JOIN core.invoices i ON i.tenant_id = il.tenant_id AND i.invoice_id = il.invoice_id
        WHERE {' AND '.join(clauses)}
        ORDER BY i.issued_on, il.line_id
        """,
        params,
    ).fetchall()


def price_trend(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    store_ids: list[str] | None,
    inp: dict[str, Any],
    today: date,
) -> dict[str, Any]:
    months = int(inp.get("months", 6))
    year, month = month_window(today.year, today.month, months)
    lines_by_key: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for line in _invoice_lines(
        conn, tenant_id, store_ids, inp, date(year, month, 1), today
    ):
        line = {**line, "name": _text(line["name"]) or "", "unit": _text(line["unit"])}
        lines_by_key.setdefault((line["vendor_id"], line["sku"]), []).append(line)

    series = [
        build_price_series(
            contract_item=item,
            vendor_name=item["vendor_name"],
            lines=lines_by_key.get((item["vendor_id"], item["sku"]), []),
        )
        for item in _contract_items(conn, tenant_id, inp)
    ]
    comparable = sum(s["previous_month"] is not None for s in series)
    return {
        "comparable_count": comparable,
        "comparison_note": (
            "Chưa đủ lịch sử để so sánh với tháng trước."
            if comparable == 0 else "Chỉ so sánh các mặt hàng có ít nhất hai tháng dữ liệu."
        ),
        "sku": inp.get("sku"),
        "months": months,
        "from": date(year, month, 1).isoformat(),
        "to": today.isoformat(),
        "from_month": f"{year:04d}-{month:02d}",
        "to_month": today.strftime("%Y-%m"),
        "series_count": len(series),
        "with_history_count": sum(1 for s in series if s["has_history"]),
        # Without a SKU the question is "which items went up": only rising or above-contract series are returned.
        "series": (
            series
            if inp.get("sku")
            else [s for s in series if s["went_up"] or s["above_contract"]]
        ),
    }
