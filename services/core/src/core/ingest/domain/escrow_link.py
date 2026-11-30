"""F7: which escrow-held purchase order a delivery invoice belongs to. Pure, no I/O."""

from collections.abc import Sequence
from typing import Any


def escrow_purchase_order(candidates: Sequence[dict[str, Any]], invoice_total_vnd: int | None, tolerance_vnd: int) -> str | None:
    """The only held escrow of the vendor at the invoice's store, if the invoice total matches the escrow amount
    Gate would release (within tolerance); otherwise the owner picks."""
    if invoice_total_vnd is None or len(candidates) != 1:
        return None
    escrow = candidates[0]
    return escrow["purchase_order_id"] if abs(escrow["escrow_vnd"] - invoice_total_vnd) <= tolerance_vnd else None
