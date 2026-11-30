"""F7: which escrow-held purchase order a delivery invoice belongs to. Pure, no I/O."""

from collections.abc import Sequence
from typing import Any


def escrow_purchase_order(candidates: Sequence[dict[str, Any]], invoice_total_vnd: int | None, tolerance_vnd: int) -> str | None:
    """The vendor's only open PO with a held escrow, if the invoice total matches it; otherwise the owner picks."""
    if invoice_total_vnd is None or len(candidates) != 1:
        return None
    po = candidates[0]
    return po["purchase_order_id"] if abs(po["total_vnd"] - invoice_total_vnd) <= tolerance_vnd else None
