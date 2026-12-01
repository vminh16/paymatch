"""D-ESCROW-AUTO lookup shared by internal-api and core-worker."""

from typing import Any


def invoice_escrow_linked(conn: Any, tenant_id: str, purchase_order_id: str | None) -> bool:
    """D-ESCROW-AUTO: the order's escrow is pending, held or released, so the invoice is paid only through the escrow.

    A refunded or failed escrow no longer pays anything, so the invoice is paid like any other (decision 01/12)."""
    if not purchase_order_id:
        return False
    return conn.execute(
        "SELECT 1 FROM core.escrow_links WHERE tenant_id = %s AND purchase_order_id = %s "
        "AND status NOT IN ('refunded', 'failed') LIMIT 1",
        (tenant_id, purchase_order_id),
    ).fetchone() is not None
