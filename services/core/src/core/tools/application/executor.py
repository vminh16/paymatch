"""Read-only tool executor for /internal/tools/{tool_id}:invoke with provenance and audit persistence."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import timedelta
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from core.merchant.application.order_context import purchase_order_visible
from core.merchant.application.agent_memory import memory_references
from core.merchant.application.digest_queries import compute_daily_digest
from core.merchant.application.serializers import (
    build_full_invoice,
    fmt_date,
    fmt_ts,
)
from core.persistence.contract_items import find_active_contract_item
from core.risk.domain.aggregation import invoice_account_match, invoice_account_numbers
from core.shared.clock import Clock, SystemClock
from core.shared.errors import ProblemError
from core.shared.hashing import (
    hash_account_indicator,
    hash_merchant_id_indicator,
    hash_phone_indicator,
    hash_tax_id_indicator,
)
from core.shared.ids import new_id
from core.risk.domain.aggregation import REASON_CODE_RULES
from core.tools.application.invoice_search import search_invoices
from core.tools.application.payments import payment_history
from core.tools.application.price_trend import price_trend
from core.tools.domain.calculations import (
    auto_pay_remaining_vnd,
    compute_price_check_item,
    compute_three_way_match,
    compute_utility_baseline,
    summarize_utility_readings,
    fmt_dec6,
)
from core.tools.domain.projections import (
    build_supervisor_invoice_summary,
    is_about_invoice,
    is_relevant_chat_thread,
    is_relevant_inbox_message,
)
from core.tools.domain.registry import V1_TOOL_SPECS
from core.tools.ports import GateClientPort, SimWorldToolPort, UpstreamToolError


@dataclass(frozen=True)
class ToolContext:
    tenant_id: str
    job_id: str
    attempt: int
    bot_id: str
    invoice_id: str | None
    store_ids: list[str] | None
    purchase_order_id: str | None = None
    enforce_invoice_focus: bool = False


def _get_invoice(conn: psycopg.Connection, tenant_id: str, invoice_id: str | None) -> dict[str, Any] | None:
    if not invoice_id:
        return None
    return conn.execute(
        "SELECT * FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s",
        (tenant_id, invoice_id),
    ).fetchone()


def _bind_requested_invoice(conn: psycopg.Connection, ctx: ToolContext, requested: str | None) -> ToolContext:
    """Run the tool on the invoice a question names, only after the visibility rule used to open the conversation."""
    target = requested or ctx.invoice_id
    if target is None:
        return ctx
    inv = _get_invoice(conn, ctx.tenant_id, target)
    if (ctx.invoice_id is not None and target != ctx.invoice_id) or inv is None or (
        ctx.store_ids is not None and inv.get("store_id") not in ctx.store_ids
    ):
        raise UpstreamToolError("NOT_FOUND", "Invoice not found or not visible to this user.")
    return replace(ctx, invoice_id=target)


def _require_invoice(inv: dict[str, Any] | None, tool_id: str) -> dict[str, Any]:
    """A check that needs an invoice must say it has none instead of reporting an empty, negative result."""
    if inv is None:
        raise UpstreamToolError("INVALID_INPUT", f"Tool '{tool_id}' needs an invoice; none is bound to this job.")
    return inv


def _require_vendor_scope(*values: Any) -> None:
    if not any(values):
        raise UpstreamToolError("INVALID_INPUT", "vendor_id or purchase_order_id is required when no invoice is bound.")


def _get_tenant(conn: psycopg.Connection, tenant_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM core.tenants WHERE tenant_id = %s", (tenant_id,)
    ).fetchone()
    if row is None:
        raise ProblemError(404, "NOT_FOUND", "Tenant not found", f"Tenant {tenant_id} not found.")
    return row


def _collect_invoice_indicator_pairs(
    conn: psycopg.Connection, inv: dict[str, Any]
) -> list[tuple[str, str]]:
    """Collect (kind, sha256_value_hash) indicators for an invoice (I8: always 64-char sha256 hex, never raw)."""
    pairs: list[tuple[str, str]] = []
    tid = inv["tenant_id"]
    seller_tax = (inv.get("seller_tax_id") or "").strip()
    if seller_tax:
        pairs.append(("tax_id", hash_tax_id_indicator(seller_tax)))

    untrusted = inv.get("untrusted") or {}
    # Seller phone printed on the XML links a not-yet-registered fraudster to other tenants' vendors (F3, TRAP_02).
    seller_phone = (untrusted.get("seller_phone") or {}).get("text")
    if seller_phone and any(ch.isdigit() for ch in seller_phone):
        pairs.append(("phone", hash_phone_indicator(seller_phone)))
    bank_accounts = list(untrusted.get("bank_accounts") or [])
    if not bank_accounts and untrusted.get("seller_bank_account"):
        bank_accounts = [untrusted["seller_bank_account"]]

    # Also check bank accounts from vendor registry to obtain bank_code when XML only has bank_name
    vendor_accounts = []
    if inv.get("vendor_id"):
        vendor_accounts = conn.execute(
            """
            SELECT kind, bank_code, bank_name, account_number, merchant_id FROM core.vendor_accounts
            WHERE tenant_id = %s AND vendor_id = %s AND status IN ('verified', 'escrow_only')
            """,
            (tid, inv["vendor_id"]),
        ).fetchall()
        vrow = conn.execute(
            "SELECT phone_on_file FROM core.vendors WHERE tenant_id = %s AND vendor_id = %s",
            (tid, inv["vendor_id"]),
        ).fetchone()
        if vrow and vrow.get("phone_on_file"):
            pairs.append(("phone", hash_phone_indicator(vrow["phone_on_file"])))

    # Nit 2: derive bank_name -> bank_code mappings dynamically from seeded tenant vendor_accounts (no hard-coded demo banks)
    tenant_banks = conn.execute(
        """
        SELECT DISTINCT bank_code, bank_name
        FROM core.vendor_accounts
        WHERE tenant_id = %s AND bank_code IS NOT NULL
        """,
        (tid,),
    ).fetchall()
    bank_name_to_code: dict[str, str] = {}
    known_bank_codes: list[str] = []
    for tb in tenant_banks:
        bc = (tb.get("bank_code") or "").strip()
        bn = (tb.get("bank_name") or "").strip().lower()
        if bc:
            if bc not in known_bank_codes:
                known_bank_codes.append(bc)
            if bn:
                bank_name_to_code[bn] = bc

    for ba in bank_accounts:
        acc_num = (ba.get("number") or "").strip()
        if not acc_num:
            continue
        bname = (ba.get("bank_name") or "").strip().lower()
        code = bank_name_to_code.get(bname)
        if code:
            pairs.append(("account_hash", hash_account_indicator(code, acc_num)))
        else:
            for bc in known_bank_codes:
                pairs.append(("account_hash", hash_account_indicator(bc, acc_num)))
        # Also match raw account number hash in case indicator stored raw
        pairs.append(("account_hash", hash_account_indicator("", acc_num)))

    for va in vendor_accounts:
        if va.get("bank_code") and va.get("account_number"):
            pairs.append(("account_hash", hash_account_indicator(va["bank_code"], va["account_number"])))
        elif va.get("kind") == "card_merchant" and va.get("merchant_id"):
            pairs.append(("merchant_id", hash_merchant_id_indicator(va["merchant_id"])))

    return list(dict.fromkeys(pairs))


def invoke_tool(
    conn: psycopg.Connection,
    *,
    tool_id: str,
    raw_input: dict[str, Any],
    ctx: ToolContext,
    sim_world: SimWorldToolPort,
    gate_client: GateClientPort,
    clock: Clock | None = None,
    lease_guard: Callable[[psycopg.Connection], None] | None = None,
    utility_outlier_ratio: Decimal = Decimal("1.5"),
    requested_invoice_id: str | None = None,
    gate_eval_budget_seconds: float = 3.5,
    gate_eval_max_concurrency: int = 8,
    memory_limit: int = 5,
) -> dict[str, Any]:
    """Validate input, execute read-only tool handler, record tool_calls row, and return ToolResult."""
    spec = V1_TOOL_SPECS.get(tool_id)
    if spec is None:
        raise ProblemError(404, "NOT_FOUND", "Unknown tool", f"Tool '{tool_id}' does not exist.")

    try:
        parsed_in = spec.input_model.model_validate(raw_input)
    except ValidationError as exc:
        raise ProblemError(
            status=400,
            code="VALIDATION_FAILED",
            title="Invalid tool input",
            detail=f"Input for tool '{tool_id}' failed schema validation.",
            errors=[
                {
                    "field": ".".join(str(p) for p in e.get("loc", [])) or "input",
                    "code": e.get("type", "invalid"),
                    "detail": e.get("msg", ""),
                }
                for e in exc.errors()
            ],
        ) from exc

    clk = clock or SystemClock()
    tool_call_id = new_id("tcl")
    provenance = spec.default_provenance
    error_obj: dict[str, Any] | None = None
    output_data: dict[str, Any] = {}

    try:
        output_data = _dispatch_tool(
            conn,
            tool_id=tool_id,
            inp=parsed_in.model_dump(mode="python", by_alias=True),
            ctx=_bind_requested_invoice(conn, ctx, requested_invoice_id),
            sim_world=sim_world,
            gate_client=gate_client,
            clock=clk,
            utility_outlier_ratio=utility_outlier_ratio,
            gate_eval_budget_seconds=gate_eval_budget_seconds,
            gate_eval_max_concurrency=gate_eval_max_concurrency,
            memory_limit=memory_limit,
        )
    except UpstreamToolError as exc:
        # B1: preserve confirmed partial hits (e.g. SIMO listed=True before a later indicator errored)
        output_data = dict(exc.partial_output) if exc.partial_output else {}
        error_obj = {"code": exc.code, "detail": exc.detail}

    with conn.transaction():
        if lease_guard is not None:
            lease_guard(conn)
        conn.execute(
            """
            INSERT INTO core.tool_calls (
                tool_call_id, tenant_id, job_id, attempt, bot_id, tool_id,
                input, output, provenance, error, created_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                tool_call_id,
                ctx.tenant_id,
                ctx.job_id,
                ctx.attempt,
                ctx.bot_id,
                tool_id,
                Jsonb(raw_input),
                Jsonb(output_data),
                provenance,
                Jsonb(error_obj) if error_obj is not None else None,
                clk.now(),
            ),
        )

    return {
        "data": output_data,
        "provenance": provenance,
        "evidence_ref": tool_call_id,
        "error": error_obj,
    }


