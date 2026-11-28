"""Read active contract prices for Core's procurement tools and merchant API."""

from datetime import date
from typing import Any

import psycopg

_ACTIVE_CONTRACT_ITEMS = """
    FROM core.contract_items ci
    JOIN core.vendor_contracts vc
      ON vc.tenant_id = ci.tenant_id AND vc.contract_id = ci.contract_id
    WHERE ci.tenant_id = %s AND vc.vendor_id = %s AND vc.status = 'active'
"""


def find_active_contract_item(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    vendor_id: str,
    sku: str,
) -> dict[str, Any] | None:
    return conn.execute(
        "SELECT ci.item_id, ci.sku, ci.base_unit, ci.pack_qty, ci.unit_price "
        + _ACTIVE_CONTRACT_ITEMS + " AND ci.sku = %s LIMIT 1",
        (tenant_id, vendor_id, sku),
    ).fetchone()


def load_effective_contract_prices(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    vendor_id: str,
    skus: list[str],
    effective_on: date,
) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        "SELECT DISTINCT ON (ci.sku) ci.sku, ci.unit_price, ci.vat_rate "
        + _ACTIVE_CONTRACT_ITEMS + """
        AND ci.sku = ANY(%s) AND vc.valid_from <= %s AND (vc.valid_to IS NULL OR vc.valid_to >= %s)
        ORDER BY ci.sku, vc.valid_from DESC, vc.contract_id DESC, ci.item_id
        """,
        (tenant_id, vendor_id, skus, effective_on, effective_on),
    ).fetchall()
    return {row["sku"]: row for row in rows}
