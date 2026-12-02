"""Default system bot definitions, skills, and model configs per docs/03-agents/agent-roster.md and agent-lifecycle-and-memory.md."""

from __future__ import annotations

from pathlib import Path
from typing import Any

# Repo root (/app in the image): the shipped bots' skills live in plugins/bots/<id>/skill.md (prompts-and-skills.md §4).
PLUGINS_DIR = Path(__file__).resolve().parents[5] / "plugins" / "bots"


def _skill_md(bot_id: str) -> str:
    return (PLUGINS_DIR / bot_id / "skill.md").read_text(encoding="utf-8")

# Required bots per invoice_type (docs/03-agents/agent-lifecycle-and-memory.md §1):
# - goods: procurement, accounts-payable, fraud-control, tax, treasury
# - software: procurement, fraud-control, tax, treasury
# - utility: branch-operations, treasury

SYSTEM_BOTS: list[dict[str, Any]] = [
    {
        "bot_id": "procurement",
        "version": 1,
        "manifest": {
            "id": "procurement",
            "name": "Thu mua",
            "description": "Đối chiếu đơn giá, quy cách đóng gói (shrinkflation) và hợp đồng khung.",
            "skills": ["procurement_checklist@1"],
            "tools": ["invoices", "vendor_contracts", "price_check", "price_history"],
            "task_types": ["investigate_invoice", "question"],
            "triggers": {"invoice_types": ["goods", "software"]},
            "required_for": ["goods", "software"],
        },
        "prefetch": ["invoices", "vendor_contracts"],
        "skill": {
            "skill_id": "procurement_checklist",
            "name": "Checklist Thu mua",
            "version": 1,
            "content_md": _skill_md("procurement"),
        },
    },
    {
        "bot_id": "accounts-payable",
        "version": 1,
        "manifest": {
            "id": "accounts-payable",
            "name": "Công nợ phải trả",
            "description": "Đối chiếu 3 chứng từ (PO ↔ phiếu nhập ↔ hóa đơn), kiểm số lượng vượt định mức và trùng thanh toán.",
            "skills": ["accounts_payable_checklist@1"],
            "tools": [
                "invoices",
                "purchase_orders",
                "goods_receipts",
                "three_way_match",
                "payables_ledger",
            ],
            "task_types": ["investigate_invoice", "question"],
            "triggers": {"invoice_types": ["goods"]},
            "required_for": ["goods"],
        },
        "prefetch": ["invoices", "three_way_match"],
        "skill": {
            "skill_id": "accounts_payable_checklist",
            "name": "Checklist Công nợ phải trả",
            "version": 1,
            "content_md": _skill_md("accounts-payable"),
        },
    },
    {
        "bot_id": "fraud-control",
        "version": 1,
        "manifest": {
            "id": "fraud-control",
            "name": "Chống gian lận & dữ liệu NCC",
            "description": "Kiểm tra yêu cầu đổi TK, TK cá nhân, chiêu hối thúc, câu lệnh giấu, cảnh báo chéo và danh sách đen SIMO.",
            "skills": ["fraud_control_checklist@1"],
            "tools": [
                "invoices",
                "inbox",
                "chat_messages",
                "vendor_registry",
                "cross_alerts",
                "official_fraud_list",
            ],
            "task_types": ["investigate_invoice"],
            "triggers": {"invoice_types": ["goods", "software"]},
            "required_for": ["goods", "software"],
        },
        "prefetch": ["vendor_registry", "cross_alerts", "official_fraud_list"],
        "skill": {
            "skill_id": "fraud_control_checklist",
            "name": "Checklist Chống gian lận",
            "version": 1,
            "content_md": _skill_md("fraud-control"),
        },
    },
    {
        "bot_id": "tax",
        "version": 1,
        "manifest": {
            "id": "tax",
            "name": "Thuế",
            "description": "Tra cứu cổng HĐĐT, trạng thái MST (TT 90/2026), danh sách DN rủi ro thuế và điều kiện khấu trừ VAT.",
            "skills": ["tax_checklist@1"],
            "tools": [
                "invoices",
                "vendor_registry",
                "einvoice_portal",
                "tax_id_lookup",
                "tax_risk_list",
            ],
            "task_types": ["investigate_invoice"],
            "triggers": {"invoice_types": ["goods", "software"]},
            "required_for": ["goods", "software"],
        },
        "prefetch": ["invoices", "einvoice_portal", "tax_id_lookup", "tax_risk_list"],
        "skill": {
            "skill_id": "tax_checklist",
            "name": "Checklist Thuế",
            "version": 1,
            "content_md": _skill_md("tax"),
        },
    },
    {
        "bot_id": "branch-operations",
        "version": 1,
        "manifest": {
            "id": "branch-operations",
            "name": "Vận hành chi nhánh",
            "description": "Đối chiếu hóa đơn điện nước theo lịch sử 12 tháng và doanh thu MoMo của quán.",
            "skills": ["branch_operations_checklist@1"],
            "tools": ["utility_bills", "utility_baseline", "momo_revenue"],
            "task_types": ["investigate_invoice", "question"],
            "triggers": {"invoice_types": ["utility"]},
            "required_for": ["utility"],
        },
        "prefetch": ["utility_bills", "utility_baseline"],
        "skill": {
            "skill_id": "branch_operations_checklist",
            "name": "Checklist Vận hành chi nhánh",
            "version": 1,
            "content_md": _skill_md("branch-operations"),
        },
    },
    {
        "bot_id": "treasury",
        "version": 1,
        "manifest": {
            "id": "treasury",
            "name": "Thủ quỹ",
            "description": "Kiểm số dư ví, hạn mức ngày, chính sách chi và đề xuất kênh trả cùng ngày thanh toán.",
            "skills": ["treasury_checklist@1"],
            "tools": [
                "account_balance",
                "spending_limits",
                "payables_ledger",
                "purchase_orders",
                "goods_receipts",
                "payment_policy_preview",
            ],
            "task_types": ["investigate_invoice", "question"],
            "triggers": {"invoice_types": ["goods", "utility", "software"]},
            "required_for": ["goods", "utility", "software"],
        },
        "prefetch": ["account_balance", "spending_limits", "payment_policy_preview"],
        "skill": {
            "skill_id": "treasury_checklist",
            "name": "Checklist Thủ quỹ",
            "version": 1,
            "content_md": _skill_md("treasury"),
        },
    },
]

DEFAULT_MODEL_CONFIGS: list[dict[str, Any]] = [
    {
        "purpose": "bot",
        "primary_model": "gpt-6-luna",
        "fallback_model": "gpt-6-luna",
        "max_tokens": 8192,
        "timeout_s": 90,
        "version": 1,
    },
    {
        "purpose": "brief",
        "primary_model": "gpt-6-luna",
        "fallback_model": "gpt-6-luna",
        "max_tokens": 4096,
        "timeout_s": 60,
        "version": 1,
    },
]

SUPERVISOR_TRUSTED_TOOLS: tuple[str, ...] = (
    "invoice_search",
    "invoice_explain",
    "spending_summary",
    "vendor_stats",
    "price_trend",
    "queue_status",
    "utility_summary",
    "payment_history",
    "daily_digest",
)

UNTRUSTED_TEXT_TOOLS: frozenset[str] = frozenset({"inbox", "chat_messages", "invoices", "bot_memory"})
