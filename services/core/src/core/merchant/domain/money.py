"""Money display aggregates. All inputs are records from the owning services."""
from datetime import date, timedelta
from typing import Any


def spending_charts(payments: list[dict[str, Any]], start: date, end: date) -> dict[str, Any]:
    vendors: dict[str | None, dict[str, Any]] = {}
    days = {}
    for offset in range((end - start).days + 1):
        day = (start + timedelta(days=offset)).isoformat()
        days[day] = dict(date=day, amount_vnd=0, invoice_count=0)
    for payment in payments:
        vendor = vendors.setdefault(payment['vendor_id'], dict(vendor_name=payment['vendor_name'], amount_vnd=0, invoice_count=0))
        for group in (vendor, days[payment['paid_on']]):
            group['amount_vnd'] += payment['amount_vnd']
            group['invoice_count'] += 1
    total = sum(p['amount_vnd'] for p in payments)
    peak = max((d['amount_vnd'] for d in days.values()), default=0)
    return dict(
        by_vendor=[{**v, 'share_pct': v['amount_vnd'] * 100 / total if total else 0} for v in sorted(vendors.values(), key=lambda v: v['amount_vnd'], reverse=True)],
        by_day=[{**d, 'height_pct': d['amount_vnd'] * 100 / peak if peak else 0} for d in days.values()],
    )
