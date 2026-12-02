"""Vietnamese display projection for stored question answers; structural references stay intact."""

from __future__ import annotations

import re
from decimal import Decimal
from html import unescape
from typing import Any, Mapping

from core.merchant.domain.conversation_answer import format_answer_dates
from core.risk.domain.aggregation import REASON_CODE_RULES
from paymatch_contracts.schemas.problem_schema import Code as ProblemCode
from paymatch_contracts.schemas.tool_result_schema import Code as ToolErrorCode

STATUS_LABELS = {
    "new": "Chưa phân tích",
    "investigating": "Đang kiểm tra",
    "pending_approval": "Chờ duyệt",
    "auto_pay_eligible": "Đủ điều kiện tự chi",
    "blocked": "Bị khóa",
    "approved": "Đã duyệt",
    "scheduled": "Đã xếp lịch",
    "paying": "Đang chi",
    "paid": "Đã chi",
    "payment_failed": "Chi thất bại",
    "escrow_held": "Đang giữ cọc",
    "no_payment_due": "Không cần chi",
    "rejected": "Đã từ chối",
    "green": "Không có vấn đề",
    "yellow": "Cần xem xét",
    "red": "Bị khóa",
    "bank_transfer": "Chuyển khoản",
    "virtual_card": "Thẻ ảo",
    "escrow": "Cọc tạm giữ",
    "held": "Đang giữ cọc",
    "released": "Đã giải ngân",
    "refunded": "Đã hoàn tiền",
    "settled": "Đã chi",
    "authorized": "Đã cho phép chi",
    "executing": "Đang chi",
    "failed": "Thất bại",
    "denied": "Bị từ chối",
    "expired": "Hết hạn",
    "cancelled": "Đã hủy",
    "pending": "Đang chờ",
    "gate": "Thanh toán qua PayMatch",
    "prior_payable": "Công nợ đã trả trước PayMatch",
    "goods": "Hàng hóa",
    "utility": "Điện nước",
    "software": "Phần mềm",
    "ALLOW": "Được phép chi",
    "REQUIRE_APPROVAL": "Cần duyệt",
    "DENY": "Không được chi",
    "draft": "Bản nháp",
    "pending_review": "Chờ xét duyệt",
    "active": "Đang hoạt động",
    "disabled": "Đã tắt",
    "archived": "Đã lưu trữ",
    "queued": "Đang xếp hàng",
    "running": "Đang chạy",
    "completed": "Đã hoàn tất",
    "verified": "Đã xác minh",
    "escrow_only": "Chỉ nhận cọc tạm giữ",
    "retired": "Ngừng sử dụng",
    "superseded": "Đã thay thế",
    "revoked": "Đã thu hồi",
    "supervisor": "Kế toán trưởng",
    "ingest": "Tiếp nhận hóa đơn",
    "system": "Hệ thống",
}
_ID = re.compile(r"\b(?:inv|ven|usr|ten|job|pay|pit|apr|exp|sto|wal|cnv|cmg|cmn|tcl|bot|tool|esc|acc|man|vvf|vac|po|grn|doc|msg)_[0-9A-HJKMNP-TV-Z]{26}\b", re.I)
# A tag must start with an XML name, and attributes must have quoted values.
_TAG = re.compile(
    r"</?[A-Za-z_][\w:.-]*(?:\s+[A-Za-z_:][\w:.-]*\s*=\s*(?:\"[^\"]*\"|'[^']*'))*\s*/?>"
    r"|<!--.*?-->|<\?.*?\?>", re.S,
)

