"""Application use cases for GET /m/sources, GET /m/digest, and the daily_digest agent tool."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

import psycopg

from core.merchant.application.bulk_eligibility import (
    bulk_candidate_invoices,
    compute_bulk_eligible_invoice_ids,
    evaluate_invoices_bounded,
)
from core.merchant.domain.digest import build_daily_digest
from core.merchant.domain.sources import build_sources_response
from core.tools.application.payments import payment_history
from core.tools.ports import GateClientPort, GateEvaluation, SimWorldToolPort


def _belongs_to_tenant(
    item: Mapping[str, Any],
    *,
    tenant_id: str,
    mailbox: str | None = None,
    wallet_id: str | None = None,
) -> bool:
    """Defensive tenant-ownership guard on upstream records returned by sim-world."""
    for key in ("tenant_id", "tenant_ref"):
        val = item.get(key)
        if val is not None and str(val) != tenant_id:
            return False
    if mailbox is not None and item.get("mailbox") is not None:
        if str(item["mailbox"]).strip().lower() != mailbox.strip().lower():
            return False
    if wallet_id is not None and item.get("wallet_id") is not None:
        if str(item["wallet_id"]) != wallet_id:
            return False
    return True


def list_merchant_sources(
    conn: psycopg.Connection,
    *,
    sim: SimWorldToolPort,
    tenant_id: str,
    role: str,
    store_ids: list[str] | None,
    source_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Read all raw untrusted inputs visible to the user (tenant RLS + store_manager scoping)."""
    is_store_scoped = role == "store_manager" or store_ids is not None
    allowed_stores = list(store_ids or [])
    truncated = False

    if is_store_scoped:
        msg_rows = conn.execute(
            """
            SELECT m.message_id, m.invoice_id, m.channel, m.external_message_id,
                   m.from_address, m.subject, m.body, m.received_at,
                   i.number, i.symbol, i.status, i.severity, i.store_id,
                   s.name AS store_name, v.name AS vendor_name
            FROM core.invoice_messages m
            JOIN core.invoices i ON i.tenant_id = m.tenant_id AND i.invoice_id = m.invoice_id
            LEFT JOIN core.stores s ON s.tenant_id = i.tenant_id AND s.store_id = i.store_id
            LEFT JOIN core.vendors v ON v.tenant_id = i.tenant_id AND v.vendor_id = i.vendor_id
            WHERE m.tenant_id = %s AND i.store_id IS NOT NULL AND i.store_id = ANY(%s)
            ORDER BY m.received_at DESC, m.message_id DESC
            """,
            (tenant_id, allowed_stores),
        ).fetchall()
        doc_rows = conn.execute(
            """
            SELECT d.document_id, d.format, d.filename, d.received_at,
                   i.invoice_id, i.source, i.invoice_type, i.untrusted,
                   i.number, i.symbol, i.status, i.severity, i.store_id,
                   s.name AS store_name, v.name AS vendor_name
            FROM core.invoices i
            JOIN core.invoice_documents d ON d.tenant_id = i.tenant_id AND d.document_id = i.document_id
            LEFT JOIN core.stores s ON s.tenant_id = i.tenant_id AND s.store_id = i.store_id
            LEFT JOIN core.vendors v ON v.tenant_id = i.tenant_id AND v.vendor_id = i.vendor_id
            WHERE i.tenant_id = %s AND i.store_id IS NOT NULL AND i.store_id = ANY(%s)
            ORDER BY d.received_at DESC, d.document_id DESC
            """,
            (tenant_id, allowed_stores),
        ).fetchall()
        sim_inbox: list[dict[str, Any]] = []
        sim_bills: list[dict[str, Any]] = []
        sim_chat_threads: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    else:
        msg_rows = conn.execute(
            """
            SELECT m.message_id, m.invoice_id, m.channel, m.external_message_id,
                   m.from_address, m.subject, m.body, m.received_at,
                   i.number, i.symbol, i.status, i.severity, i.store_id,
                   s.name AS store_name, v.name AS vendor_name
            FROM core.invoice_messages m
            JOIN core.invoices i ON i.tenant_id = m.tenant_id AND i.invoice_id = m.invoice_id
            LEFT JOIN core.stores s ON s.tenant_id = i.tenant_id AND s.store_id = i.store_id
            LEFT JOIN core.vendors v ON v.tenant_id = i.tenant_id AND v.vendor_id = i.vendor_id
            WHERE m.tenant_id = %s
            ORDER BY m.received_at DESC, m.message_id DESC
            """,
            (tenant_id,),
        ).fetchall()
        doc_rows = conn.execute(
            """
            SELECT d.document_id, d.format, d.filename, d.received_at,
                   i.invoice_id, i.source, i.invoice_type, i.untrusted,
                   i.number, i.symbol, i.status, i.severity, i.store_id,
                   s.name AS store_name, v.name AS vendor_name
            FROM core.invoices i
            JOIN core.invoice_documents d ON d.tenant_id = i.tenant_id AND d.document_id = i.document_id
            LEFT JOIN core.stores s ON s.tenant_id = i.tenant_id AND s.store_id = i.store_id
            LEFT JOIN core.vendors v ON v.tenant_id = i.tenant_id AND v.vendor_id = i.vendor_id
            WHERE i.tenant_id = %s
            ORDER BY d.received_at DESC, d.document_id DESC
            """,
            (tenant_id,),
        ).fetchall()

        sim_inbox = []
        sim_bills = []
        sim_chat_threads = []
        # Always load all 3 external source feeds for O/A so counts across all types stay exact
        # even when filtering by a single type (e.g. type=chat).
        tenant = conn.execute(
            "SELECT mailbox, wallet_id FROM core.tenants WHERE tenant_id = %s",
            (tenant_id,),
        ).fetchone()
        if tenant is not None:
            mailbox = tenant["mailbox"]
            wallet_id = tenant["wallet_id"]
            if hasattr(sim, "get_inbox_messages_with_status"):
                raw_inbox, inbox_trunc = sim.get_inbox_messages_with_status(mailbox=mailbox)
            else:
                raw_inbox, inbox_trunc = sim.get_inbox_messages(mailbox=mailbox), False
            sim_inbox = [
                m
                for m in raw_inbox
                if _belongs_to_tenant(m, tenant_id=tenant_id, mailbox=mailbox)
            ]
            if hasattr(sim, "get_bills_with_status"):
                raw_bills, bills_trunc = sim.get_bills_with_status(wallet_id=wallet_id)
            else:
                raw_bills, bills_trunc = sim.get_bills(wallet_id=wallet_id), False
            sim_bills = [
                b
                for b in raw_bills
                if _belongs_to_tenant(b, tenant_id=tenant_id, wallet_id=wallet_id)
            ]
            truncated = bool(inbox_trunc or bills_trunc)
        threads = sim.get_chat_threads(tenant_ref=tenant_id)
        for thr in threads:
            if not _belongs_to_tenant(thr, tenant_id=tenant_id):
                continue
            msgs = sim.get_chat_messages(thread_id=thr["thread_id"])
            owned_msgs = [m for m in msgs if _belongs_to_tenant(m, tenant_id=tenant_id)]
            sim_chat_threads.append((thr, owned_msgs))

    return build_sources_response(
        db_messages=msg_rows,
        db_invoice_docs=doc_rows,
        sim_inbox=sim_inbox,
        sim_bills=sim_bills,
        sim_chat_threads=sim_chat_threads,
        invoices_for_linking=doc_rows,
        source_type_filter=source_type,
        limit=limit,
        offset=offset,
        truncated=truncated,
    )


