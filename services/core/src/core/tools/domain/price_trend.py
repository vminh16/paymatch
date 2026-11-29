"""Pure monthly unit-price series per (vendor, SKU) against the contract base unit (price_trend). NO I/O."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import re
from decimal import Decimal
from typing import Any

from core.tools.domain.calculations import compute_price_check_item, fmt_dec6, pct_delta


def _price_check(line: Mapping[str, Any], contract_item: Mapping[str, Any]) -> dict[str, Any]:
    return compute_price_check_item(
        line_id=line.get("line_id", ""), sku=contract_item["sku"], contract_item_id=None,
        line_name=line.get("name", ""), line_unit=line.get("unit"),
        line_quantity=line.get("quantity"), line_unit_price=line.get("unit_price"),
        line_amount_vnd=line.get("amount_vnd"), base_unit=contract_item["base_unit"],
        pack_qty_contract_str=contract_item["pack_qty"],
        unit_price_contract_str=contract_item["unit_price"],
        pack_spec=contract_item.get("pack_spec") or "",
    )


def _unit_price(line: Mapping[str, Any], contract_item: Mapping[str, Any]) -> Decimal | None:
    base = str(contract_item["base_unit"]).strip().lower()
    unit = str(line["unit"] or "").strip().lower()
    pack = (contract_item.get("pack_spec") or "").strip().lower()
    # The contract's packaging unit and explicit base counts are both compatible.
    if unit != base and not (unit and pack.startswith(unit + " ")) and not re.search(
        r"\d+(?:[.,]\d+)?\s*" + re.escape(base) + r"\b", line["name"], re.I
    ):
        return None
    item = _price_check(line, contract_item)
    price = Decimal(item["unit_price_invoice"])
    return price if item["pack_qty_parsed"] is not None and price > 0 else None


def build_price_series(
    *,
    contract_item: Mapping[str, Any],
    vendor_name: str,
    lines: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """One PriceTrendSeries; `lines` are this vendor's invoice lines for this SKU, each with a `month` (YYYY-MM)."""
    contract_price = Decimal(_price_check({}, contract_item)["unit_price_contract"])
    by_month: dict[str, list[Decimal]] = {}
    unparsed = 0
    for line in lines:
        price = _unit_price(line, contract_item)
        if price is None:
            unparsed += 1
        else:
            by_month.setdefault(line["month"], []).append(price)

    points = []
    for month in sorted(by_month):
        prices = by_month[month]
        avg = sum(prices) / len(prices)
        points.append(
            {
                "month": month,
                "line_count": len(prices),
                "avg": avg,
                "avg_unit_price": fmt_dec6(avg),
                "min_unit_price": fmt_dec6(min(prices)),
                "max_unit_price": fmt_dec6(max(prices)),
                "delta_vs_contract_pct": fmt_dec6(pct_delta(avg, contract_price)),
            }
        )
    latest = points[-1] if points else None
    previous = points[-2] if len(points) > 1 else None
    change = pct_delta(latest["avg"], previous["avg"]) if latest and previous else None
    vs_contract = pct_delta(latest["avg"], contract_price) if latest else None
    return {
        "sku": contract_item["sku"],
        "item_name": contract_item.get("name") or "Chưa xác định mặt hàng",
        "vendor_id": contract_item["vendor_id"],
        "vendor_name": vendor_name,
        "base_unit": contract_item["base_unit"],
        "contract_unit_price": fmt_dec6(contract_price),
        "has_history": bool(points),
        "points": [{k: v for k, v in p.items() if k != "avg"} for p in points],
        "latest_month": latest["month"] if latest else None,
        "previous_month": previous["month"] if previous else None,
        "change_vs_previous_pct": fmt_dec6(change) if change is not None else None,
        "latest_vs_contract_pct": (
            fmt_dec6(vs_contract) if vs_contract is not None else None
        ),
        "went_up": change is not None and change > 0,
        "above_contract": vs_contract is not None and vs_contract > 0,
        "unparsed_line_count": unparsed,
    }


def month_window(today_year: int, today_month: int, months: int) -> tuple[int, int]:
    """(year, month) of the first month in a window of `months` months ending with the current month."""
    index = today_year * 12 + (today_month - 1) - (months - 1)
    return index // 12, index % 12 + 1