BOT_LABELS = {
    "chief-accountant": "Kế toán trưởng",
    "procurement": "Thu mua",
    "accounts-payable": "Công nợ phải trả",
    "fraud-control": "Chống gian lận và dữ liệu NCC",
    "tax": "Thuế",
    "branch-operations": "Vận hành chi nhánh",
    "treasury": "Thủ quỹ",
    "system-check": "Kiểm tra hệ thống",
    "system": "Hệ thống",
    "ingest": "Tiếp nhận hóa đơn",
    "supervisor": "Kế toán trưởng",
}
TOOL_LABELS = {
    "invoices": "Đọc hóa đơn",
    "vendor_contracts": "Tra cứu hợp đồng nhà cung cấp",
    "price_check": "Đối chiếu đơn giá",
    "price_history": "Tra cứu lịch sử đơn giá",
    "purchase_orders": "Tra cứu đơn đặt hàng",
    "goods_receipts": "Tra cứu phiếu nhập kho",
    "payables_ledger": "Tra cứu sổ công nợ",
    "three_way_match": "Đối chiếu ba chứng từ",
    "inbox": "Đọc thư nhận hóa đơn",
    "chat_messages": "Đọc tin nhắn nhà cung cấp",
    "vendor_registry": "Tra cứu danh bạ nhà cung cấp",
    "cross_alerts": "Kiểm tra cảnh báo chéo",
    "official_fraud_list": "Tra cứu cảnh báo gian lận",
    "einvoice_portal": "Tra cứu cổng hóa đơn điện tử",
    "tax_id_lookup": "Tra cứu mã số thuế",
    "tax_risk_list": "Tra cứu rủi ro thuế",
    "utility_bills": "Tra cứu hóa đơn điện nước",
    "utility_baseline": "Đối chiếu mức điện nước",
    "momo_revenue": "Tra cứu doanh thu MoMo",
    "account_balance": "Tra cứu số dư",
    "spending_limits": "Tra cứu hạn mức chi",
    "payment_policy_preview": "Kiểm tra điều kiện thanh toán",
    "invoice_search": "Tìm hóa đơn",
    "invoice_explain": "Giải thích hóa đơn",
    "spending_summary": "Tổng hợp chi tiêu",
    "vendor_stats": "Thống kê nhà cung cấp",
    "price_trend": "Tra cứu xu hướng giá",
    "queue_status": "Tra cứu hàng chờ duyệt",
    "utility_summary": "Tổng hợp chi phí điện nước",
    "payment_history": "Tra cứu lịch sử thanh toán",
    "daily_digest": "Tổng hợp tình hình trong ngày",
}


def humanize_question_text(
    text: str, *, labels: Mapping[str, str] | None = None, business_names: tuple[str, ...] = ()
) -> str:
    """Remove ids/tags and replace catalogue tokens without changing money or document numbers."""
    text = re.sub(r"bản ghi thiếu số đo", "khoản điện nước chưa có chỉ số sử dụng trong tháng", text, flags=re.I)
    atoms: list[str] = []

    def protect(match):
        atoms.append(match[0])
        return f"\ue000{len(atoms) - 1}\ue001"

    text = re.sub(r"https?://[^\s<>]+|[\w.+-]+@[\w.-]+|[\w+-]+(?:\.[A-Za-z][\w-]*)+", protect, text, flags=re.I)
    for name in sorted(
        {n for n in (*business_names, *(labels or {}).values()) if n and any(ch.isalpha() for ch in n)},
        key=len,
        reverse=True,
    ):
        text = re.sub(
            "\ue000\\d+\ue001|(?<![\\w-])" + re.escape(name) + r"(?![\w-])",
            lambda m: m[0] if m[0].startswith("\ue000") else protect(m),
            text,
        )
    text = re.sub(r"\s*\(QT-\d+\)", "", text)
    text = re.sub(r"[Kk]ịch bản F\d+", "Hóa đơn đang xem", text)
    text = text.replace("[Mã lý do không hợp lệ hoặc thiếu bằng chứng tích cực cho mã đỏ.]", "Chưa đủ bằng chứng để kết luận; cần kiểm tra lại.")
    text = text.replace("[Đã loại mã lý do ngoài phạm vi hoặc thiếu bằng chứng tích cực.]", "Một số nhận định chưa có căn cứ phù hợp; cần kiểm tra lại.")
    text = re.sub(r"<bot>\s*([\w-]+)\s*</bot>", lambda m: (labels or {}).get(m[1], BOT_LABELS.get(m[1], m[1])), text)
    bot_aliases = {alias: label for bot, label in BOT_LABELS.items()
                   for alias in {bot, bot.replace('-', '_')}}
    text = re.sub(
        r"(?<![\w-])(?:" + "|".join(re.escape(k) for k in sorted(bot_aliases, key=len, reverse=True)) + r")(?![\w-])",
        lambda m: bot_aliases[m[0].lower()], text, flags=re.I,
    )
    text = re.sub(r"\bPayment Policy(?: Preview)?\b", "Kiểm tra điều kiện thanh toán", text, flags=re.I)
    text = re.sub(r"\s*\b(?:F\d+|QT-\d+)\b", "", text)
    text = re.sub(r"\bpack_qty\b", "số lượng trong một kiện", text)
    text = re.sub(r"\b(red|yellow|green)(?=\s*:)", lambda m: {"red": "đỏ", "yellow": "vàng", "green": "xanh"}[m[1]], text)
    text = re.sub(r"\bseverity\s+(green|yellow|red)\b", lambda m: "mức độ " + {"green": "xanh", "yellow": "vàng", "red": "đỏ"}[m[1]], text)
    text = re.sub(r"\bduplicate_of\b", "Hóa đơn gốc bị trùng", text)
    text = re.sub(r"\bdelta(?=\s+-?\d)", "chênh lệch", text)
    text = re.sub(r"\bVND\b", "đồng", text)
    text = re.sub(r"cờ ([^;,.\n]+?) là false\b", r"không có dấu hiệu \1", text)

    def format_decimal(match):
        raw = match[0]
        percent = raw.endswith('%')
        # A single Vietnamese thousands group must survive subsequent projections.
        if not percent and re.fullmatch(r'-?\d{1,3}\.\d{3}', raw):
            return raw
        number = Decimal(raw.rstrip('%').replace(',', '.')).quantize(Decimal('0.1'))
        formatted = f"{number:,.1f}".rstrip('0').rstrip('.')
        formatted = formatted.replace(',', '\ue002').replace('.', ',').replace('\ue002', '.')
        return formatted + ('%' if percent else '')

    text = re.sub(r"(?<![\w.,])-?\d+[.,]\d+%?(?!\w|[.,]\d)", format_decimal, text)
    text = re.sub(r"(?<=Bot )system(?![\w-])", "Hệ thống", text)
    text = re.sub(r"\bPayment Gate\b", "cổng thanh toán PayMatch", text)
    text = re.sub(r"(mức độ\s+)(green|yellow|red)\b", lambda m: m[1] + {"green": "xanh", "yellow": "vàng", "red": "đỏ"}[m[2]], text)
    text = format_answer_dates(text)
    text = re.sub(r"&lt;.*?&gt;", lambda m: _TAG.sub(" ", unescape(m[0])), text)
    text = _TAG.sub(" ", _ID.sub("", text))
    catalog = {
        "invoice_account_match": "Đối chiếu tài khoản hóa đơn",
        "not_in_registry": "không có trong danh bạ",
        "delta_pct": "chênh lệch phần trăm",
        "out_of_range": "ngoài mức thông thường",
        **{c.value: "Chưa có dữ liệu" for c in (*ProblemCode, *ToolErrorCode)},
        **{k: v for k, v in STATUS_LABELS.items() if "_" in k},
        **{k: v for k, v in BOT_LABELS.items() if "-" in k},
        **TOOL_LABELS,
        **{c: r.label_vi for c, r in REASON_CODE_RULES.items() if c != "OK"},
        **{k: v for k, v in (labels or {}).items() if k not in BOT_LABELS or "-" in k},
    }
    pattern = re.compile(
        r"(?<![\w-])(?:"
        + "|".join(re.escape(k) for k in sorted(catalog, key=len, reverse=True))
        + r")(?![\w-])"
    )
    text = pattern.sub(lambda m: catalog[m[0]], text)
    text = _TAG.sub(" ", _ID.sub("", text))
    text = re.sub(
        "\ue000(\\d+)\ue001",
        lambda m: atoms[int(m[1])] if int(m[1]) < len(atoms) else m[0],
        text,
    )
    return re.sub(r"[ \t]+", " ", text)