def compute_daily_digest(
    conn: psycopg.Connection,
    *,
    gate: GateClientPort,
    sim: SimWorldToolPort,
    tenant_id: str,
    target_date: date,
    as_of: datetime,
    due_days: int = 7,
    role: str = "owner",
    store_ids: list[str] | None = None,
    gate_eval_budget_seconds: float = 3.5,
    gate_eval_max_concurrency: int = 8,
) -> dict[str, Any]:
    """Read DB + Gate + Wallet and compute the business-day digest (shared by /m/digest and daily_digest tool)."""
    is_store_scoped = role == "store_manager" or store_ids is not None
    allowed_stores = list(store_ids) if is_store_scoped else None

    if allowed_stores is not None:
        invoices = conn.execute(
            """
            SELECT i.*, d.received_at, v.name AS vendor_name, s.name AS store_name,
                   EXISTS (
                       SELECT 1 FROM core.escrow_links l
                       WHERE l.tenant_id = i.tenant_id
                         AND l.purchase_order_id = i.purchase_order_id
                         AND l.status = 'held'
                   ) AS has_held_escrow,
                   (
                       SELECT a.method FROM core.approvals a
                       WHERE a.tenant_id = i.tenant_id AND a.invoice_id = i.invoice_id AND a.status = 'active'
                       ORDER BY a.created_at DESC LIMIT 1
                   ) AS approval_method
            FROM core.invoices i
            JOIN core.invoice_documents d ON d.tenant_id = i.tenant_id AND d.document_id = i.document_id
            LEFT JOIN core.vendors v ON v.tenant_id = i.tenant_id AND v.vendor_id = i.vendor_id
            LEFT JOIN core.stores s ON s.tenant_id = i.tenant_id AND s.store_id = i.store_id
            WHERE i.tenant_id = %s AND i.store_id IS NOT NULL AND i.store_id = ANY(%s)
            """,
            (tenant_id, allowed_stores),
        ).fetchall()
    else:
        invoices = conn.execute(
            """
            SELECT i.*, d.received_at, v.name AS vendor_name, s.name AS store_name,
                   EXISTS (
                       SELECT 1 FROM core.escrow_links l
                       WHERE l.tenant_id = i.tenant_id
                         AND l.purchase_order_id = i.purchase_order_id
                         AND l.status = 'held'
                   ) AS has_held_escrow,
                   (
                       SELECT a.method FROM core.approvals a
                       WHERE a.tenant_id = i.tenant_id AND a.invoice_id = i.invoice_id AND a.status = 'active'
                       ORDER BY a.created_at DESC LIMIT 1
                   ) AS approval_method
            FROM core.invoices i
            JOIN core.invoice_documents d ON d.tenant_id = i.tenant_id AND d.document_id = i.document_id
            LEFT JOIN core.vendors v ON v.tenant_id = i.tenant_id AND v.vendor_id = i.vendor_id
            LEFT JOIN core.stores s ON s.tenant_id = i.tenant_id AND s.store_id = i.store_id
            WHERE i.tenant_id = %s
            """,
            (tenant_id,),
        ).fetchall()

    mandate = conn.execute(
        """
        SELECT * FROM core.mandates
        WHERE tenant_id = %s
        ORDER BY version DESC
        LIMIT 1
        """,
        (tenant_id,),
    ).fetchone()

    history_today = payment_history(
        conn,
        gate=gate,
        tenant_id=tenant_id,
        store_ids=allowed_stores,
        inp={"from": target_date, "to": target_date},
    )
    history_all = payment_history(
        conn,
        gate=gate,
        tenant_id=tenant_id,
        store_ids=allowed_stores,
        inp={"from": date.min, "to": date.max},
    )
    paid_invoice_ids = {p["invoice_id"] for p in history_all["payments"]}

    # One bounded concurrent Gate evaluation pass shared across blocked reasons AND P2 bulk eligibility.
    blocked_ids = [inv["invoice_id"] for inv in invoices if inv.get("status") == "blocked"]
    bulk_candidates = bulk_candidate_invoices(
        conn, tenant_id=tenant_id, invoices=invoices, mandate=mandate
    )
    bulk_candidate_ids = [inv["invoice_id"] for inv in bulk_candidates]

    eval_cache: dict[str, GateEvaluation] = {}
    evaluate_invoices_bounded(
        gate,
        tenant_id=tenant_id,
        invoice_ids=[*blocked_ids, *bulk_candidate_ids],
        budget_seconds=gate_eval_budget_seconds,
        max_concurrency=gate_eval_max_concurrency,
        cache=eval_cache,
    )

    gate_reasons_by_invoice: dict[str, list[dict[str, Any]]] = {}
    for inv_id in blocked_ids:
        ev = eval_cache.get(inv_id)
        if ev is not None and ev.reasons:
            gate_reasons_by_invoice[inv_id] = list(ev.reasons)

    # P2: compute the bulk-approvable list reusing eval_cache (zero duplicate Gate calls).
    bulk_eligible_ids = compute_bulk_eligible_invoice_ids(
        conn,
        gate=gate,
        tenant_id=tenant_id,
        invoices=invoices,
        mandate=mandate,
        precomputed_evals=eval_cache,
        budget_seconds=gate_eval_budget_seconds,
        max_concurrency=gate_eval_max_concurrency,
    )

    wallet_balance: dict[str, Any] | None = None
    if not is_store_scoped:
        tenant = conn.execute(
            "SELECT wallet_id FROM core.tenants WHERE tenant_id = %s",
            (tenant_id,),
        ).fetchone()
        if tenant is not None:
            wallet_balance = sim.get_wallet_balance(wallet_id=tenant["wallet_id"])

    return build_daily_digest(
        target_date=target_date,
        as_of=as_of,
        due_days=due_days,
        role=role,
        invoices=invoices,
        payments_today=history_today["payments"],
        paid_invoice_ids=paid_invoice_ids,
        gate_reasons_by_invoice=gate_reasons_by_invoice,
        bulk_eligible_ids=bulk_eligible_ids,
        mandate=mandate,
        wallet_balance=wallet_balance,
    )
