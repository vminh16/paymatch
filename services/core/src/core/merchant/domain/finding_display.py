"""Merchant finding text only; stored evidence and agent payloads stay untouched."""
import re

from core.merchant.domain.question_display import BOT_LABELS, humanize_question_text


def finding_display_text(text: str) -> str:
    text = re.sub(r'\[Lỗi tool:[^\]]*\]', 'Nguồn dữ liệu chưa tra cứu được.', text)
    text = re.sub(r'\bamount_vnd\b', 'Số tiền (đồng)', text)
    text = re.sub(r'\bDENY\b', 'Không được chi', text)
    text = re.sub(r'\bprefetch bắt buộc\b', 'tra cứu bắt buộc', text)
    text = re.sub(r'\bprefetch\b', 'tra cứu trước', text)
    text = re.sub(r"\bbot ['\"]?([a-z][\w-]*)['\"]?", lambda match: BOT_LABELS.get(match[1], 'trợ lý kiểm tra'), text, flags=re.I)
    return humanize_question_text(text)