def humanize_question_answer(
    answer: Mapping[str, Any], *, labels: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """Only display strings change; tool_call_id, target_ids and action kinds still resolve normally."""

    name_columns = {"ncc", "tên ncc", "nhà cung cấp", "tên nhà cung cấp", "mặt hàng", "tên mặt hàng", "sản phẩm", "quán", "tên quán", "người nhận", "lý do", "email", "tệp", "số hóa đơn", "ký hiệu", "tài khoản", "tin nhắn"}
    business_names = tuple(
        cell for table in answer.get("tables", []) for row in table["rows"]
        for column, cell in zip(table["columns"], row)
        if column.lower() in name_columns and isinstance(cell, str) and any(ch.isalpha() for ch in cell)
    )

    def show(value: Any) -> Any:
        return (
            humanize_question_text(value, labels=labels, business_names=business_names)
            if isinstance(value, str)
            else value
        )

    result = dict(answer)
    result["text"] = show(answer.get("text", ""))
    result["tables"] = [
        dict(
            t,
            title=show(t.get("title")),
            columns=[show(c) for c in t["columns"]],
            rows=[[
                c if index < len(t["columns"]) and t["columns"][index].lower() in name_columns
                else (labels or {}).get(c, BOT_LABELS.get(c, show(c))) if isinstance(c, str) and index < len(t["columns"]) and t["columns"][index].lower() in {"bot", "trợ lý"}
                else STATUS_LABELS.get(c, show(c)) if isinstance(c, str) and index < len(t["columns"]) and t["columns"][index].lower() in {"trạng thái", "kênh", "nguồn", "loại hóa đơn", "vai trò"}
                else show(c)
                for index, c in enumerate(row)
            ] for row in t["rows"]],
        )
        for t in answer.get("tables", [])
    ]
    result["proposed_actions"] = [
        dict(a, label=show(a["label"])) for a in answer.get("proposed_actions", [])
    ]
    # Citation references are structural; their values may also be displayed by a client.
    result["citations"] = [
        dict(c, values=[show(v) for v in c["values"] if show(v).strip()])
        for c in answer.get("citations", [])
    ]
    result["unverified_values"] = [
        show(v) for v in answer.get("unverified_values", []) if show(v).strip()
    ]
    return result
