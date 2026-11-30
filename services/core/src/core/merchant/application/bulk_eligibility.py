"""Shared server-side bulk approval eligibility (P2) with bounded concurrent Gate evaluation.

Uses the exact same eligibility rules as POST /m/approval-batches:preview:
1. Active mandate check + pure invoice bulk_exclusion(inv, mandate)
2. Latest completed investigation job in core.jobs exists for the invoice (batched SQL)
3. Payment Gate POST /gate/evaluate (channel != escrow, !verification_required,
   decision != DENY, payee_account_id != None, 'bulk' in allowed_methods) evaluated
   concurrently within a single wall-clock budget from config and cached per request.
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import date
from typing import Any

import psycopg

from core.merchant.domain.bulk_approval import bulk_exclusion
from core.tools.ports import GateClientPort, GateEvaluation, UpstreamToolError


def _due_date(value: date | str | None) -> date | None:
    if value is None:
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(value)


def completed_job_invoice_ids(
    conn: psycopg.Connection, tenant_id: str, invoice_ids: Sequence[str]
) -> set[str]:
    """Return the subset of invoice_ids that have at least one completed investigation job."""
    ids = list(dict.fromkeys(invoice_ids))
    if not ids:
        return set()
    rows = conn.execute(
        """
        SELECT DISTINCT invoice_id FROM core.jobs
        WHERE tenant_id = %s AND invoice_id = ANY(%s) AND status = 'completed'
        """,
        (tenant_id, ids),
    ).fetchall()
    return {r["invoice_id"] for r in rows}


def evaluate_invoices_bounded(
    gate: GateClientPort,
    *,
    tenant_id: str,
    invoice_ids: Sequence[str],
    budget_seconds: float = 3.5,
    max_concurrency: int = 8,
    cache: dict[str, GateEvaluation] | None = None,
) -> dict[str, GateEvaluation]:
    """Evaluate missing invoice_ids concurrently within a hard wall-clock budget and cache results."""
    results: dict[str, GateEvaluation] = cache if cache is not None else {}
    missing = [inv_id for inv_id in dict.fromkeys(invoice_ids) if inv_id not in results]
    if not missing:
        return results

    workers = max(1, min(int(max_concurrency), len(missing)))
    budget = max(0.05, float(budget_seconds))
    deadline = time.monotonic() + budget
    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        future_to_id = {
            pool.submit(gate.evaluate_invoice, invoice_id=inv_id, tenant_id=tenant_id): inv_id
            for inv_id in missing
        }
        remaining = max(0.0, deadline - time.monotonic())
        done, not_done = wait(future_to_id.keys(), timeout=remaining)
        if not_done:
            for fut in not_done:
                fut.cancel()
            raise UpstreamToolError(
                "UPSTREAM_TIMEOUT",
                f"gate /evaluate exceeded {budget:.1f}s budget ({len(not_done)}/{len(missing)} pending)",
            )
        for fut in done:
            inv_id = future_to_id[fut]
            results[inv_id] = fut.result()
    finally:
        # Never block past the budget waiting for slow worker threads.
        pool.shutdown(wait=False, cancel_futures=True)
    return results


def gate_eval_exclusion(ev: GateEvaluation) -> str | None:
    """Apply the exact Payment Gate checks from POST /m/approval-batches:preview."""
    if ev.channel == "escrow":
        return "NOT_BULK_APPROVABLE"
    if ev.verification_required:
        return "VERIFICATION_REQUIRED"
    if ev.decision == "DENY" or ev.payee_account_id is None or "bulk" not in ev.allowed_methods:
        return "GATE_DENIED"
    return None


def bulk_candidate_invoices(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    invoices: Sequence[Mapping[str, Any]] | None = None,
    mandate: Mapping[str, Any] | None = None,
) -> list[Mapping[str, Any]]:
    """Return pending_approval invoices sorted deterministically that pass mandate + completed-job checks."""
    active_mandate = (
        mandate
        if mandate is not None
        else conn.execute(
            "SELECT * FROM core.mandates WHERE tenant_id = %s ORDER BY version DESC LIMIT 1",
            (tenant_id,),
        ).fetchone()
    )
    if active_mandate is None or active_mandate.get("mode") == "review_only":
        return []

    if invoices is None:
        rows: Sequence[Mapping[str, Any]] = conn.execute(
            """
            SELECT i.*, EXISTS (
                SELECT 1 FROM core.escrow_links l
                WHERE l.tenant_id = i.tenant_id
                  AND l.purchase_order_id = i.purchase_order_id
                  AND l.status = 'held'
            ) AS has_held_escrow
            FROM core.invoices i
            WHERE i.tenant_id = %s AND i.status = 'pending_approval'
            """,
            (tenant_id,),
        ).fetchall()
    else:
        rows = [inv for inv in invoices if inv.get("status") == "pending_approval"]

    mandate_dict = dict(active_mandate)
    passed_pure = [inv for inv in rows if bulk_exclusion(dict(inv), mandate_dict) is None]
    if not passed_pure:
        return []

    completed = completed_job_invoice_ids(conn, tenant_id, [inv["invoice_id"] for inv in passed_pure])
    candidates = [inv for inv in passed_pure if inv["invoice_id"] in completed]
    return sorted(
        candidates,
        key=lambda r: (
            _due_date(r.get("due_on")) is None,
            _due_date(r.get("due_on")) or date.max,
            r["invoice_id"],
        ),
    )


def compute_bulk_eligible_invoice_ids(
    conn: psycopg.Connection,
    *,
    gate: GateClientPort,
    tenant_id: str,
    invoices: Sequence[Mapping[str, Any]] | None = None,
    mandate: Mapping[str, Any] | None = None,
    precomputed_evals: Mapping[str, GateEvaluation] | None = None,
    budget_seconds: float = 3.5,
    max_concurrency: int = 8,
    limit: int = 200,
) -> list[str]:
    """Compute the deterministic server-owned list of bulk-approvable invoice IDs (P2)."""
    candidates = bulk_candidate_invoices(
        conn, tenant_id=tenant_id, invoices=invoices, mandate=mandate
    )
    if not candidates:
        return []

    eval_cache: dict[str, GateEvaluation] = dict(precomputed_evals) if precomputed_evals else {}
    evaluate_invoices_bounded(
        gate,
        tenant_id=tenant_id,
        invoice_ids=[inv["invoice_id"] for inv in candidates],
        budget_seconds=budget_seconds,
        max_concurrency=max_concurrency,
        cache=eval_cache,
    )

    eligible: list[str] = []
    for inv in candidates:
        ev = eval_cache.get(inv["invoice_id"])
        if ev is not None and gate_eval_exclusion(ev) is None:
            eligible.append(inv["invoice_id"])
            if len(eligible) >= limit:
                break
    return eligible
