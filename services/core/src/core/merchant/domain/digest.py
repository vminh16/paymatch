"""Pure Python daily digest ("Hôm nay có gì?") projection — no I/O, no DB, no network.

Enforces P1 (owner approves, accountant prepares), P2 (code picks safe/bulk lists),
and P4 (all numbers and chart percentages computed by code).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any

from core.merchant.domain.bulk_approval import bulk_exclusion
from core.merchant.domain.reason_labels import owner_reason_label
from core.tools.domain.payments import VN_TZ
from core.tools.domain.projections import sanitize_supervisor_number, sanitize_supervisor_symbol

SOURCE_LABELS: dict[str, str] = {
    "email": "Email",
    "bill_pay": "Hóa đơn điện nước",
    "upload": "Tải lên",
    "scenario": "Tiếp nhận hóa đơn",
}

SEVERITY_LABELS: dict[str, str] = {
    "green": "Xanh (không có vấn đề)",
    "yellow": "Vàng (cần xem xét)",
    "red": "Đỏ (bị chặn)",
    "pending": "Chưa có kết quả phân tích",
}

GATE_REASON_LABELS: dict[str, str] = {
    "BLOCKED_INVOICE": "Hóa đơn đang bị khóa do rủi ro cao",
    "PAYEE_NOT_VERIFIED": "Nhà cung cấp chưa có tài khoản nhận đã xác minh",
    "ABOVE_PER_INVOICE_LIMIT": "Vượt hạn mức tự chi cho mỗi hóa đơn",
    "ABOVE_DAILY_LIMIT": "Vượt hạn mức tự chi trong ngày",
    "CROSS_ALERT_UNVERIFIED": "Có cảnh báo chéo cần gọi lại xác minh trước khi chi",
    "PAYEE_VERIFICATION_REQUIRED": "Cần gọi lại số điện thoại lưu sẵn của người bán để xác minh trước khi chi",
    "OFFICIAL_FRAUD_LIST": "Thuộc danh sách cảnh báo gian lận chính thức",
    "KILL_SWITCH": "Đang tạm dừng thanh toán theo lệnh ngắt khẩn cấp",
    "POLICY_UNAVAILABLE": "Chưa đọc được chính sách kiểm soát thanh toán",
    "CHANNEL_NOT_ALLOWED": "Kênh thanh toán không được phép cho loại hóa đơn này",
    "ALREADY_PAID": "Hóa đơn đã được thanh toán",
    "OUTSIDE_TIME_WINDOW": "Ngoài khung giờ cho phép tự chi",
    "MANDATE_NOT_AUTO_PAY": "Quy tắc chi tiền chưa bật tự chi",
    "VENDOR_NOT_IN_AUTO_PAY": "Nhà cung cấp không thuộc danh sách tự chi",
    "VENDOR_SUSPENDED": "Nhà cung cấp đang bị tạm dừng tự chi",
    "APPROVAL_MISSING": "Chưa có lượt duyệt hợp lệ",
    "APPROVAL_STALE": "Lượt duyệt đã cũ do hóa đơn hoặc kết quả kiểm tra thay đổi",
    "ESCROW_MISMATCH": "Số tiền hoặc tài khoản không khớp cọc tạm giữ",
    "NON_POSITIVE_AMOUNT": "Số tiền hóa đơn không dương nên không phát lệnh chi",
}

APPROVAL_GUIDANCE_BY_ROLE: dict[str, str] = {
    "owner": "Bạn là Chủ chuỗi: có thể duyệt từng hóa đơn hoặc duyệt hàng loạt phần đủ điều kiện (cần xác thực mạnh).",
    "accountant": "Bạn là Kế toán: rà soát chứng từ, kiểm tra lý do cảnh báo và chuyển Chủ chuỗi duyệt chi.",
    "store_manager": "Bạn là Quản lý quán: chỉ xem hóa đơn thuộc quán được giao; việc duyệt chi do Chủ chuỗi thực hiện.",
}

_UNPAID_STATUSES: frozenset[str] = frozenset(
    {
        "new",
        "investigating",
        "pending_approval",
        "auto_pay_eligible",
        "approved",
        "scheduled",
        "paying",
        "payment_failed",
    }
)


def _fmt_vnd(amount: int | None) -> str:
    if amount is None:
        return "chưa đủ số tiền"
    return f"{format(amount, ',').replace(',', '.')}đ"


def _fmt_ts(value: datetime | str) -> str:
    if isinstance(value, str):
        return value
    return value.astimezone(VN_TZ).isoformat(timespec="seconds")


def _received_vn_date(value: datetime | str) -> date:
    if isinstance(value, str):
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        dt = value
    return dt.astimezone(VN_TZ).date()


def _due_date(value: date | str | None) -> date | None:
    if value is None:
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(value)


def _count_money(amounts: Sequence[int | None]) -> dict[str, int | None]:
    return {
        "count": len(amounts),
        "total_vnd": None if any(a is None for a in amounts) else sum(int(a) for a in amounts),
    }


def _reason_label_vi(code: str) -> str:
    if code in GATE_REASON_LABELS:
        return GATE_REASON_LABELS[code]
    return owner_reason_label(code)


def _invoice_reason_labels(
    reason_codes: Sequence[str],
    gate_reasons: Sequence[Mapping[str, Any]] = (),
    *,
    fallback: str | None = None,
) -> list[str]:
    labels: list[str] = []
    for code in reason_codes:
        if code == "OK":
            continue
        label = _reason_label_vi(code)
        if label not in labels:
            labels.append(label)
    for gr in gate_reasons:
        code = str(gr.get("code") or "")
        if not code:
            continue
        label = _reason_label_vi(code)
        if label not in labels:
            labels.append(label)
    if not labels and fallback:
        labels.append(fallback)
    return labels


def build_daily_digest(
    *,
    target_date: date,
    as_of: datetime,
    due_days: int,
    role: str,
    invoices: Sequence[Mapping[str, Any]],
    payments_today: Sequence[Mapping[str, Any]],
    paid_invoice_ids: set[str],
    denied_intents_by_invoice: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
    gate_reasons_by_invoice: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
    bulk_eligible_ids: Sequence[str] | None = None,
    mandate: Mapping[str, Any] | None = None,
    wallet_balance: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute the full daily digest payload purely in Python."""
    denied_intents_map = denied_intents_by_invoice or {}
    gate_reasons_map = gate_reasons_by_invoice or {}
    # 1. New invoices received on target_date (VN time)
    new_rows = [inv for inv in invoices if _received_vn_date(inv["received_at"]) == target_date]
    new_today = _count_money([inv.get("total_vnd") for inv in new_rows])

    source_keys = ["email", "bill_pay", "upload"]
    if any(inv.get("source") == "scenario" for inv in new_rows):
        source_keys.append("scenario")
    new_by_source = []
    for src in source_keys:
        matching = [inv for inv in new_rows if inv.get("source") == src]
        cm = _count_money([inv.get("total_vnd") for inv in matching])
        new_by_source.append(
            {
                "source": src,
                "source_label": SOURCE_LABELS.get(src, "Khác"),
                "count": cm["count"],
                "total_vnd": cm["total_vnd"],
            }
        )

    # 2. Severity breakdown for invoices received on target_date
    total_new = len(new_rows)
    pending_statuses = {inv.get("status") for inv in new_rows if inv.get("severity") is None}
    pending_label = (
        "Chưa phân tích" if pending_statuses == {"new"}
        else "Đang kiểm tra" if pending_statuses == {"investigating"}
        else SEVERITY_LABELS["pending"]
    )
    by_severity = []
    for sev_key in ("green", "yellow", "red", "pending"):
        if sev_key == "pending":
            matching = [inv for inv in new_rows if inv.get("severity") is None]
        else:
            matching = [inv for inv in new_rows if inv.get("severity") == sev_key]
        cm = _count_money([inv.get("total_vnd") for inv in matching])
        share_pct = round((len(matching) / total_new) * 100, 2) if total_new > 0 else 0.0
        by_severity.append(
            {
                "severity": sev_key,
                "label": pending_label if sev_key == "pending" else SEVERITY_LABELS[sev_key],
                "count": cm["count"],
                "total_vnd": cm["total_vnd"],
                "share_pct": share_pct,
            }
        )

    # 3. Auto-paid today (Gate settled payments with approval_method == mandate)
    auto_paid_raw = [
        p for p in payments_today if p.get("source") == "gate" and p.get("approval_method") == "mandate"
    ]
    auto_paid_payments = [
        {
            "invoice_id": p["invoice_id"],
            "vendor_name": p.get("vendor_name") or "Chưa biết nhà cung cấp",
            "number": sanitize_supervisor_number(p.get("number")) or "Chưa có số hóa đơn",
            "amount_vnd": int(p["amount_vnd"]),
            "settled_at": _fmt_ts(p["settled_at"]),
            "source_label": p.get("source_label") or "Thanh toán qua PayMatch",
        }
        for p in auto_paid_raw
    ]
    auto_paid_today = _count_money([p["amount_vnd"] for p in auto_paid_payments])

    # 3b. Money that will leave the wallet on a coming day, so an auto-pay schedule is never silent.
    upcoming_rows = sorted(
        (inv for inv in invoices if inv.get("status") in {"approved", "scheduled"}),
        key=lambda r: (_due_date(r.get("scheduled_for")) or date.max, r["invoice_id"]),
    )
    upcoming_payments = [
        {
            "invoice_id": inv["invoice_id"],
            "vendor_name": inv.get("vendor_name") or "Chưa biết nhà cung cấp",
            "number": sanitize_supervisor_number(inv.get("number")) or "Chưa có số hóa đơn",
            "amount_vnd": int(inv["total_vnd"]) if inv.get("total_vnd") is not None else None,
            "scheduled_for": _due_date(inv.get("scheduled_for")).isoformat() if inv.get("scheduled_for") else None,
            "by_mandate": inv.get("approval_method") == "mandate",
            "severity": inv.get("severity"),
            "store_name": inv.get("store_name"),
        }
        for inv in upcoming_rows
    ]
    upcoming = _count_money([p["amount_vnd"] for p in upcoming_payments])

    # 4. Current blocked invoices with Vietnamese reasons (findings + Gate)
    blocked_rows = sorted(
        (inv for inv in invoices if inv.get("status") == "blocked"),
        key=lambda r: (_received_vn_date(r["received_at"]), r["invoice_id"]),
        reverse=True,
    )
    blocked_invoices = []
    for inv in blocked_rows:
        gate_reasons: list[Mapping[str, Any]] = list(gate_reasons_map.get(inv["invoice_id"], ()))
        for intent in denied_intents_map.get(inv["invoice_id"], ()):
            gate_reasons.extend(intent.get("gate_reasons") or ())
        due = _due_date(inv.get("due_on"))
        blocked_invoices.append(
            {
                "invoice_id": inv["invoice_id"],
                "vendor_name": inv.get("vendor_name") or "Chưa biết nhà cung cấp",
                "symbol": sanitize_supervisor_symbol(inv.get("symbol")),
                "number": sanitize_supervisor_number(inv.get("number")) or "Chưa có số hóa đơn",
                "amount_vnd": int(inv["total_vnd"]) if inv.get("total_vnd") is not None else None,
                "received_on": _received_vn_date(inv["received_at"]).isoformat(),
                "due_on": due.isoformat() if due is not None else None,
                "store_name": inv.get("store_name"),
                "reason_labels": _invoice_reason_labels(
                    inv.get("reason_codes") or (),
                    gate_reasons,
                    fallback="Hóa đơn bị chặn do phát hiện rủi ro",
                ),
            }
        )
    blocked = _count_money([b["amount_vnd"] for b in blocked_invoices])

    # 5. Current awaiting approval invoices (P1 guidance + P2 code-selected bulk list)
    pending_rows = sorted(
        (inv for inv in invoices if inv.get("status") == "pending_approval"),
        key=lambda r: (
            _due_date(r.get("due_on")) is None,
            _due_date(r.get("due_on")) or date.max,
            r["invoice_id"],
        ),
    )
    mandate_dict = dict(mandate) if mandate is not None else None
    precomputed_bulk_set = set(bulk_eligible_ids) if bulk_eligible_ids is not None else None
    awaiting_approval_invoices = []
    bulk_eligible_rows: list[Mapping[str, Any]] = []
    for inv in pending_rows:
        if precomputed_bulk_set is not None:
            is_bulk = inv["invoice_id"] in precomputed_bulk_set
        else:
            is_bulk = bulk_exclusion(dict(inv), mandate_dict) is None
        if is_bulk:
            bulk_eligible_rows.append(inv)
        due = _due_date(inv.get("due_on"))
        awaiting_approval_invoices.append(
            {
                "invoice_id": inv["invoice_id"],
                "vendor_name": inv.get("vendor_name") or "Chưa biết nhà cung cấp",
                "symbol": sanitize_supervisor_symbol(inv.get("symbol")),
                "number": sanitize_supervisor_number(inv.get("number")) or "Chưa có số hóa đơn",
                "amount_vnd": int(inv["total_vnd"]) if inv.get("total_vnd") is not None else None,
                "severity": inv.get("severity"),
                "received_on": _received_vn_date(inv["received_at"]).isoformat(),
                "due_on": due.isoformat() if due is not None else None,
                "store_name": inv.get("store_name"),
                "reason_labels": _invoice_reason_labels(inv.get("reason_codes") or ()),
                "bulk_eligible": is_bulk,
            }
        )
    awaiting_approval = _count_money([a["amount_vnd"] for a in awaiting_approval_invoices])
    bulk_eligible_invoice_ids = [inv["invoice_id"] for inv in bulk_eligible_rows][:200]
    bulk_eligible = _count_money([inv.get("total_vnd") for inv in bulk_eligible_rows[:200]])

    can_approve = role == "owner"
    can_bulk_approve = role == "owner" and len(bulk_eligible_invoice_ids) > 0
    approval_guidance = APPROVAL_GUIDANCE_BY_ROLE.get(role, APPROVAL_GUIDANCE_BY_ROLE["accountant"])

    # 6. Due in the next N days vs wallet balance (P4 — pure code)
    window_end = target_date + timedelta(days=due_days - 1)
    buckets: list[list[int | None]] = [[] for _ in range(due_days)]
    undated_amounts: list[int | None] = []
    for inv in invoices:
        if inv["invoice_id"] in paid_invoice_ids:
            continue
        if inv.get("status") not in _UNPAID_STATUSES:
            continue
        amt = inv.get("total_vnd")
        if amt is not None and amt <= 0:
            continue
        due = _due_date(inv.get("due_on"))
        if due is None:
            undated_amounts.append(amt)
        elif due <= window_end:
            idx = max(0, (due - target_date).days)
            buckets[idx].append(amt)

    day_entries = []
    all_due_amounts: list[int | None] = []
    for idx, amounts in enumerate(buckets):
        all_due_amounts.extend(amounts)
        cm = _count_money(amounts)
        day_entries.append(
            {
                "date": (target_date + timedelta(days=idx)).isoformat(),
                "count": cm["count"],
                "total_vnd": cm["total_vnd"],
                "height_pct": 0.0,
            }
        )
    max_day_amount = max((d["total_vnd"] or 0 for d in day_entries), default=0)
    if max_day_amount > 0:
        for d in day_entries:
            d["height_pct"] = round(((d["total_vnd"] or 0) / max_day_amount) * 100, 2)

    due_summary = _count_money(all_due_amounts)
    undated_summary = _count_money(undated_amounts)

    if wallet_balance is not None:
        wallet_balance_vnd: int | None = int(wallet_balance["balance_vnd"])
        wallet_as_of: str | None = _fmt_ts(wallet_balance["as_of"])
        remaining_vnd: int | None = (
            wallet_balance_vnd - due_summary["total_vnd"] if due_summary["total_vnd"] is not None else None
        )
        sufficient: bool | None = (remaining_vnd >= 0) if remaining_vnd is not None else None
    else:
        wallet_balance_vnd = None
        wallet_as_of = None
        remaining_vnd = None
        sufficient = None

    due_vs_balance = {
        "window_days": due_days,
        "from": target_date.isoformat(),
        "to": window_end.isoformat(),
        "due": due_summary,
        "undated": undated_summary,
        "wallet_balance_vnd": wallet_balance_vnd,
        "wallet_as_of": wallet_as_of,
        "remaining_vnd": remaining_vnd,
        "sufficient": sufficient,
        "days": day_entries,
    }

    # 7. Code-built summary lines, missing-amount flags, unambiguous summary_table_rows, & suggested actions (P2)
    def _missing_cnt(rows: Sequence[Mapping[str, Any]], key: str = "total_vnd") -> int:
        return sum(1 for r in rows if r.get(key) is None)

    def _money_label(amounts: Sequence[int | None]) -> tuple[int | None, str, int]:
        missing = sum(1 for a in amounts if a is None)
        if missing > 0:
            known = sum(int(a) for a in amounts if a is not None)
            known_cnt = len(amounts) - missing
            if known_cnt > 0:
                return None, f"Chưa đủ số tiền ({missing} hóa đơn chưa có số tiền; {known_cnt} hóa đơn đã có: {_fmt_vnd(known)})", missing
            return None, f"Chưa đủ số tiền ({missing} hóa đơn chưa có số tiền)", missing
        total = sum(int(a) for a in amounts if a is not None)
        return total, _fmt_vnd(total), 0

    new_missing = _missing_cnt(new_rows)
    awaiting_missing = _missing_cnt(pending_rows)
    blocked_missing = _missing_cnt(blocked_rows)
    due_missing = sum(1 for a in all_due_amounts if a is None)
    missing_amount_counts = {
        "new_today": new_missing,
        "awaiting_approval": awaiting_missing,
        "blocked": blocked_missing,
        "due_window": due_missing,
    }

    date_vi = target_date.strftime("%d/%m/%Y")
    window_end_vi = window_end.strftime("%d/%m/%Y")
    _, new_total_lbl, _ = _money_label([inv.get("total_vnd") for inv in new_rows])
    _, pending_total_lbl, _ = _money_label([inv.get("total_vnd") for inv in pending_rows])
    _, blocked_total_lbl, _ = _money_label([inv.get("total_vnd") for inv in blocked_rows])
    _, due_total_lbl, _ = _money_label(all_due_amounts)

    summary_table_rows: list[dict[str, Any]] = []
    for src in source_keys:
        matching = [inv for inv in new_rows if inv.get("source") == src]
        tot, lbl, miss = _money_label([inv.get("total_vnd") for inv in matching])
        summary_table_rows.append(
            {
                "group": "new_by_source",
                "label": SOURCE_LABELS.get(src, "Khác"),
                "invoice_count": len(matching),
                "total_vnd": tot,
                "total_vnd_label": lbl,
                "missing_amount_count": miss,
            }
        )
    for sev_key in ("green", "yellow", "red", "pending"):
        matching = (
            [inv for inv in new_rows if inv.get("severity") is None]
            if sev_key == "pending"
            else [inv for inv in new_rows if inv.get("severity") == sev_key]
        )
        tot, lbl, miss = _money_label([inv.get("total_vnd") for inv in matching])
        summary_table_rows.append(
            {
                "group": "by_severity",
                "label": pending_label if sev_key == "pending" else SEVERITY_LABELS[sev_key],
                "invoice_count": len(matching),
                "total_vnd": tot,
                "total_vnd_label": lbl,
                "missing_amount_count": miss,
            }
        )
    summary_table_rows.extend(
        [
            {
                "group": "overview",
                "label": "Tự chi hôm nay",
                "invoice_count": auto_paid_today["count"],
                "total_vnd": auto_paid_today["total_vnd"],
                "total_vnd_label": _fmt_vnd(auto_paid_today["total_vnd"]),
                "missing_amount_count": 0,
            },
            {
                "group": "overview",
                "label": "Chờ duyệt hiện tại",
                "invoice_count": awaiting_approval["count"],
                "total_vnd": awaiting_approval["total_vnd"],
                "total_vnd_label": pending_total_lbl,
                "missing_amount_count": awaiting_missing,
            },
            {
                "group": "overview",
                "label": "Bị chặn hiện tại",
                "invoice_count": blocked["count"],
                "total_vnd": blocked["total_vnd"],
                "total_vnd_label": blocked_total_lbl,
                "missing_amount_count": blocked_missing,
            },
            {
                "group": "overview",
                "label": f"Đến hạn {date_vi} đến {window_end_vi}",
                "invoice_count": due_summary["count"],
                "total_vnd": due_summary["total_vnd"],
                "total_vnd_label": due_total_lbl,
                "missing_amount_count": due_missing,
            },
        ]
    )
    if wallet_balance_vnd is not None:
        summary_table_rows.append(
            {
                "group": "overview",
                "label": "Số dư ví",
                "invoice_count": None,
                "total_vnd": wallet_balance_vnd,
                "total_vnd_label": _fmt_vnd(wallet_balance_vnd),
                "missing_amount_count": 0,
            }
        )

    summary_lines = [
        f"Ngày {date_vi}: nhận mới {new_today['count']} hóa đơn ({new_total_lbl}).",
        f"Tự chi trong ngày {date_vi}: {auto_paid_today['count']} hóa đơn, tổng {_fmt_vnd(auto_paid_today['total_vnd'])}.",
        f"Chờ duyệt hiện tại: {awaiting_approval['count']} hóa đơn, {pending_total_lbl}"
        + (
            f" (đủ điều kiện duyệt hàng loạt: {bulk_eligible['count']} hóa đơn, {_fmt_vnd(bulk_eligible['total_vnd'])})."
            if bulk_eligible["count"] > 0
            else "."
        ),
        f"Bị chặn hiện tại: {blocked['count']} hóa đơn, {blocked_total_lbl}; tách riêng khỏi hàng chờ duyệt.",
    ]
    if upcoming_payments:
        auto = [p for p in upcoming_payments if p["by_mandate"]]
        first_day = next((p["scheduled_for"] for p in upcoming_payments if p["scheduled_for"]), None)
        summary_lines.append(
            f"Sắp trừ tiền: {upcoming['count']} hóa đơn, tổng {_fmt_vnd(upcoming['total_vnd'])}"
            + (f", trong đó {len(auto)} hóa đơn do quy tắc tự chi duyệt" if auto else "")
            + (f"; khoản sớm nhất chi ngày {date.fromisoformat(first_day).strftime('%d/%m/%Y')}" if first_day else "")
            + ". Chủ chuỗi hủy được từng khoản trước ngày chi."
        )
    unanalysed = [inv for inv in invoices if inv.get("status") == "new"]
    if unanalysed:
        sources = ", ".join(sorted({SOURCE_LABELS.get(inv.get("source"), "Nguồn khác") for inv in unanalysed}))
        known_total = sum(inv["total_vnd"] for inv in unanalysed if inv.get("total_vnd") is not None)
        summary_lines.insert(1, f"Còn {len(unanalysed)} hóa đơn chưa phân tích từ {sources}, tổng tiền đã biết {_fmt_vnd(known_total)}; chờ người dùng bấm phân tích trong hội thoại.")
    if wallet_balance_vnd is not None:
        if remaining_vnd is not None:
            status_txt = "đủ chi" if sufficient else "thiếu tiền so với số dư hiện tại"
            summary_lines.append(
                f"Đến hạn {due_days} ngày tới ({date_vi} đến {window_end_vi}): {due_summary['count']} hóa đơn, "
                f"tổng {_fmt_vnd(due_summary['total_vnd'])} so với số dư ví {_fmt_vnd(wallet_balance_vnd)} "
                f"({status_txt}, còn lại {_fmt_vnd(remaining_vnd)})."
            )
        else:
            summary_lines.append(
                f"Đến hạn {due_days} ngày tới ({date_vi} đến {window_end_vi}): {due_summary['count']} hóa đơn "
                f"({due_total_lbl}), số dư ví {_fmt_vnd(wallet_balance_vnd)}."
            )
    else:
        summary_lines.append(
            f"Đến hạn {due_days} ngày tới ({date_vi} đến {window_end_vi}) thuộc quán được giao: "
            f"{due_summary['count']} hóa đơn, {due_total_lbl}."
        )

    scope_note = (
        f"Hóa đơn mới, màu sắc và tự chi tính theo ngày nghiệp vụ {date_vi} (giờ Việt Nam). "
        f"Chờ duyệt và bị chặn phản ánh trạng thái hiện tại. "
        f"Lịch đến hạn tính {due_days} ngày từ {date_vi} đến {window_end_vi} (gộp quá hạn vào ngày đầu, tách riêng bị chặn và chưa có hạn)."
    )
    if role == "store_manager":
        scope_note += " Phạm vi giới hạn trong các quán được giao và không hiển thị số dư ví toàn chuỗi."

    suggested_actions: list[dict[str, Any]] = []
    if role in ("owner", "accountant"):
        if awaiting_approval["count"] > 0:
            suggested_actions.append(
                {"kind": "open_approval_queue", "target_ids": [], "label": "Mở hàng chờ duyệt"}
            )
        if blocked["count"] > 0:
            suggested_actions.append(
                {"kind": "open_blocked_list", "target_ids": [], "label": "Mở danh sách bị chặn"}
            )
    if can_bulk_approve:
        suggested_actions.append(
            {
                "kind": "preview_bulk_approval",
                "target_ids": bulk_eligible_invoice_ids[:200],
                "label": "Xem trước duyệt hàng loạt",
            }
        )
    priority_invoices = [b["invoice_id"] for b in blocked_invoices[:1]] + [
        a["invoice_id"] for a in awaiting_approval_invoices[:1]
    ]
    for inv_id in priority_invoices:
        suggested_actions.append(
            {"kind": "open_invoice", "target_ids": [inv_id], "label": "Mở hóa đơn"}
        )

    return {
        "date": target_date.isoformat(),
        "as_of": _fmt_ts(as_of),
        "new_today": new_today,
        "new_by_source": new_by_source,
        "by_severity": by_severity,
        "auto_paid_today": auto_paid_today,
        "auto_paid_payments": auto_paid_payments,
        "upcoming": upcoming,
        "upcoming_payments": upcoming_payments,
        "blocked": blocked,
        "blocked_invoices": blocked_invoices,
        "awaiting_approval": awaiting_approval,
        "awaiting_approval_invoices": awaiting_approval_invoices,
        "bulk_eligible": bulk_eligible,
        "bulk_eligible_invoice_ids": bulk_eligible_invoice_ids,
        "approval_guidance": approval_guidance,
        "can_approve": can_approve,
        "can_bulk_approve": can_bulk_approve,
        "due_vs_balance": due_vs_balance,
        "summary_lines": summary_lines,
        "scope_note": scope_note,
        "suggested_actions": suggested_actions,
        "missing_amount_counts": missing_amount_counts,
        "summary_table_rows": summary_table_rows,
    }
