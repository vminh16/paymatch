"""core-worker escrow handling (F7): escrow.* event consumers, release-on-receipt, refund on expiry or PO cancel."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from core.persistence.outbox import emit_invoice_status_changed
from core.shared.clock import Clock
from core.shared.ids import new_id
from core.tools.ports import GateClientPort, UpstreamToolError

logger = logging.getLogger("core.worker.escrow")

REPLACED_NOTE = "thay bằng hóa đơn giải ngân"


def _move_invoice(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    invoice_id: str | None,
    from_statuses: tuple[str, ...],
    to_status: str,
    now: datetime,
    trace_id: str | None,
    note: str | None = None,
) -> None:
    """CAS invoice status; no-op when the invoice is absent or not in one of from_statuses."""
    if not invoice_id:
        return
    prev = conn.execute(
        "SELECT status FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s FOR UPDATE",
        (tenant_id, invoice_id),
    ).fetchone()
    if prev is None or prev["status"] not in from_statuses:
        return
    inv = conn.execute(
        """
        UPDATE core.invoices SET status = %s, version = version + 1, updated_at = %s
        WHERE tenant_id = %s AND invoice_id = %s
        RETURNING tenant_id, invoice_id, store_id, status, severity
        """,
        (to_status, now, tenant_id, invoice_id),
    ).fetchone()
    emit_invoice_status_changed(conn, previous_status=prev["status"], inv=inv, now=now, trace_id=trace_id)
    if note:
        conn.execute(
            """
            INSERT INTO core.audit_events
                (audit_id, tenant_id, actor_type, actor_id, action, resource_type, resource_id, data, created_at)
            VALUES (%s, %s, 'system', 'core-worker', 'invoice.rejected', 'invoice', %s, %s, %s)
            """,
            (new_id("aud"), tenant_id, invoice_id, Jsonb({"note": note}), now),
        )


def _set_link_status(conn: psycopg.Connection, escrow_id: str, status: str) -> dict[str, Any] | None:
    return conn.execute(
        "UPDATE core.escrow_links SET status = %s WHERE escrow_id = %s RETURNING approval_id",
        (status, escrow_id),
    ).fetchone()


def _supersede_creation_approval(conn: psycopg.Connection, link: dict[str, Any] | None, now: datetime) -> None:
    if link:
        conn.execute(
            "UPDATE core.approvals SET status = 'superseded', superseded_at = %s WHERE approval_id = %s AND status = 'active'",
            (now, link["approval_id"]),
        )


def release_held_escrow(conn: psycopg.Connection, gate_client: GateClientPort, *, tenant_id: str, purchase_order_id: str) -> None:
    """Release when the PO has a held escrow, an active escrow-channel approval of one of its invoices and a receipt."""
    row = conn.execute(
        """
        SELECT l.escrow_id, a.approval_id, g.goods_receipt_id
        FROM core.escrow_links l
        JOIN core.invoices i ON i.tenant_id = l.tenant_id AND i.purchase_order_id = l.purchase_order_id
        JOIN core.approvals a ON a.tenant_id = l.tenant_id AND a.invoice_id = i.invoice_id
            AND a.channel = 'escrow' AND a.status = 'active'
        JOIN core.goods_receipts g ON g.tenant_id = l.tenant_id AND g.purchase_order_id = l.purchase_order_id
        WHERE l.tenant_id = %s AND l.purchase_order_id = %s AND l.status = 'held'
        ORDER BY a.created_at DESC, g.confirmed_at DESC LIMIT 1
        """,
        (tenant_id, purchase_order_id),
    ).fetchone()
    if row is None:
        return
    res = gate_client.release_escrow(
        escrow_id=row["escrow_id"], approval_id=row["approval_id"], goods_receipt_id=row["goods_receipt_id"],
    )
    if "escrow_id" not in res:
        logger.warning("Gate refused release of %s: %s", row["escrow_id"], res.get("code"))


def handle_approval_created(conn: psycopg.Connection, gate_client: GateClientPort, *, event: dict[str, Any]) -> None:
    po = conn.execute(
        """
        SELECT i.purchase_order_id FROM core.approvals a
        JOIN core.invoices i ON i.tenant_id = a.tenant_id AND i.invoice_id = a.invoice_id
        WHERE a.tenant_id = %s AND a.approval_id = %s AND a.channel = 'escrow' AND i.purchase_order_id IS NOT NULL
        """,
        (event["tenant_id"], event["data"]["approval_id"]),
    ).fetchone()
    if po:
        release_held_escrow(conn, gate_client, tenant_id=event["tenant_id"], purchase_order_id=po["purchase_order_id"])


def handle_escrow_event(
    conn: psycopg.Connection, gate_client: GateClientPort, *, event: dict[str, Any], now: datetime,
) -> None:
    data, tid, trace = event["data"], event["tenant_id"], event.get("trace_id")
    escrow_id, source = data["escrow_id"], data.get("source_invoice_id")
    move = {"tenant_id": tid, "now": now, "trace_id": trace}
    if event["type"] == "escrow.held":
        _set_link_status(conn, escrow_id, "held")
        _move_invoice(conn, invoice_id=source, from_statuses=("blocked",), to_status="escrow_held", **move)
        release_held_escrow(conn, gate_client, tenant_id=tid, purchase_order_id=data["purchase_order_id"])
    elif event["type"] == "escrow.released":
        _set_link_status(conn, escrow_id, "released")
        release_id = data["release_invoice_id"]
        _move_invoice(
            conn, invoice_id=release_id, from_statuses=("approved", "scheduled", "escrow_held"), to_status="paid", **move,
        )
        conn.execute(
            "UPDATE core.approvals SET status = 'consumed' WHERE tenant_id = %s AND invoice_id = %s AND channel = 'escrow' AND status = 'active'",
            (tid, release_id),
        )
        if source != release_id:
            _move_invoice(
                conn, invoice_id=source, from_statuses=("escrow_held",), to_status="rejected", note=REPLACED_NOTE, **move,
            )
    elif event["type"] == "escrow.refunded":
        link = _set_link_status(conn, escrow_id, "refunded")
        _move_invoice(conn, invoice_id=source, from_statuses=("escrow_held",), to_status="rejected", **move)
        _supersede_creation_approval(conn, link, now)
    elif event["type"] == "escrow.failed":
        _supersede_creation_approval(conn, _set_link_status(conn, escrow_id, "failed"), now)


def refund_due_escrows_once(conn: psycopg.Connection, gate_client: GateClientPort, *, clock: Clock) -> int:
    """Refund held escrows whose PO was cancelled or whose expires_on has passed (core-worker owns both triggers)."""
    rows = conn.execute(
        """
        SELECT l.escrow_id, CASE WHEN po.status = 'cancelled' THEN 'ORDER_CANCELLED' ELSE 'EXPIRED' END AS reason
        FROM core.escrow_links l
        JOIN core.purchase_orders po ON po.tenant_id = l.tenant_id AND po.purchase_order_id = l.purchase_order_id
        WHERE l.status = 'held' AND (po.status = 'cancelled' OR l.expires_on < %s)
        """,
        (clock.today(),),
    ).fetchall()
    for row in rows:
        try:
            gate_client.refund_escrow(escrow_id=row["escrow_id"], reason=row["reason"])
        except UpstreamToolError:
            logger.warning("Escrow refund %s deferred: Gate unavailable", row["escrow_id"], exc_info=True)
    return len(rows)
