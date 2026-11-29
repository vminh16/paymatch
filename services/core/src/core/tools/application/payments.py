"""Read both paid sources through their owning ports, then apply pure payment statistics."""

from __future__ import annotations

from typing import Any

import psycopg

from core.tools.domain.payments import build_payment_history
from core.tools.ports import GateClientPort, UpstreamToolError


def payment_history(
    conn: psycopg.Connection,
    *,
    gate: GateClientPort,
    tenant_id: str,
    store_ids: list[str] | None,
    inp: dict[str, Any],
) -> dict[str, Any]:
    if inp["from"] > inp["to"]:
        raise UpstreamToolError(
            "INVALID_INPUT", "Ngày bắt đầu phải trước hoặc bằng ngày kết thúc."
        )
    # Fetch the complete Gate set before filtering so a legacy copy never counts twice, even across dates.
    settled = gate.list_settled_payments(tenant_id=tenant_id)
    invoices = conn.execute(
        """
        SELECT i.invoice_id, i.vendor_id, i.store_id, i.invoice_type, i.symbol, i.number,
               v.name AS vendor_name, s.name AS store_name
        FROM core.invoices i
        LEFT JOIN core.vendors v ON v.tenant_id = i.tenant_id AND v.vendor_id = i.vendor_id
        LEFT JOIN core.stores s ON s.tenant_id = i.tenant_id AND s.store_id = i.store_id
        WHERE i.tenant_id = %s
    """,
        (tenant_id,),
    ).fetchall()
    prior = conn.execute(
        """
        SELECT p.invoice_id, p.vendor_id, p.symbol, p.number, p.amount_vnd, p.paid_at,
               v.name AS vendor_name
        FROM core.payables p
        LEFT JOIN core.vendors v ON v.tenant_id = p.tenant_id AND v.vendor_id = p.vendor_id
        WHERE p.tenant_id = %s AND p.status = 'paid' AND p.paid_at IS NOT NULL
    """,
        (tenant_id,),
    ).fetchall()
    return build_payment_history(
        settled=settled, invoices=invoices, prior=prior, store_ids=store_ids, inp=inp
    )