def _dispatch_tool(
    conn: psycopg.Connection,
    *,
    tool_id: str,
    inp: dict[str, Any],
    ctx: ToolContext,
    sim_world: SimWorldToolPort,
    gate_client: GateClientPort,
    clock: Clock,
    utility_outlier_ratio: Decimal = Decimal("1.5"),
    gate_eval_budget_seconds: float = 3.5,
    gate_eval_max_concurrency: int = 8,
    memory_limit: int = 5,
) -> dict[str, Any]:
    tid = ctx.tenant_id
    inv = _get_invoice(conn, tid, ctx.invoice_id)
    if tool_id == "bot_memory":
        subject = inv
        if ctx.purchase_order_id:
            subject = conn.execute(
                "SELECT vendor_id, store_id FROM core.purchase_orders WHERE tenant_id = %s AND purchase_order_id = %s",
                (tid, ctx.purchase_order_id),
            ).fetchone()
        if not subject or (ctx.store_ids is not None and subject["store_id"] not in ctx.store_ids):
            return {"memories": []}
        return {"memories": memory_references(
            conn, tenant_id=tid, bot_ids=[ctx.bot_id], vendor_id=subject["vendor_id"], store_id=subject["store_id"],
            allowed_stores=ctx.store_ids, now=clock.now(), limit=memory_limit,
        )}
    is_investigation = ctx.invoice_id is not None
    po_id = inp.get("purchase_order_id")
    if ctx.purchase_order_id and tool_id in {"purchase_orders", "goods_receipts", "payables_ledger", "invoices"}:
        if po_id and po_id != ctx.purchase_order_id:
            raise UpstreamToolError("NOT_FOUND", "Purchase order not found.")
        po_id = ctx.purchase_order_id
    if is_investigation and tool_id in {"invoices", "payables_ledger"}:
        po_id = None
    if not is_investigation and po_id and tool_id in {"purchase_orders", "goods_receipts", "payables_ledger", "invoices"}:
        if not purchase_order_visible(conn, tid, po_id, ctx.store_ids):
            raise UpstreamToolError("NOT_FOUND", "Purchase order not found or not visible to this user.")

    # ---- 1. invoices (I6: bind strictly to job invoice/vendor on investigations) ----
    if tool_id == "invoices":
        req_ids = inp.get("invoice_ids")
        if is_investigation:
            if inv is None:
                rows = []
            elif not inv.get("vendor_id"):
                # Vendor-less investigation: ONLY the job's own invoice is accessible!
                if req_ids and inv["invoice_id"] not in req_ids:
                    rows = []
                else:
                    rows = [inv]
            elif req_ids:
                rows = conn.execute(
                    """
                    SELECT * FROM core.invoices
                    WHERE tenant_id = %s AND invoice_id = ANY(%s) AND vendor_id = %s
                      AND (%s::text[] IS NULL OR store_id = ANY(%s))
                    """,
                    (tid, req_ids, inv["vendor_id"], ctx.store_ids, ctx.store_ids),
                ).fetchall()
            else:
                rows = [inv]
        elif po_id:
            rows = conn.execute(
                """SELECT * FROM core.invoices WHERE tenant_id = %s AND purchase_order_id = %s
                AND (%s::text[] IS NULL OR store_id = ANY(%s))""",
                (tid, po_id, ctx.store_ids, ctx.store_ids),
            ).fetchall()
        elif req_ids:
            clauses = ["tenant_id = %s", "invoice_id = ANY(%s)"]
            params: list[Any] = [tid, req_ids]
            if ctx.store_ids is not None:
                clauses.append("store_id = ANY(%s)")
                params.append(ctx.store_ids)
            rows = conn.execute(
                f"SELECT * FROM core.invoices WHERE {' AND '.join(clauses)}",
                params,
            ).fetchall()
        else:
            raise UpstreamToolError("INVALID_INPUT", "invoice_ids is required when no invoice is bound.")
        return {"invoices": [build_full_invoice(conn, r) for r in rows]}

    # ---- 2. vendor_contracts (I6: bind to job vendor during investigations) ----
    if tool_id == "vendor_contracts":
        if is_investigation:
            vid = inv["vendor_id"] if inv else None
            if inp.get("vendor_id") and inp["vendor_id"] != vid:
                return {"contracts": []}
        else:
            vid = inp.get("vendor_id")
            _require_vendor_scope(vid)
        if not vid:
            return {"contracts": []}
        c_rows = conn.execute(
            """
            SELECT contract_id, vendor_id, valid_from, valid_to
            FROM core.vendor_contracts
            WHERE tenant_id = %s AND vendor_id = %s AND status = 'active'
            ORDER BY valid_from DESC
            """,
            (tid, vid),
        ).fetchall()
        contracts = []
        for c in c_rows:
            items = conn.execute(
                """
                SELECT item_id, sku, name, base_unit, pack_spec, pack_qty, unit_price, vat_rate
                FROM core.contract_items
                WHERE tenant_id = %s AND contract_id = %s
                ORDER BY item_id ASC
                """,
                (tid, c["contract_id"]),
            ).fetchall()
            contracts.append(
                {
                    "contract_id": c["contract_id"],
                    "vendor_id": c["vendor_id"],
                    "valid_from": fmt_date(c["valid_from"]),
                    "valid_to": fmt_date(c["valid_to"]),
                    "items": [dict(it) for it in items],
                }
            )
        return {"contracts": contracts}

    # ---- 3. price_check (I6: restrict contract lookup strictly to invoice vendor) ----
    if tool_id == "price_check":
        inv = _require_invoice(inv, tool_id)
        vid = inv.get("vendor_id")
        if not vid:
            return {"items": []}
        results = []
        for m in inp["mappings"]:
            line = conn.execute(
                """
                SELECT line_id, name, unit, quantity, unit_price, amount_vnd
                FROM core.invoice_lines
                WHERE tenant_id = %s AND invoice_id = %s AND line_id = %s
                """,
                (tid, inv["invoice_id"], m["line_id"]),
            ).fetchone()
            if line is None:
                continue
            ci = find_active_contract_item(conn, tenant_id=tid, vendor_id=vid, sku=m["sku"])
            if ci is None:
                continue
            line_name = line["name"]["text"] if isinstance(line["name"], dict) else str(line["name"])
            line_unit = (
                line["unit"]["text"]
                if isinstance(line["unit"], dict)
                else (str(line["unit"]) if line["unit"] else None)
            )
            results.append(
                compute_price_check_item(
                    line_id=line["line_id"],
                    sku=ci["sku"],
                    contract_item_id=ci["item_id"],
                    line_name=line_name,
                    line_unit=line_unit,
                    line_quantity=line["quantity"],
                    line_unit_price=line["unit_price"],
                    line_amount_vnd=line["amount_vnd"],
                    base_unit=ci["base_unit"],
                    pack_qty_contract_str=ci["pack_qty"],
                    unit_price_contract_str=ci["unit_price"],
                    pack_spec=ci.get("pack_spec") or "",
                )
            )
        return {"items": results}

    # ---- 4. price_history ----
    if tool_id == "price_history":
        sku = inp["sku"]
        clauses = [
            "il.tenant_id = %s",
            "il.item_code->>'text' = %s",
            "i.issued_on IS NOT NULL",
            "il.quantity IS NOT NULL",
            "il.unit_price IS NOT NULL",
        ]
        params = [tid, sku]
        if is_investigation:
            if not inv or not inv.get("vendor_id"):
                return {"sku": sku, "points": []}
            clauses.append("i.vendor_id = %s")
            params.append(inv["vendor_id"])
        if ctx.store_ids is not None:
            clauses.append("i.store_id = ANY(%s)")
            params.append(ctx.store_ids)
        rows = conn.execute(
            f"""
            SELECT i.invoice_id, i.issued_on, il.quantity, il.unit_price
            FROM core.invoice_lines il
            JOIN core.invoices i ON i.tenant_id = il.tenant_id AND i.invoice_id = il.invoice_id
            WHERE {' AND '.join(clauses)}
            ORDER BY i.issued_on DESC
            LIMIT 24
            """,
            params,
        ).fetchall()
        return {
            "sku": sku,
            "points": [
                {
                    "invoice_id": r["invoice_id"],
                    "issued_on": fmt_date(r["issued_on"]),
                    "quantity": r["quantity"],
                    "unit_price": r["unit_price"],
                }
                for r in rows
            ],
        }

    # ---- 5. purchase_orders (I6: bind strictly to job vendor during investigations) ----
    if tool_id == "purchase_orders":
        po_id = inp.get("purchase_order_id")
        if is_investigation:
            vid = inv["vendor_id"] if inv else None
            if not vid or (inp.get("vendor_id") and inp["vendor_id"] != vid):
                return {"purchase_orders": []}
            if po_id:
                rows = conn.execute(
                    """
                    SELECT * FROM core.purchase_orders
                    WHERE tenant_id = %s AND purchase_order_id = %s AND vendor_id = %s
                      AND (%s::text[] IS NULL OR store_id = ANY(%s))
                    """,
                    (tid, po_id, vid, ctx.store_ids, ctx.store_ids),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM core.purchase_orders
                    WHERE tenant_id = %s AND vendor_id = %s
                      AND (%s::text[] IS NULL OR store_id = ANY(%s))
                    ORDER BY created_at DESC LIMIT 20
                    """,
                    (tid, vid, ctx.store_ids, ctx.store_ids),
                ).fetchall()
        else:
            vid = inp.get("vendor_id")
            _require_vendor_scope(vid, po_id)
            clauses = ["tenant_id = %s"]
            params = [tid]
            if ctx.store_ids is not None:
                clauses.append("store_id = ANY(%s)")
                params.append(ctx.store_ids)
            if po_id:
                clauses.append("purchase_order_id = %s")
                params.append(po_id)
                rows = conn.execute(
                    f"SELECT * FROM core.purchase_orders WHERE {' AND '.join(clauses)}",
                    params,
                ).fetchall()
            elif vid:
                clauses.append("vendor_id = %s")
                params.append(vid)
                rows = conn.execute(
                    f"SELECT * FROM core.purchase_orders WHERE {' AND '.join(clauses)} ORDER BY created_at DESC LIMIT 20",
                    params,
                ).fetchall()
            else:
                rows = []
        return {
            "purchase_orders": [
                {
                    "purchase_order_id": r["purchase_order_id"],
                    "vendor_id": r["vendor_id"],
                    "store_id": r["store_id"],
                    "lines": list(r["lines"]),
                    "total_vnd": int(r["total_vnd"]),
                    "status": r["status"],
                    "created_by": r["created_by"],
                    "created_at": fmt_ts(r["created_at"]),
                }
                for r in rows
            ]
        }

    # ---- 6. goods_receipts (I6: bind strictly to job vendor during investigations) ----
    if tool_id == "goods_receipts":
        po_id = inp.get("purchase_order_id")
        if is_investigation:
            vid = inv["vendor_id"] if inv else None
            if not vid or (inp.get("vendor_id") and inp["vendor_id"] != vid):
                return {"goods_receipts": []}
            if po_id:
                rows = conn.execute(
                    """
                    SELECT g.* FROM core.goods_receipts g
                    JOIN core.purchase_orders p
                      ON p.tenant_id = g.tenant_id AND p.purchase_order_id = g.purchase_order_id
                    WHERE g.tenant_id = %s AND g.purchase_order_id = %s AND p.vendor_id = %s
                      AND (%s::text[] IS NULL OR g.store_id = ANY(%s))
                    ORDER BY g.confirmed_at DESC
                    """,
                    (tid, po_id, vid, ctx.store_ids, ctx.store_ids),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT g.* FROM core.goods_receipts g
                    JOIN core.purchase_orders p
                      ON p.tenant_id = g.tenant_id AND p.purchase_order_id = g.purchase_order_id
                    WHERE g.tenant_id = %s AND p.vendor_id = %s
                      AND (%s::text[] IS NULL OR g.store_id = ANY(%s))
                    ORDER BY g.confirmed_at DESC LIMIT 20
                    """,
                    (tid, vid, ctx.store_ids, ctx.store_ids),
                ).fetchall()
        else:
            vid = inp.get("vendor_id")
            _require_vendor_scope(vid, po_id)
            clauses = ["g.tenant_id = %s"]
            params = [tid]
            if ctx.store_ids is not None:
                clauses.append("g.store_id = ANY(%s)")
                params.append(ctx.store_ids)
            if po_id:
                clauses.append("g.purchase_order_id = %s")
                params.append(po_id)
                rows = conn.execute(
                    f"SELECT g.* FROM core.goods_receipts g WHERE {' AND '.join(clauses)} ORDER BY g.confirmed_at DESC",
                    params,
                ).fetchall()
            elif vid:
                clauses.append("p.vendor_id = %s")
                params.append(vid)
                rows = conn.execute(
                    f"""
                    SELECT g.* FROM core.goods_receipts g
                    JOIN core.purchase_orders p
                      ON p.tenant_id = g.tenant_id AND p.purchase_order_id = g.purchase_order_id
                    WHERE {' AND '.join(clauses)}
                    ORDER BY g.confirmed_at DESC LIMIT 20
                    """,
                    params,
                ).fetchall()
            else:
                rows = []
        return {
            "goods_receipts": [
                {
                    "goods_receipt_id": r["goods_receipt_id"],
                    "purchase_order_id": r["purchase_order_id"],
                    "store_id": r["store_id"],
                    "lines": list(r["lines"]),
                    "confirmed_by": r["confirmed_by"],
                    "confirmed_at": fmt_ts(r["confirmed_at"]),
                }
                for r in rows
            ]
        }

    # ---- 7. payables_ledger (I6: bind to job vendor during investigations) ----
    if tool_id == "payables_ledger":
        if is_investigation:
            vid = inv["vendor_id"] if inv else None
            if not vid or (inp.get("vendor_id") and inp["vendor_id"] != vid):
                return {"entries": []}
        else:
            vid = inp.get("vendor_id")
            _require_vendor_scope(vid, po_id)
        if not vid and not po_id:
            return {"entries": []}
        p_rows = conn.execute(
            """
            SELECT invoice_id, vendor_id, symbol, number, issued_on, due_on, amount_vnd, status, paid_at
            FROM core.payables
            WHERE tenant_id = %s AND vendor_id = %s
            ORDER BY issued_on DESC NULLS LAST LIMIT 50
            """,
            (tid, vid),
        ).fetchall() if ctx.store_ids is None and not po_id else []
        i_rows = conn.execute(
            f"""
            SELECT invoice_id, vendor_id, symbol, number, issued_on, due_on,
                   COALESCE(total_vnd, 0) AS amount_vnd, status, NULL::timestamptz AS paid_at
            FROM core.invoices
            WHERE tenant_id = %s AND {"purchase_order_id" if po_id else "vendor_id"} = %s
              AND (%s::text[] IS NULL OR store_id = ANY(%s))
            ORDER BY issued_on DESC NULLS LAST LIMIT 50
            """,
            (tid, po_id or vid, ctx.store_ids, ctx.store_ids),
        ).fetchall()
        seen: set[str] = set()
        entries = []
        for r in [*p_rows, *i_rows]:
            if r["invoice_id"] in seen:
                continue
            seen.add(r["invoice_id"])
            entries.append(
                {
                    "invoice_id": r["invoice_id"],
                    "vendor_id": r["vendor_id"],
                    "symbol": r["symbol"],
                    "number": r["number"],
                    "issued_on": fmt_date(r["issued_on"]),
                    "due_on": fmt_date(r["due_on"]),
                    "amount_vnd": int(r["amount_vnd"]),
                    "status": r["status"],
                    "paid_at": fmt_ts(r["paid_at"]),
                    # Code-computed so a bot never mistakes the invoice under investigation for an earlier copy of it.
                    **({"is_this_invoice": r["invoice_id"] == inv["invoice_id"]} if inv else {}),
                }
            )
        return {"entries": entries}

    # ---- 8. three_way_match ----
    if tool_id == "three_way_match":
        inv = _require_invoice(inv, tool_id)
        inv_lines = conn.execute(
            """
            SELECT line_id, kind, item_code, quantity
            FROM core.invoice_lines
            WHERE tenant_id = %s AND invoice_id = %s
            ORDER BY position ASC
            """,
            (tid, inv["invoice_id"]),
        ).fetchall()
        po = None
        if inv.get("purchase_order_id"):
            po = conn.execute(
                """SELECT * FROM core.purchase_orders WHERE tenant_id = %s AND purchase_order_id = %s
                   AND (%s::text[] IS NULL OR store_id = ANY(%s))""",
                (tid, inv["purchase_order_id"], ctx.store_ids, ctx.store_ids),
            ).fetchone()
            if po is None and ctx.store_ids is not None:
                raise UpstreamToolError("NOT_FOUND", "Chưa có dữ liệu đơn đặt hàng trong quán được phép xem.")
        if po is None and inv.get("vendor_id"):
            # Match latest PO for this vendor (preferring matching SKU or store)
            candidate_pos = conn.execute(
                """
                SELECT * FROM core.purchase_orders
                WHERE tenant_id = %s AND vendor_id = %s AND status != 'cancelled'
                  AND (%s::text[] IS NULL OR store_id = ANY(%s))
                ORDER BY created_at DESC LIMIT 10
                """,
                (tid, inv["vendor_id"], ctx.store_ids, ctx.store_ids),
            ).fetchall()
            inv_skus = {
                (ln["item_code"] or {}).get("text")
                for ln in inv_lines
                if isinstance(ln.get("item_code"), dict) and (ln["item_code"] or {}).get("text")
            }
            inv_qty = {
                (ln["item_code"] or {}).get("text"): Decimal(str(ln["quantity"]))
                for ln in inv_lines
                if isinstance(ln.get("item_code"), dict) and ln.get("quantity") is not None
            }

            def rank(cand) -> tuple[bool, bool, bool]:
                po_lines = {pl.get("sku"): pl.get("quantity") for pl in (cand["lines"] or [])}
                same_qty = bool(inv_qty) and all(
                    po_lines.get(sku) is not None and Decimal(str(po_lines[sku])) == q for sku, q in inv_qty.items())
                return (cand["store_id"] == inv.get("store_id"), bool(inv_skus & set(po_lines)), same_qty)
            # Same store, shared SKU, then the order of the same quantity (history can hold same-day orders of one
            # vendor), then most recent (stable sort keeps created_at DESC). GRN still decides any shortage.
            if candidate_pos:
                po = sorted(candidate_pos, key=rank, reverse=True)[0]

        grns = []
        if po is not None:
            grns = conn.execute(
                """
                SELECT * FROM core.goods_receipts
                WHERE tenant_id = %s AND purchase_order_id = %s
                  AND (%s::text[] IS NULL OR store_id = ANY(%s))
                ORDER BY confirmed_at ASC
                """,
                (tid, po["purchase_order_id"], ctx.store_ids, ctx.store_ids),
            ).fetchall()
        return compute_three_way_match(invoice_lines=inv_lines, purchase_order=po, goods_receipts=grns)

    # ---- 9. inbox (sim-world, untrusted; I6: filter to relevant correspondence) ----
    if tool_id == "inbox":
        if ctx.store_ids is not None and inv is None:
            raise UpstreamToolError("INVALID_INPUT", "Cần chọn hóa đơn trong quán được phép xem để đọc thư hoặc tin nhắn.")
        tenant = _get_tenant(conn, tid)
        vendor_email: str | None = None
        vendor_name: str | None = None
        linked_ext_ids: set[str] = set()
        if inv is not None:
            if inv.get("vendor_id"):
                v = conn.execute(
                    "SELECT email, name FROM core.vendors WHERE tenant_id = %s AND vendor_id = %s",
                    (tid, inv["vendor_id"]),
                ).fetchone()
                if v:
                    vendor_email = v.get("email")
                    vendor_name = v.get("name")
            im_rows = conn.execute(
                "SELECT external_message_id FROM core.invoice_messages WHERE tenant_id = %s AND invoice_id = %s AND external_message_id IS NOT NULL",
                (tid, inv["invoice_id"]),
            ).fetchall()
            linked_ext_ids = {str(r["external_message_id"]) for r in im_rows}

        msgs = sim_world.get_inbox_messages(
            mailbox=tenant["mailbox"],
            from_address=None,  # include lookalike BEC emails matching vendor/invoice!
            since=fmt_ts(inp.get("since")),
        )
        if inv is not None:
            msgs = [
                m
                for m in msgs
                if is_relevant_inbox_message(
                    m,
                    linked_external_ids=linked_ext_ids,
                    vendor_email=vendor_email,
                    vendor_name=vendor_name,
                    invoice_symbol=inv.get("symbol"),
                    invoice_number=inv.get("number"),
                    invoice_number_norm=inv.get("number_norm"),
                    seller_tax_id=inv.get("seller_tax_id"),
                )
            ]
        def about(m) -> dict:
            if inv is None:
                return {}
            linked = str(m.get("message_id") or "") in linked_ext_ids
            return {"about_this_invoice": linked or is_about_invoice(
                f"{m.get('subject') or ''}\n{m.get('body_text') or ''}", invoice_symbol=inv.get("symbol"),
                invoice_number=inv.get("number"), invoice_number_norm=inv.get("number_norm"), total_vnd=inv.get("total_vnd"))}

        return {
            "messages": [
                {
                    **about(m),
                    "message_id": m["message_id"],
                    "from_address": m["from"],
                    "received_at": m["received_at"],
                    "subject": {
                        "text": m["subject"],
                        "provenance": "untrusted",
                        "source": "email_body",
                    },
                    "body": {
                        "text": m["body_text"],
                        "provenance": "untrusted",
                        "source": "email_body",
                    },
                }
                for m in msgs
            ]
        }

    # ---- 10. chat_messages (sim-world, untrusted; I6: filter to relevant counterparty/invoice threads) ----
    if tool_id == "chat_messages":
        if ctx.store_ids is not None and inv is None:
            raise UpstreamToolError("INVALID_INPUT", "Cần chọn hóa đơn trong quán được phép xem để đọc thư hoặc tin nhắn.")
        vendor_phone: str | None = None
        vendor_name_c: str | None = None
        vendor_email_c: str | None = None
        if inv is not None and inv.get("vendor_id"):
            v = conn.execute(
                "SELECT phone_on_file, name, email FROM core.vendors WHERE tenant_id = %s AND vendor_id = %s",
                (tid, inv["vendor_id"]),
            ).fetchone()
            if v:
                vendor_phone = v.get("phone_on_file")
                vendor_name_c = v.get("name")
                vendor_email_c = v.get("email")

        threads = sim_world.get_chat_threads(tenant_ref=tid)
        since_str = fmt_ts(inp.get("since"))
        out_threads = []
        for thr in threads:
            msgs = sim_world.get_chat_messages(thread_id=thr["thread_id"], since=since_str)
            if inv is not None and not is_relevant_chat_thread(
                thr,
                msgs,
                vendor_phone=vendor_phone,
                vendor_name=vendor_name_c,
                vendor_email=vendor_email_c,
                invoice_symbol=inv.get("symbol"),
                invoice_number=inv.get("number"),
                invoice_number_norm=inv.get("number_norm"),
                seller_tax_id=inv.get("seller_tax_id"),
            ):
                continue
            about = {} if inv is None else {"about_this_invoice": is_about_invoice(
                "\n".join(str(m.get("text") or "") for m in msgs), invoice_symbol=inv.get("symbol"),
                invoice_number=inv.get("number"), invoice_number_norm=inv.get("number_norm"), total_vnd=inv.get("total_vnd"))}
            out_threads.append(
                {
                    **about,
                    "thread_id": thr["thread_id"],
                    "counterparty_phone": thr["counterparty_phone"],
                    "counterparty_name": {
                        "text": thr["counterparty_name"],
                        "provenance": "untrusted",
                        "source": "chat_message",
                    },
                    "messages": [
                        {
                            "message_id": m["message_id"],
                            "sender": m["from"],
                            "sent_at": m["sent_at"],
                            "text": {
                                "text": m["text"],
                                "provenance": "untrusted",
                                "source": "chat_message",
                            },
                        }
                        for m in msgs
                    ],
                }
            )
        return {"threads": out_threads}

    # ---- 11. vendor_registry ----
    if tool_id == "vendor_registry":
        inv = _require_invoice(inv, tool_id)
        vrow = None
        if inv and inv.get("vendor_id"):
            vrow = conn.execute(
                "SELECT * FROM core.vendors WHERE tenant_id = %s AND vendor_id = %s",
                (tid, inv["vendor_id"]),
            ).fetchone()
        elif inv and inv.get("seller_tax_id"):
            vrow = conn.execute(
                "SELECT * FROM core.vendors WHERE tenant_id = %s AND tax_id = %s",
                (tid, inv["seller_tax_id"]),
            ).fetchone()
        inv_numbers = invoice_account_numbers((inv or {}).get("untrusted") or {})
        if vrow is None:
            return {
                "vendor": None,
                "accounts": [],
                "approved_verifications": [],
                "invoice_account_match": "not_on_invoice" if not inv_numbers else "not_in_registry",
            }

        accs = conn.execute(
            """
            SELECT vendor_account_id, vendor_id, kind, bank_code, bank_name, account_number,
                   account_number_masked, merchant_id, account_name, status, verified_at
            FROM core.vendor_accounts
            WHERE tenant_id = %s AND vendor_id = %s
            ORDER BY (status = 'verified') DESC, vendor_account_id ASC
            """,
            (tid, vrow["vendor_id"]),
        ).fetchall()
        verifs = conn.execute(
            """
            SELECT verification_id, vendor_account_id, target_status, decided_at
            FROM core.vendor_verifications
            WHERE tenant_id = %s AND vendor_id = %s AND status = 'approved'
              AND vendor_account_id IS NOT NULL AND decided_at IS NOT NULL
            ORDER BY decided_at DESC
            """,
            (tid, vrow["vendor_id"]),
        ).fetchall()
        return {
            "vendor": {
                "vendor_id": vrow["vendor_id"],
                "name": vrow["name"],
                "tax_id": vrow["tax_id"],
                "phone_on_file_masked": vrow["phone_on_file_masked"],
                "status": vrow["status"],
                "created_at": fmt_ts(vrow["created_at"]),
            },
            "accounts": [
                {
                    "vendor_account_id": a["vendor_account_id"],
                    "vendor_id": a["vendor_id"],
                    "kind": a["kind"],
                    "bank_code": a["bank_code"],
                    "bank_name": a["bank_name"],
                    "account_number_masked": a["account_number_masked"],
                    "merchant_id": a["merchant_id"],
                    "account_name": a["account_name"],
                    "status": a["status"],
                    "verified_at": fmt_ts(a["verified_at"]),
                }
                for a in accs
            ],
            "approved_verifications": [
                {
                    "verification_id": vf["verification_id"],
                    "vendor_account_id": vf["vendor_account_id"],
                    "target_status": vf["target_status"],
                    "decided_at": fmt_ts(vf["decided_at"]),
                }
                for vf in verifs
            ],
            "invoice_account_match": invoice_account_match(
                inv_numbers,
                verified=[a["account_number"] for a in accs if a["status"] == "verified" and a["account_number"]],
                escrow_only=[a["account_number"] for a in accs if a["status"] == "escrow_only" and a["account_number"]],
            ),
        }

    # ---- 12. cross_alerts ----
    if tool_id == "cross_alerts":
        inv = _require_invoice(inv, tool_id)
        pairs = _collect_invoice_indicator_pairs(conn, inv)
        if not pairs:
            return {"matched": False, "hits": []}
        hits: list[dict[str, Any]] = []
        seen_cxa: set[str] = set()
        for kind, val_hash in pairs:
            rows = conn.execute(
                """
                SELECT ca.cross_alert_id,
                       COALESCE(ca.indicator_kind, i.kind) AS indicator_kind,
                       ca.reason_codes,
                       ca.published_at
                FROM risk.cross_alerts ca
                LEFT JOIN risk.indicators i ON i.indicator_id = ANY(ca.indicator_ids)
                WHERE ca.status = 'published'
                  AND (
                    (ca.indicator_kind = %s AND ca.value_hash = %s)
                    OR (i.kind = %s AND i.value_hash = %s)
                  )
                """,
                (kind, val_hash, kind, val_hash),
            ).fetchall()
            for r in rows:
                if r["cross_alert_id"] in seen_cxa:
                    continue
                seen_cxa.add(r["cross_alert_id"])
                hits.append(
                    {
                        "cross_alert_id": r["cross_alert_id"],
                        "indicator_kind": r["indicator_kind"],
                        "reason_codes": list(r["reason_codes"]),
                        "published_at": fmt_ts(r["published_at"]),
                    }
                )
        return {"matched": len(hits) > 0, "hits": hits}

    # ---- 13. official_fraud_list (sim-world SIMO) ----
    if tool_id == "official_fraud_list":
        inv = _require_invoice(inv, tool_id)
        pairs = _collect_invoice_indicator_pairs(conn, inv)
        matches = []
        listed_any = False
        first_err: UpstreamToolError | None = None
        for kind, val_hash in pairs:
            if kind not in {"account_hash", "phone", "tax_id"}:
                continue
            # SIMO expects 64-char sha256 hex
            if len(val_hash) != 64:
                continue
            try:
                res = sim_world.check_simo_indicator(kind=kind, value_hash=val_hash)
            except UpstreamToolError as exc:
                if first_err is None:
                    first_err = exc
                continue
            if res.get("listed"):
                listed_any = True
                matches.append(
                    {
                        "kind": kind,
                        "listed": True,
                        "list_ref": res.get("list_ref"),
                    }
                )
        result = {"listed": listed_any, "matches": matches}
        if first_err is not None:
            # B1: keep confirmed positive hits alongside the error so red floor is never lost
            raise UpstreamToolError(first_err.code, first_err.detail, partial_output=result)
        return result

    # ---- 14. einvoice_portal (sim-world) ----
    if tool_id == "einvoice_portal":
        inv = _require_invoice(inv, tool_id)
        return sim_world.lookup_einvoice_portal(
            seller_tax_id=inv["seller_tax_id"],
            symbol=inv["symbol"],
            number=inv["number"],
        )

    # ---- 15. tax_id_lookup (sim-world; B1/N4: bind to invoice seller_tax_id, strict upstream validation) ----
    if tool_id == "tax_id_lookup":
        if is_investigation:
            target_tax_id = (inv.get("seller_tax_id") or "").strip() if inv else ""
            if not target_tax_id:
                raise UpstreamToolError("NOT_FOUND", "Bound invoice has no seller_tax_id.")
        else:
            target_tax_id = str(inp.get("tax_id") or "").strip()
            if not target_tax_id:
                raise UpstreamToolError("INVALID_INPUT", "tax_id is required outside invoice investigations.")
        res = sim_world.lookup_taxpayer(tax_id=target_tax_id)
        if res is None:
            raise UpstreamToolError("NOT_FOUND", f"Taxpayer {target_tax_id} not found.")
        if not isinstance(res, dict):
            raise UpstreamToolError("UPSTREAM_UNAVAILABLE", f"Malformed taxpayer response for {target_tax_id}.")
        resp_tax_id = res.get("tax_id")
        if not isinstance(resp_tax_id, str) or resp_tax_id.strip() != target_tax_id:
            raise UpstreamToolError(
                "UPSTREAM_UNAVAILABLE",
                f"Taxpayer response tax_id {resp_tax_id!r} does not match requested {target_tax_id!r}.",
            )
        status_code = res.get("status_code")
        valid_tax_statuses = {"00", "01", "02", "03", "04", "05", "06", "07", "09", "10"}
        if not isinstance(status_code, str) or status_code not in valid_tax_statuses:
            raise UpstreamToolError(
                "UPSTREAM_UNAVAILABLE",
                f"Malformed taxpayer status_code {status_code!r} for {target_tax_id}.",
            )
        return res

    # ---- 16. tax_risk_list (sim-world; B1/N4: bind to invoice seller_tax_id, strict boolean `listed`) ----
    if tool_id == "tax_risk_list":
        if is_investigation:
            target_tax_id = (inv.get("seller_tax_id") or "").strip() if inv else ""
            if not target_tax_id:
                raise UpstreamToolError("NOT_FOUND", "Bound invoice has no seller_tax_id.")
        else:
            target_tax_id = str(inp.get("tax_id") or "").strip()
            if not target_tax_id:
                raise UpstreamToolError("INVALID_INPUT", "tax_id is required outside invoice investigations.")
        res = sim_world.lookup_tax_risk_list(tax_id=target_tax_id)
        if not isinstance(res, dict):
            raise UpstreamToolError("UPSTREAM_UNAVAILABLE", f"Malformed tax_risk_list response for {target_tax_id}.")
        if "listed" not in res or not isinstance(res["listed"], bool):
            raise UpstreamToolError(
                "UPSTREAM_UNAVAILABLE",
                f"Malformed tax_risk_list response for {target_tax_id}: missing boolean 'listed'.",
            )
        if "tax_id" in res and res["tax_id"] is not None:
            if not isinstance(res["tax_id"], str) or res["tax_id"].strip() != target_tax_id:
                raise UpstreamToolError(
                    "UPSTREAM_UNAVAILABLE",
                    f"tax_risk_list response tax_id {res['tax_id']!r} does not match requested {target_tax_id!r}.",
                )
            out_tax_id = res["tax_id"].strip()
        else:
            out_tax_id = target_tax_id
        return {
            "tax_id": out_tax_id,
            "listed": res["listed"],
            "list_name": res.get("list_name"),
            "listed_on": res.get("listed_on"),
        }

    # ---- 17. utility_bills (B1/I6: bind strictly to invoice store on investigations, store_ids on Q&A) ----
    if tool_id == "utility_bills":
        if is_investigation:
            store_id = inv["store_id"] if inv else None
        else:
            store_id = inp.get("store_id")
            if ctx.store_ids is not None and store_id and store_id not in ctx.store_ids:
                return {"readings": []}
        months = int(inp.get("months", 12))
        if store_id:
            rows = conn.execute(
                """
                SELECT reading_id, store_id, utility_type, billing_period, period_start, period_end,
                       total_usage, usage_unit, total_vnd
                FROM core.utility_readings
                WHERE tenant_id = %s AND store_id = %s
                ORDER BY billing_period DESC
                LIMIT %s
                """,
                (tid, store_id, months * 2),
            ).fetchall()
        elif is_investigation:
            rows = []
        elif ctx.store_ids is not None:
            rows = conn.execute(
                """
                SELECT reading_id, store_id, utility_type, billing_period, period_start, period_end,
                       total_usage, usage_unit, total_vnd
                FROM core.utility_readings
                WHERE tenant_id = %s AND store_id = ANY(%s)
                ORDER BY billing_period DESC
                LIMIT %s
                """,
                (tid, ctx.store_ids, months * 2),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT reading_id, store_id, utility_type, billing_period, period_start, period_end,
                       total_usage, usage_unit, total_vnd
                FROM core.utility_readings
                WHERE tenant_id = %s
                ORDER BY billing_period DESC
                LIMIT %s
                """,
                (tid, months * 2),
            ).fetchall()
        return {
            "readings": [
                {
                    "reading_id": r["reading_id"],
                    "store_id": r["store_id"],
                    "utility_type": r["utility_type"],
                    "billing_period": r["billing_period"],
                    "period_start": fmt_date(r["period_start"]),
                    "period_end": fmt_date(r["period_end"]),
                    "total_usage": r["total_usage"],
                    "usage_unit": r["usage_unit"],
                    "total_vnd": int(r["total_vnd"]),
                }
                for r in rows
            ]
        }

    # ---- 18. utility_baseline (B1/I6: bind strictly to invoice store on investigations) ----
    if tool_id == "utility_baseline":
        inv = _require_invoice(inv, tool_id)
        if inv.get("invoice_type") != "utility":
            raise UpstreamToolError("INVALID_INPUT", "Cần hóa đơn điện nước có tài khoản điện nước đã đăng ký.")
        store_id = inv["store_id"]
        months = int(inp.get("months", 12))
        ua = conn.execute(
            """
            SELECT utility_type FROM core.utility_accounts
            WHERE tenant_id = %s AND vendor_id = %s AND store_id = %s
            LIMIT 1
            """,
            (tid, inv.get("vendor_id"), store_id),
        ).fetchone()
        if not ua:
            raise UpstreamToolError("INVALID_INPUT", "Cần tài khoản điện nước đã đăng ký cho nhà cung cấp và quán của hóa đơn.")
        util_type = ua["utility_type"]

        # Current usage from invoice lines (first goods_service line)
        cur_usage: str | None = None
        cur_amount: int | None = inv["total_vnd"] if inv else None
        if inv:
            ln = conn.execute(
                """
                SELECT quantity FROM core.invoice_lines
                WHERE tenant_id = %s AND invoice_id = %s AND quantity IS NOT NULL
                ORDER BY position ASC LIMIT 1
                """,
                (tid, inv["invoice_id"]),
            ).fetchone()
            if ln:
                cur_usage = ln["quantity"]

        current_month = (inv.get("issued_on") or clock.today()).strftime("%Y-%m")
        if store_id and util_type:
            hist = conn.execute(
                """
                SELECT reading_id, total_usage, total_vnd, billing_period
                FROM core.utility_readings
                WHERE tenant_id = %s AND store_id = %s AND utility_type = %s AND billing_period < %s
                ORDER BY billing_period DESC
                LIMIT %s
                """,
                (tid, store_id, util_type, current_month, months),
            ).fetchall()
        elif store_id:
            hist = conn.execute(
                """
                SELECT reading_id, total_usage, total_vnd, billing_period
                FROM core.utility_readings
                WHERE tenant_id = %s AND store_id = %s AND billing_period < %s
                ORDER BY billing_period DESC
                LIMIT %s
                """,
                (tid, store_id, current_month, months),
            ).fetchall()
        else:
            hist = []

        return compute_utility_baseline(
            store_id=store_id,
            utility_type=util_type,
            months=months,
            historical_readings=hist,
            current_usage_str=cur_usage,
            current_amount_vnd=cur_amount,
        )

    # ---- 19. momo_revenue (sim-world) ----
    if tool_id == "momo_revenue":
        tenant = _get_tenant(conn, tid)
        rev = sim_world.get_momo_revenue(
            wallet_id=tenant["wallet_id"],
            store_ref=inp["store_id"],
            month=inp["month"],
        )
        return {
            "store_id": inp["store_id"],
            "month": inp["month"],
            "revenue_vnd": int(rev["revenue_vnd"]),
            "transaction_count": int(rev["transaction_count"]),
        }

    # ---- 20. account_balance (sim-world) ----
    if tool_id == "account_balance":
        tenant = _get_tenant(conn, tid)
        return sim_world.get_wallet_balance(wallet_id=tenant["wallet_id"])

    # ---- 21. spending_limits (DB + Gate port) ----
    if tool_id == "spending_limits":
        m_row = conn.execute(
            """
            SELECT * FROM core.mandates
            WHERE tenant_id = %s
            ORDER BY version DESC LIMIT 1
            """,
            (tid,),
        ).fetchone()
        pol = conn.execute(
            """
            SELECT value, updated_at FROM control.policies
            WHERE kind = 'platform_limits' AND status = 'active'
            LIMIT 1
            """
        ).fetchone()
        # Nit 2: missing platform_limits policy fails closed (0 ceilings, not eligible for auto-pay)
        pl_payload = (
            dict(pol["value"])
            if pol
            else {"auto_pay_per_invoice_vnd": 0, "auto_pay_per_day_vnd": 0}
        )
        pl_payload.setdefault("updated_at", fmt_ts(pol["updated_at"]) if pol else fmt_ts(clock.now()))

        today_str = clock.today().isoformat()
        budget = gate_client.get_daily_budget(tenant_id=tid, date_str=today_str)
        budget = {**budget, "auto_pay_remaining_vnd": auto_pay_remaining_vnd(budget)}
        mandate_out = None
        if m_row:
            mandate_out = {
                "mandate_id": m_row["mandate_id"],
                "version": m_row["version"],
                "mode": m_row["mode"],
                "limits": m_row["limits"],
                "auto_pay_vendor_ids": list(m_row["auto_pay_vendor_ids"]),
                "channel_rules": list(m_row["channel_rules"]),
                "bulk_approvable": list(m_row["bulk_approvable"]),
                "auto_pay_window": m_row["auto_pay_window"],
                "signed": m_row["signed"],
                "created_at": fmt_ts(m_row["created_at"]),
            }
        return {
            "mandate": mandate_out,
            "platform_limits": pl_payload,
            "daily_budget": budget,
        }

    # ---- 22. payment_policy_preview (Gate port) ----
    if tool_id == "payment_policy_preview":
        inv = _require_invoice(inv, tool_id)
        ev = gate_client.evaluate_invoice(invoice_id=inv["invoice_id"], tenant_id=tid)
        return ev.to_dict()

    # ---- 23-30. Trusted stats / search tools (for supervisor & Q&A) ----
    if tool_id == "invoice_search":
        return search_invoices(conn, tenant_id=tid, store_ids=ctx.store_ids, inp=inp)

    if tool_id == "invoice_explain":
        if ctx.enforce_invoice_focus and inp["invoice_id"] != ctx.invoice_id:
            raise UpstreamToolError("NOT_FOUND", "Invoice not found.")
        target = _get_invoice(conn, tid, inp["invoice_id"])
        if target is None or (ctx.store_ids is not None and target.get("store_id") not in ctx.store_ids):
            raise UpstreamToolError("NOT_FOUND", "Invoice not found.")
        vname = None
        if target.get("vendor_id"):
            v = conn.execute(
                "SELECT name FROM core.vendors WHERE tenant_id = %s AND vendor_id = %s",
                (tid, target["vendor_id"]),
            ).fetchone()
            vname = v["name"] if v else None
        latest_job = conn.execute(
            """
            SELECT job_id, attempt FROM core.jobs
            WHERE tenant_id = %s AND invoice_id = %s AND status = 'completed'
            ORDER BY completed_at DESC NULLS LAST, job_id DESC
            LIMIT 1
            """,
            (tid, target["invoice_id"]),
        ).fetchone()
        if latest_job is not None:
            # I5: derive current findings from the completed attempt only
            f_rows = conn.execute(
                """
                SELECT finding_id, bot_id, severity, reason_codes, evidence
                FROM core.findings
                WHERE tenant_id = %s AND invoice_id = %s
                  AND superseded = FALSE
                  AND (
                    (job_id = %s AND attempt = %s)
                    OR bot_id = 'ingest'
                    OR (job_id IS NULL AND bot_id = 'system')
                  )
                ORDER BY created_at ASC
                """,
                (tid, target["invoice_id"], latest_job["job_id"], int(latest_job["attempt"])),
            ).fetchall()
        else:
            f_rows = conn.execute(
                """
                SELECT finding_id, bot_id, severity, reason_codes, evidence
                FROM core.findings
                WHERE tenant_id = %s AND invoice_id = %s
                  AND superseded = FALSE
                  AND (bot_id = 'ingest' OR (job_id IS NULL AND bot_id = 'system'))
                ORDER BY created_at ASC
                """,
                (tid, target["invoice_id"]),
            ).fetchall()
        return {
            "invoice": build_supervisor_invoice_summary(
                target,
                vendor_name=vname,
                fmt_date_fn=fmt_date,
                fmt_ts_fn=fmt_ts,
            ),
            "findings": [
                {
                    "finding_id": f["finding_id"],
                    "bot_id": f["bot_id"],
                    "severity": f["severity"],
                    "reason_codes": list(f["reason_codes"]),
                    "reason_labels": [{"code": c, "label": REASON_CODE_RULES[c].label_vi} for c in f["reason_codes"]],
                    "evidence": list(f["evidence"]),
                }
                for f in f_rows
            ],
        }

    if tool_id == "queue_status":
        clauses = ["tenant_id = %s"]
        params = [tid]
        if ctx.store_ids is not None:
            clauses.append("store_id = ANY(%s)")
            params.append(ctx.store_ids)
        rows = conn.execute(
            f"""
            SELECT status,
                   COUNT(*) AS cnt,
                   COALESCE(SUM(total_vnd), 0) AS total,
                   COUNT(*) FILTER (WHERE total_vnd IS NULL) AS missing_cnt,
                   MIN(due_on) AS min_due
            FROM core.invoices
            WHERE {' AND '.join(clauses)}
            GROUP BY status
            """,
            params,
        ).fetchall()
        by_status = {r["status"]: r for r in rows}
        pending = by_status.get("pending_approval")
        blocked = by_status.get("blocked")

        def _fmt_vnd_q(v: int) -> str:
            return f"{format(v, ',').replace(',', '.')}đ"

        pending_count = int(pending["cnt"]) if pending else 0
        pending_missing = int(pending.get("missing_cnt", 0)) if pending else 0
        pending_known_total = int(pending.get("total", pending.get("known_total", 0))) if pending else 0
        pending_total = None if pending_missing > 0 else pending_known_total
        if pending_missing > 0:
            known_cnt = pending_count - pending_missing
            if known_cnt > 0:
                pending_summary = (
                    f"Chờ duyệt: {pending_count} hóa đơn ({pending_missing} hóa đơn chưa có số tiền nên chưa có tổng đầy đủ; "
                    f"{known_cnt} hóa đơn đã có số tiền tổng {_fmt_vnd_q(pending_known_total)})."
                )
            else:
                pending_summary = (
                    f"Chờ duyệt: {pending_count} hóa đơn (cả {pending_missing} hóa đơn đều chưa có số tiền nên chưa có tổng)."
                )
        else:
            pending_summary = f"Chờ duyệt: {pending_count} hóa đơn, tổng {_fmt_vnd_q(pending_known_total)}."

        blocked_count = int(blocked["cnt"]) if blocked else 0
        blocked_missing = int(blocked.get("missing_cnt", 0)) if blocked else 0
        blocked_known_total = int(blocked.get("total", blocked.get("known_total", 0))) if blocked else 0
        blocked_total = None if blocked_missing > 0 else blocked_known_total
        if blocked_missing > 0:
            b_known_cnt = blocked_count - blocked_missing
            if b_known_cnt > 0:
                blocked_summary = (
                    f"Bị chặn: {blocked_count} hóa đơn ({blocked_missing} hóa đơn chưa có số tiền nên chưa có tổng đầy đủ; "
                    f"{b_known_cnt} hóa đơn đã có số tiền tổng {_fmt_vnd_q(blocked_known_total)}); không phải khoản chờ duyệt."
                )
            else:
                blocked_summary = (
                    f"Bị chặn: {blocked_count} hóa đơn ({blocked_missing} hóa đơn chưa có số tiền); không phải khoản chờ duyệt."
                )
        else:
            blocked_summary = f"Bị chặn: {blocked_count} hóa đơn, tổng {_fmt_vnd_q(blocked_known_total)}; không phải khoản chờ duyệt."

        return {
            "pending_approval_summary": pending_summary,
            "blocked_summary": blocked_summary,
            "counts_by_status": {status: int(r["cnt"]) for status, r in by_status.items()},
            "pending_approval_count": pending_count,
            "pending_approval_total_vnd": pending_total,
            "pending_approval_missing_amount_count": pending_missing,
            "pending_approval_known_total_vnd": pending_known_total,
            "blocked_count": blocked_count,
            "blocked_total_vnd": blocked_total,
            "blocked_missing_amount_count": blocked_missing,
            "blocked_known_total_vnd": blocked_known_total,
            "nearest_due_on": fmt_date(pending["min_due"]) if pending else None,
        }

    if tool_id == "spending_summary":
        return payment_history(conn, gate=gate_client, tenant_id=tid, store_ids=ctx.store_ids, inp=inp)

    if tool_id == "vendor_stats":
        vid = inp["vendor_id"]
        months = int(inp.get("months", 6))
        v = conn.execute(
            "SELECT name FROM core.vendors WHERE tenant_id = %s AND vendor_id = %s",
            (tid, vid),
        ).fetchone()
        if v is None:
            raise UpstreamToolError("NOT_FOUND", f"Vendor {vid} not found.")
        clauses = ["tenant_id = %s", "vendor_id = %s"]
        params = [tid, vid]
        # I6: enforce store_ids scope and months window
        if ctx.store_ids is not None:
            clauses.append("store_id = ANY(%s)")
            params.append(ctx.store_ids)
        cutoff = clock.today() - timedelta(days=months * 31)
        clauses.append("(issued_on IS NULL OR issued_on BETWEEN %s AND %s)")
        params.extend([cutoff, clock.today()])
        rows = conn.execute(
            f"""
            SELECT total_vnd, severity, reason_codes FROM core.invoices
            WHERE {' AND '.join(clauses)}
            """,
            params,
        ).fetchall()
        return {
            "vendor_id": vid,
            "vendor_name": v["name"],
            "from": cutoff.isoformat(),
            "to": clock.today().isoformat(),
            "months": months,
            "invoice_count": len(rows),
            "total_vnd": sum(int(r["total_vnd"] or 0) for r in rows),
            "above_contract_count": sum(
                1 for r in rows if "PRICE_ABOVE_CONTRACT" in (r["reason_codes"] or [])
            ),
            "yellow_count": sum(1 for r in rows if r["severity"] == "yellow"),
            "red_count": sum(1 for r in rows if r["severity"] == "red"),
        }

    if tool_id == "price_trend":
        return price_trend(conn, tenant_id=tid, store_ids=ctx.store_ids, inp=inp, today=clock.today())

    if tool_id == "utility_summary":
        months = int(inp.get("months", 12))
        clauses = ["u.tenant_id = %s"]
        params = [tid]
        if ctx.store_ids is not None:
            clauses.append("u.store_id = ANY(%s)")
            params.append(ctx.store_ids)
        if inp.get("store_id"):
            clauses.append("u.store_id = %s")
            params.append(inp["store_id"])
        rows = conn.execute(
            f"""
            SELECT u.store_id, s.name AS store_name, u.utility_type, u.total_vnd, u.billing_period
            FROM core.utility_readings u
            JOIN core.stores s ON s.tenant_id = u.tenant_id AND s.store_id = u.store_id
            WHERE {' AND '.join(clauses)}
            ORDER BY u.billing_period DESC
            """,
            params,
        ).fetchall()
        grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for r in rows:
            grouped.setdefault((r["store_id"], r["utility_type"]), []).append(r)
        stores_out = []
        for (sid, utype), items in grouped.items():
            recent = items[:months]
            stores_out.append(
                {
                    "store_id": sid,
                    "store_name": recent[0]["store_name"],
                    "utility_type": utype,
                    "from_month": str(recent[-1]["billing_period"]),
                    "to_month": str(recent[0]["billing_period"]),
                    "latest_amount_vnd": int(recent[0]["total_vnd"]),
                    **summarize_utility_readings(items, months=months, outlier_ratio=utility_outlier_ratio),
                }
            )
        current_month = clock.today().strftime("%Y-%m")
        # Include permitted stores even when they have no readings at all.
        accounts = conn.execute(
            f"""SELECT s.store_id, a.utility_type FROM core.stores s
            LEFT JOIN core.utility_accounts a ON a.tenant_id = s.tenant_id AND a.store_id = s.store_id
            WHERE {' AND '.join(clauses).replace('u.', 's.')}""", params,
        ).fetchall()
        current = [r for r in rows if str(r["billing_period"]) == current_month]
        with_data = {r["store_id"] for r in current}
        current_pairs = {(r["store_id"], r["utility_type"]) for r in current}
        expected_pairs = {(a["store_id"], a["utility_type"]) for a in accounts if a.get("utility_type")}
        comparable = [r for r in current if any(
            str(old["billing_period"]) < current_month
            for old in grouped[(r["store_id"], r["utility_type"])]
        )]
        not_comparable = [r for r in current if r not in comparable]
        return {"months": months, "stores": stores_out, "current_month": current_month,
                "stores_with_current_data_count": len(with_data),
                "stores_without_current_data_count": len({a["store_id"] for a in accounts} - with_data),
                "readings_with_current_data_count": len(current),
                "readings_without_current_data_count": len(expected_pairs - current_pairs),
                "compared_stores_count": len({r["store_id"] for r in comparable}),
                "not_comparable_stores_count": len({r["store_id"] for r in not_comparable}),
                "compared_readings_count": len(comparable),
                "not_comparable_readings_count": len(not_comparable)}

    if tool_id == "payment_history":
        return payment_history(conn, gate=gate_client, tenant_id=tid, store_ids=ctx.store_ids, inp=inp)

    if tool_id == "daily_digest":
        now = clock.now()
        target_date = inp.get("date") or clock.today()
        due_days = int(inp.get("due_days") or 7)
        role = "store_manager" if ctx.store_ids is not None else "owner"
        job_row = conn.execute(
            "SELECT subject FROM core.jobs WHERE tenant_id = %s AND job_id = %s",
            (tid, ctx.job_id),
        ).fetchone()
        if job_row and isinstance(job_row.get("subject"), dict):
            user_ctx = job_row["subject"].get("user")
            if isinstance(user_ctx, dict) and user_ctx.get("role") in ("owner", "accountant", "store_manager"):
                role = user_ctx["role"]
        return compute_daily_digest(
            conn,
            gate=gate_client,
            sim=sim_world,
            tenant_id=tid,
            target_date=target_date,
            as_of=now,
            due_days=due_days,
            role=role,
            store_ids=ctx.store_ids,
            gate_eval_budget_seconds=gate_eval_budget_seconds,
            gate_eval_max_concurrency=gate_eval_max_concurrency,
        )

    raise ProblemError(404, "NOT_FOUND", "Tool not implemented", f"Tool '{tool_id}' is not implemented.")
