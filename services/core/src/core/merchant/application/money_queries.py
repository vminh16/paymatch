"""Merchant money projections; payment truth is shared with the agent tools."""

from datetime import date, timedelta
from typing import Any

import psycopg

from core.tools.ports import GateClientPort
from core.merchant.domain.money import spending_charts

from core.merchant.application.serializers import build_invoice_summary
from core.tools.application.payments import payment_history
from core.tools.domain.payments import VN_TZ


def count_money(rows: list[dict[str, Any]]) -> dict[str, int | None]:
    return {
        "count": len(rows),
        "total_vnd": (
            None
            if any(r["amount_vnd"] is None for r in rows)
            else sum(int(r["amount_vnd"]) for r in rows)
        ),
    }


def invoice_evidence(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "invoice_id": row["invoice_id"],
        "vendor_name": row.get("vendor_name") or "Chưa biết nhà cung cấp",
        "number": row.get("number") or "Chưa có số hóa đơn",
        "due_on": row.get("due_on"),
        "received_on": row["received_at"].astimezone(VN_TZ).date().isoformat(),
        "amount_vnd": (
            int(row["total_vnd"]) if row.get("total_vnd") is not None else None
        ),
    }


def money_snapshot(
    conn: psycopg.Connection,
    *,
    gate: GateClientPort,
    tenant_id: str,
    start: date,
    end: date,
    daily: bool = False,
) -> dict[str, Any]:
    history = payment_history(
        conn,
        gate=gate,
        tenant_id=tenant_id,
        store_ids=None,
        inp={"from": start, "to": end},
    )
    invoices = conn.execute(
        """SELECT i.*, d.received_at, v.name AS vendor_name FROM core.invoices i
        JOIN core.invoice_documents d ON d.tenant_id=i.tenant_id AND d.document_id=i.document_id
        LEFT JOIN core.vendors v ON v.tenant_id=i.tenant_id AND v.vendor_id=i.vendor_id
        WHERE i.tenant_id=%s""",
        (tenant_id,),
    ).fetchall()
    groups = {}
    for status in ["pending_approval", "blocked", "rejected"]:
        groups[status] = [
            invoice_evidence(i)
            for i in invoices
            if i["status"] == status
            and (daily or start <= i["received_at"].astimezone(VN_TZ).date() <= end)
        ]
    pending, blocked = groups["pending_approval"], groups["blocked"]
    if not daily:
        return {
            **history,
            **spending_charts(history["payments"], start, end),
            "rejected": count_money(groups["rejected"]),
            "rejected_invoices": groups["rejected"],
            "pending": count_money(pending),
            "blocked": count_money(blocked),
            "pending_invoices": pending,
            "blocked_invoices": blocked,
        }
    approvals = conn.execute(
        """SELECT invoice_id, method, amount_vnd, created_at FROM core.approvals
        WHERE tenant_id=%s AND status IN ('active', 'consumed') AND invoice_id IS NOT NULL """,
        (tenant_id,),
    ).fetchall()

    def approved(method):
        return count_money(
            [
                a
                for a in approvals
                if a["method"] == method
                and a["created_at"].astimezone(VN_TZ).date() == start
            ]
        )

    by_id = {i["invoice_id"]: i for i in invoices}
    approval_evidence = [
        {
            **invoice_evidence(by_id[a["invoice_id"]]),
            "amount_vnd": int(a["amount_vnd"]),
            "method_label": {
                "bulk": "Duyệt hàng loạt",
                "single": "Duyệt từng hóa đơn",
                "mandate": "Ủy quyền tự chi",
            }[a["method"]],
            "approved_at": a["created_at"].isoformat(),
        }
        for a in approvals
        if a["invoice_id"] in by_id
        and a["created_at"].astimezone(VN_TZ).date() == start
    ]
    auto_paid = [
        p
        for p in history["payments"]
        if p["source"] == "gate" and p.get("approval_method") == "mandate"
    ]
    return {
        "auto_paid_payments": auto_paid,
        "approved_invoices": approval_evidence,
        "date": start.isoformat(),
        "auto_paid": count_money(auto_paid),
        "bulk_approved": approved("bulk"),
        "single_approved": approved("single"),
        "pending": count_money(pending),
        "blocked_count": len(blocked),
        "failed_payments": [
            build_invoice_summary(i, i.get("vendor_name"))
            for i in invoices
            if i["status"] == "payment_failed"
        ],
        "payments": history["payments"],
        "pending_invoices": pending,
        "blocked_invoices": blocked,
    }


def cash_flow(conn, *, gate, tenant_id, today, balance):
    settled = payment_history(conn, gate=gate, tenant_id=tenant_id, store_ids=None, inp={"from": date.min, "to": date.max})
    paid = {p["invoice_id"] for p in settled["payments"]}
    rows = conn.execute(
        """SELECT i.*, d.received_at, v.name AS vendor_name FROM core.invoices i
        JOIN core.invoice_documents d ON d.tenant_id=i.tenant_id AND d.document_id=i.document_id
        LEFT JOIN core.vendors v ON v.tenant_id=i.tenant_id AND v.vendor_id=i.vendor_id
        WHERE i.tenant_id=%s""", (tenant_id,)
    ).fetchall()
    end = today + timedelta(days=6)
    unpaid_statuses = {"new", "investigating", "pending_approval", "auto_pay_eligible", "approved", "scheduled", "paying", "payment_failed"}
    days = [{"date": (today + timedelta(days=n)).isoformat(), "invoices": []} for n in range(7)]
    blocked, undated = [], []
    for row in rows:
        if row['invoice_id'] in paid:
            continue
        due = row.get('due_on')
        evidence = invoice_evidence(row)
        if row['status'] == 'blocked':
            blocked.append(evidence)
        elif (due is None or due <= end) and row['status'] in unpaid_statuses and (row.get('total_vnd') is None or row['total_vnd'] > 0):
            if due is None:
                undated.append(evidence)
            else:
                days[max(0, (due - today).days)]['invoices'].append(evidence)
    for day in days:
        day['due'] = count_money(day['invoices'])
    due = count_money([i for d in days for i in d['invoices']])
    return {
        'from': today, 'to': end, **balance, 'days': days, 'due': due,
        'remaining_vnd': balance['balance_vnd'] - due['total_vnd'] if due['total_vnd'] is not None else None,
        'blocked': count_money(blocked), 'blocked_invoices': blocked,
        'undated': count_money(undated), 'undated_invoices': undated,
        'scope_note': 'Bảy ngày gồm hôm nay đến hết ngày thứ bảy (hôm nay +6). Theo hạn trả trên hóa đơn; khoản quá hạn gộp vào hôm nay. Chưa tính tiền bán hàng sẽ vào ví. Cọc đã giữ không trừ thêm khỏi số dư. Mọi hóa đơn chưa trả bị chặn, không giới hạn hạn trả, và hóa đơn chưa có hạn trả được liệt kê riêng.',
    }
