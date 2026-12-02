"""Merchant finding text only; stored evidence and agent payloads stay untouched."""
import re

from core.merchant.domain.reason_labels import OWNER_REASON_LABELS
from core.merchant.domain.question_display import BOT_LABELS, TOOL_LABELS, humanize_question_text


def finding_display_text(text: str, *, approval_method: str | None = None, invoice_status: str | None = None) -> str:
    text = re.sub(r'\[Lỗi tool:[^\]]*\]', 'Nguồn dữ liệu chưa tra cứu được.', text)
    text = re.sub(r'\bamount_vnd\b', 'Số tiền (đồng)', text)
    text = re.sub(r'\bDENY\b', 'Không được chi', text)
    text = re.sub(r'\bprefetch bắt buộc\b', 'tra cứu bắt buộc', text)
    text = re.sub(r'\bprefetch\b', 'tra cứu trước', text)
    text = re.sub(
        r"\bbot ['\"]?([a-z][a-z0-9_-]*)(?![\w-])['\"]?",
        # Only a known bot id is replaced; ordinary words after "bot" (e.g. "bot gian lận") stay as written.
        lambda m: BOT_LABELS.get(m[1].lower().replace('_', '-'), m[0]),
        text, flags=re.I,
    )
    status = None
    if approval_method == "mandate":
        status = "Đã tự duyệt theo quy tắc chi tiền."
    elif approval_method in {"single", "bulk"}:
        status = "Đã được Chủ chuỗi duyệt."
    elif invoice_status in {"approved", "scheduled", "paying", "paid"}:
        status = "Đã chi." if invoice_status == "paid" else "Đã duyệt."
    if status:
        # Approval is recorded by code; old bot advice cannot describe its current state.
        approval_subjects = ("chủ chuỗi", "payment policy", TOOL_LABELS["payment_policy_preview"].casefold())
        text = re.sub(
            r"(?:cổng thanh toán(?: PayMatch)?|Payment Gate)\s+(?:trả|báo)\s+"
            r"(?:Cần duyệt|REQUIRE_APPROVAL)\s+(?:do|vì)\s+"
            r"(?:thiếu phê duyệt|chưa có (?:lượt duyệt hợp lệ|phê duyệt)|APPROVAL_MISSING)",
            "", text, flags=re.I,
        )
        clauses = re.split(r"(?<=[.!?])\s+|;\s*", text)
        text = " ".join(
            clause.strip(" .,:\n") + "." for clause in clauses
            if clause.strip(" .,:\n") and not any(subject in clause.casefold() for subject in approval_subjects)
        )
        text = (text + " " + status).strip()
    return humanize_question_text(text, labels=OWNER_REASON_LABELS)
