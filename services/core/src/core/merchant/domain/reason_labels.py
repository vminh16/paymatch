"""Owner-facing explanations; risk rules and agent payloads keep their original labels."""
from core.risk.domain.aggregation import REASON_CODE_RULES

OWNER_REASON_LABELS = {
    'HIDDEN_INSTRUCTION': 'Nội dung người bán có dấu hiệu can thiệp kiểm tra; xem chứng từ và cách xử lý an toàn',
    'BOT_INVALID_OUTPUT': 'Chưa xác nhận được kết quả kiểm tra; cần kiểm tra lại trước khi chi',
}


def owner_reason_label(code: str) -> str:
    if code in OWNER_REASON_LABELS:
        return OWNER_REASON_LABELS[code]
    rule = REASON_CODE_RULES.get(code)
    return rule.label_vi.replace(' (shrinkflation)', '') if rule else 'Cần kiểm tra thêm'
