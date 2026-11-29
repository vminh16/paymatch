"""Vietnamese display projection for stored question answers; structural references stay intact."""

from __future__ import annotations

import re
from html import unescape
from typing import Any, Mapping

from core.merchant.domain.conversation_answer import format_answer_dates
from core.risk.domain.aggregation import REASON_CODE_RULES
from paymatch_contracts.schemas.problem_schema import Code as ProblemCode
from paymatch_contracts.schemas.tool_result_schema import Code as ToolErrorCode

STATUS_LABELS = {
    "new": "Mới",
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
_ID = re.compile(r"\b(?:[a-z][a-z0-9]*_)?[0-9A-HJKMNP-TV-Z]{26}\b", re.I)
# A tag must start with an XML name, and attributes must have quoted values.
_TAG = re.compile(
    r"</?[A-Za-z_][\w:.-]*(?:\s+[A-Za-z_:][\w:.-]*\s*=\s*(?:\"[^\"]*\"|'[^']*'))*\s*/?>"
    r"|<!--.*?-->|<\?.*?\?>", re.S,
)
_INTERNAL = re.compile(r"\b(?:[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+|[a-z]+(?:_[a-z0-9]+)+)\b")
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
}


def humanize_question_text(
    text: str, *, labels: Mapping[str, str] | None = None, business_names: tuple[str, ...] = ()
) -> str:
    """Remove ids/tags and replace catalogue tokens without changing money or document numbers."""
    jargon = {"Gate": "PayMatch", "baseline": "mức thông thường", "mandate": "ủy quyền tự chi",
              "escrow": "cọc tạm giữ", "queue": "hàng chờ", "tool": "công cụ"}
    # Names from table columns and explicit name phrases take precedence over jargon.
    names = sorted({n for n in (*business_names, *(labels or {}).values()) if n}, key=len, reverse=True)
    protected = "|".join(re.escape(n) for n in names)
    name_phrase = r"(?i:(?:công ty|nhà cung cấp|NCC|mặt hàng|sản phẩm))\s+[^,;.!?\n|]+"
    pattern = (rf"(?P<name>{protected + '|' if protected else ''}{name_phrase})|"
               r"(?<![\w-])(?P<term>Gate|baseline|mandate|escrow|queue|tool)(?![\w-])")
    text = re.sub(pattern, lambda m: m[0] if m["name"] else jargon[m["term"]], text)
    text = format_answer_dates(text)
    text = re.sub(r"&lt;.*?&gt;", lambda m: _TAG.sub(" ", unescape(m[0])), text)
    text = _TAG.sub(" ", _ID.sub("", text))
    # Ordinary English enum words are ambiguous inside names and prose.
    for token, label in STATUS_LABELS.items():
        if "_" not in token and token not in BOT_LABELS:
            text = re.sub(
                rf"(^\s*|[|(]\s*){re.escape(token)}(?=\s*(?:$|[|)]))",
                lambda m: m[1] + label, text,
            )
    catalog = {
        **{c.value: "Chưa có dữ liệu" for c in (*ProblemCode, *ToolErrorCode)},
        **{k: v for k, v in STATUS_LABELS.items() if "_" in k},
        **BOT_LABELS,
        **TOOL_LABELS,
        **{c: r.label_vi for c, r in REASON_CODE_RULES.items()},
        **(labels or {}),
    }
    pattern = re.compile(
        r"(?<![\w-])(?:"
        + "|".join(re.escape(k) for k in sorted(catalog, key=len, reverse=True))
        + r")(?![\w-])"
    )
    text = pattern.sub(lambda m: catalog[m[0]], text)
    text = _INTERNAL.sub("chưa xác định", _TAG.sub(" ", _ID.sub("", text)))
    return re.sub(r"[ \t]+", " ", text)


def humanize_question_answer(
    answer: Mapping[str, Any], *, labels: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """Only display strings change; tool_call_id, target_ids and action kinds still resolve normally."""

    name_columns = {"ncc", "nhà cung cấp", "tên nhà cung cấp", "mặt hàng", "tên mặt hàng", "sản phẩm"}
    business_names = tuple(
        cell for table in answer.get("tables", []) for row in table["rows"]
        for column, cell in zip(table["columns"], row)
        if column.lower() in name_columns and isinstance(cell, str)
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
            rows=[[show(c) for c in row] for row in t["rows"]],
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
