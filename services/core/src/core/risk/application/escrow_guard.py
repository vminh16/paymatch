"""D-ESCROW-AUTO lookup shared by internal-api and core-worker."""

from typing import Any


def invoice_escrow_linked(conn: Any, tenant_id: str, purchase_order_id: str | None) -> bool:
    """D-ESCROW-AUTO: the invoice is tied to an order that has (or had) an escrow, so it is paid only by owner approval."""
    if not purchase_order_id:
        return False
    return conn.execute(
        "SELECT 1 FROM core.escrow_links WHERE tenant_id = %s AND purchase_order_id = %s LIMIT 1",
        (tenant_id, purchase_order_id),
    ).fetchone() is not None
