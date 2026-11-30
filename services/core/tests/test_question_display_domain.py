import pytest

from core.merchant.domain.question_display import humanize_question_answer, humanize_question_text


@pytest.mark.parametrize(('text', 'expected'), [
    ('Còn thiếu khi số lượng <10 hộp, tổng >5.000.000đ cần duyệt',
     'Còn thiếu khi số lượng <10 hộp, tổng >5.000.000đ cần duyệt'),
    ('Hóa đơn gửi qua e-mail, loại e-invoice', 'Hóa đơn gửi qua e-mail, loại e-invoice'),
    ('Công ty Gate software new goods', 'Công ty Gate software new goods'),
    ('green tea, red beans, new goods', 'green tea, red beans, new goods'),
    ('(blocked)', '(blocked)'),
    ('software', 'software'),
    ('| blocked | blocked |', '| blocked | blocked |'),
    ('Hóa đơn pending_approval', 'Hóa đơn Chờ duyệt'),
    ('Bot system-check gọi price_trend', 'Bot Kiểm tra hệ thống gọi Tra cứu xu hướng giá'),
    ('Bot chief-accountant gọi payment_history', 'Bot Kế toán trưởng gọi Tra cứu lịch sử thanh toán'),
    ('Bot system gọi spending_summary', 'Bot Hệ thống gọi Tổng hợp chi tiêu'),
    ('Lý do UNKNOWN_REASON, kiểm tra unknown_code.', 'Lý do UNKNOWN_REASON, kiểm tra unknown_code.'),
    ('<finding code="x">PRICE_ABOVE_CONTRACT</finding>', 'Đơn giá vượt hợp đồng'),
    ('&lt;finding&gt;blocked&lt;/finding&gt;', 'blocked'),
    ('<ns:finding amount="10 > 5">Đã kiểm tra</ns:finding>', 'Đã kiểm tra'),
    ('inv_01M88D3C06B97Y4G0S9W8BVKNG 01M88D3C06B97Y4G0S9W8BVKNG 7.333.333đ 1C26TTN 00001425',
     '01M88D3C06B97Y4G0S9W8BVKNG 7.333.333đ 1C26TTN 00001425'),
])
def test_display_preserves_business_text_and_humanizes_internal_tokens(text, expected):
    assert humanize_question_text(text).strip() == expected


def test_status_translation_applies_to_whole_table_cells_without_rewriting_names():
    result = humanize_question_answer({
        'text': 'Công ty Gate software new goods (blocked)',
        'tables': [{'title': 'new goods', 'columns': ['Mặt hàng', 'Trạng thái'],
                    'rows': [['Công ty Gate software new goods', 'blocked'], ['e-invoice', 'goods']]}],
    })
    assert result['text'] == 'Công ty Gate software new goods (blocked)'
    assert result['tables'][0]['title'] == 'new goods'
    assert result['tables'][0]['rows'] == [
        ['Công ty Gate software new goods', 'Bị khóa'], ['e-invoice', 'Hàng hóa'],
    ]


def test_stored_answer_dates_and_table_periods_use_vietnamese_format():
    result = humanize_question_answer({
        "text": "Tuần này 2026-11-23 đến 2026-11-29.",
        "tables": [{"title": "2026-11", "columns": ["Ngày"], "rows": [["2026-11-29"]]}],
    })
    assert result["text"] == "Tuần này 23/11/2026 đến 29/11/2026."
    assert result["tables"][0]["title"] == "11/2026"
    assert result["tables"][0]["rows"] == [["29/11/2026"]]


@pytest.mark.parametrize(("text", "expected"), [
    ("Đã trả qua Gate.", "Đã trả qua Gate."),
    ("Gate", "Gate"),
    ("Gate ghi nhận khoản chi.", "Gate ghi nhận khoản chi."),
    ("Công ty Gate software new goods", "Công ty Gate software new goods"),
    ("Mặt hàng Gate vanilla", "Mặt hàng Gate vanilla"),
    ("So với baseline; mandate; escrow; queue; tool.",
     "So với baseline; mandate; escrow; queue; tool."),
])
def test_display_uses_merchant_terms_without_rewriting_business_names(text, expected):
    assert humanize_question_text(text) == expected


def test_display_keeps_gate_when_it_is_a_vendor_or_item_name():
    result = humanize_question_answer({"text": "Đã trả qua Gate cho Gate Foods, mặt hàng Gate vanilla.",
        "tables": [{"title": "Các khoản chi", "columns": ["NCC", "Mặt hàng", "Nguồn"],
                    "rows": [["Gate Foods", "Gate vanilla", "Gate"]]}]})
    assert result["text"] == "Đã trả qua Gate cho Gate Foods, mặt hàng Gate vanilla."
    assert result["tables"][0]["rows"] == [["Gate Foods", "Gate vanilla", "Gate"]]


def test_utility_missing_measurement_is_plain_vietnamese():
    assert humanize_question_text('Có bản ghi thiếu số đo.') == 'Có khoản điện nước chưa có chỉ số sử dụng trong tháng.'

@pytest.mark.parametrize('text', [
    'Quán Open Kitchen, bia Held OK', 'Gửi qua e-mail: ke_toan@cong_ty.vn',
    'Tệp hoa_don_11.pdf', 'Sữa new zealand, bulk goods, single origin',
    'Cô Ba mở quán active', 'https://example.vn/pending_approval.pdf',
    'Tài khoản 00000000000000000000000000',
])
def test_business_atoms_are_unchanged(text):
    assert humanize_question_text(text) == text


def test_ordinary_bot_words_survive_and_identifier_cells_map():
    assert humanize_question_text('tax procurement treasury', labels={'tax':'Thuế riêng','procurement':'Thu mua riêng','treasury':'Thủ quỹ riêng'}) == 'tax procurement treasury'
    answer = humanize_question_answer({'text':'tax procurement treasury', 'tables':[{'columns':['Bot'], 'rows':[['tax'], ['treasury']]}]})
    assert answer['tables'][0]['rows'] == [['Thuế'], ['Thủ quỹ']]

def test_system_sentences_use_vietnamese_for_known_diagnostics():
    text = humanize_question_text('invoice_account_match: not_in_registry; delta_pct; out_of_range; mức độ green; Payment Gate')
    assert text == 'Đối chiếu tài khoản hóa đơn: không có trong danh bạ; chênh lệch phần trăm; ngoài mức thông thường; mức độ xanh; cổng thanh toán PayMatch'
