"""F7: which escrow-held purchase order a delivery invoice belongs to. Pure, no I/O."""

from collections.abc import Sequence
from typing import Any


def escrow_purchase_order(candidates: Sequence[dict[str, Any]], invoice_total_vnd: int | None) -> str | None:
    """The only held escrow of the vendor at the invoice's own store, if the invoice total equals the escrow amount
    exactly: Gate releases only an exact match, so there is no tolerance. Otherwise the owner picks."""
    if invoice_total_vnd is None or len(candidates) != 1:
        return None
    escrow = candidates[0]
    return escrow["purchase_order_id"] if escrow["escrow_vnd"] == invoice_total_vnd else None
