"""Visibility shared by conversation creation, question sessions and order tools."""

from typing import Any


def purchase_order_visible(conn: Any, tenant_id: str, purchase_order_id: str, store_ids: list[str] | None) -> bool:
    row = conn.execute(
        "SELECT store_id FROM core.purchase_orders WHERE tenant_id = %s AND purchase_order_id = %s",
        (tenant_id, purchase_order_id),
    ).fetchone()
    return row is not None and (store_ids is None or row["store_id"] in store_ids)
