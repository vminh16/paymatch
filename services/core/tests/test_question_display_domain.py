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


def test_bot_ids_use_catalog_labels_in_prose_and_identifier_cells():
    assert humanize_question_text('tax procurement treasury', labels={'tax':'Thuế riêng','procurement':'Thu mua riêng','treasury':'Thủ quỹ riêng'}) == 'Thuế Thu mua Thủ quỹ'
    answer = humanize_question_answer({'text':'tax procurement treasury', 'tables':[{'columns':['Bot'], 'rows':[['tax'], ['treasury']]}]})
    assert answer['tables'][0]['rows'] == [['Thuế'], ['Thủ quỹ']]

def test_system_sentences_use_vietnamese_for_known_diagnostics():
    text = humanize_question_text('invoice_account_match: not_in_registry; delta_pct; out_of_range; mức độ green; Payment Gate')
    assert text == 'Đối chiếu tài khoản hóa đơn: không có trong danh bạ; chênh lệch phần trăm; ngoài mức thông thường; mức độ xanh; cổng thanh toán PayMatch'

@pytest.mark.parametrize(('text', 'expected'), [
    ('Tạm dừng tự chi (QT-03).', 'Tạm dừng tự chi.'),
    ('(red: 0/yellow: 1)', '(đỏ: 0/vàng: 1)'),
    ('Bot tax và bot procurement; Treasury; Payment Policy Preview',
     'Bot Thuế và bot Thu mua; Thủ quỹ; Kiểm tra điều kiện thanh toán'),
    ('duplicate_of: không có; delta 0%; 100 VND; severity green; cờ gian lận là false',
     'Hóa đơn gốc bị trùng: không có; chênh lệch 0%; 100 đồng; mức độ xanh; không có dấu hiệu gian lận'),
    ('Kịch bản F12: tăng 21.739130%.', 'Hóa đơn đang xem: tăng 21,7%.'),
])
def test_t13_demo_diagnostics_are_readable(text, expected):
    assert humanize_question_text(text).strip() == expected


def test_t13_business_names_survive_diagnostic_projection():
    name = 'Ly nhựa PP 500ml đáy bằng'
    assert humanize_question_text(name, business_names=(name,)) == name
    assert humanize_question_text('Mua tax procurement F12', business_names=('tax procurement F12',)) == 'Mua tax procurement F12'


def test_t13_finding_and_brief_approval_sentence_follows_recorded_method():
    from core.merchant.domain.finding_display import finding_display_text
    text = 'Đã kiểm đủ chứng từ; yêu cầu Chủ chuỗi duyệt trước khi chi.'
    assert finding_display_text(text, approval_method='mandate') == 'Đã kiểm đủ chứng từ. Đã tự duyệt theo quy tắc chi tiền.'
    assert finding_display_text(text, approval_method='single') == 'Đã kiểm đủ chứng từ. Đã được Chủ chuỗi duyệt.'
    assert finding_display_text(text) == text

@pytest.mark.parametrize(('text', 'expected'), [
    ('Cảnh báo từ tax (yellow: VAT_DEDUCTION_RISK).', 'Cảnh báo từ Thuế (vàng: Rủi ro khấu trừ thuế GTGT).'),
    ('tax: đã tra cứu; procurement: đã tra cứu.', 'Thuế: đã tra cứu; Thu mua: đã tra cứu.'),
    ('Hóa đơn F12 cần gọi lại.', 'Hóa đơn cần gọi lại.'),
    ('[Mã lý do không hợp lệ hoặc thiếu bằng chứng tích cực cho mã đỏ.]', 'Chưa đủ bằng chứng để kết luận; cần kiểm tra lại.'),
])
def test_t13_stored_fallbacks_use_readable_labels(text, expected):
    assert humanize_question_text(text).strip() == expected


def test_t13_percent_rounding_preserves_product_names_and_structural_citations():
    name = 'Dung dịch 21.739130% loại tax'
    result = humanize_question_answer({
        'text': f'{name}: đơn giá tăng 21.739130%.',
        'tables': [{'columns':['Mặt hàng','Chênh lệch'], 'rows':[[name,'21.739130%']]}],
        'citations':[{'tool_call_id':'tcl_original', 'values':['21.739130%']}],
    })
    assert result['text'] == f'{name}: đơn giá tăng 21,7%.'
    assert result['tables'][0]['rows'] == [[name,'21,7%']]
    assert result['citations'] == [{'tool_call_id':'tcl_original', 'values':['21,7%']}]

@pytest.mark.parametrize('method,status,expected', [
    ('mandate', 'paid', 'Đã tự duyệt theo quy tắc chi tiền.'),
    ('mandate', 'approved', 'Đã tự duyệt theo quy tắc chi tiền.'),
    ('single', 'paid', 'Đã được Chủ chuỗi duyệt.'),
    (None, 'paid', 'Đã chi.'),
])
def test_t13b_recorded_approval_replaces_owner_proposals(method, status, expected):
    from core.merchant.domain.finding_display import finding_display_text
    for proposal in ['Đề xuất chuyển Chủ chuỗi xem xét duyệt theo quy trình.',
                     'Payment Policy đã được tự duyệt; cần Chủ chuỗi duyệt trước khi chi.',
                     'Kiểm tra điều kiện thanh toán đã được tự duyệt.']:
        shown = finding_display_text('Đã kiểm đủ chứng từ. ' + proposal,
                                     approval_method=method, invoice_status=status)
        assert shown == 'Đã kiểm đủ chứng từ. ' + expected
    assert finding_display_text('Cần Chủ chuỗi duyệt.') == 'Cần Chủ chuỗi duyệt.'


def test_t13b_bot_prose_uses_catalog_labels_and_vietnamese_numbers():
    from core.merchant.domain.finding_display import finding_display_text
    text = ('procurement, tax và treasury; treasury báo; Procurement trả; '
            'Fraud-control, fraud_control; Payment Policy; đổi tài khoản F12 (QT-03); '
            'pack_qty 0.000000; chênh lệch 1100.000046; tăng 21.739130%.')
    assert finding_display_text(text) == (
        'Thu mua, Thuế và Thủ quỹ; Thủ quỹ báo; Thu mua trả; '
        'Chống gian lận và dữ liệu NCC, Chống gian lận và dữ liệu NCC; '
        'Kiểm tra điều kiện thanh toán; đổi tài khoản; '
        'số lượng trong một kiện 0; chênh lệch 1.100; tăng 21,7%.')


def test_t13b_vietnamese_numbers_survive_repeated_display_projection():
    text = 'Chênh lệch 1100.000046; số tiền 1.100 đồng; tăng 21.739130%.'
    expected = 'Chênh lệch 1.100; số tiền 1.100 đồng; tăng 21,7%.'
    assert humanize_question_text(text) == expected
    assert humanize_question_text(expected) == expected


def test_finding_text_keeps_ordinary_words_after_bot():
    from core.merchant.domain.finding_display import finding_display_text
    assert 'các bot gian lận, mua hàng' in finding_display_text('Đã chạy các bot gian lận, mua hàng.')
    assert 'fraud_control' not in finding_display_text('Theo bot fraud_control.')


def test_new_invoice_status_is_unanalysed_in_answer_cells_without_rewriting_names():
    answer = humanize_question_answer({
        'text': 'Công ty new goods',
        'tables': [{'columns': ['NCC', 'Trạng thái'],
                    'rows': [['Công ty new goods', 'new'], ['Đang giao', 'investigating']]}],
    })
    assert answer['text'] == 'Công ty new goods'
    assert answer['tables'][0]['rows'] == [
        ['Công ty new goods', 'Chưa phân tích'], ['Đang giao', 'Đang kiểm tra'],
    ]


@pytest.mark.parametrize('proposal', [
    'cổng thanh toán trả Cần duyệt do thiếu phê duyệt',
    'Payment Gate trả REQUIRE_APPROVAL do APPROVAL_MISSING',
])
def test_recorded_approval_removes_stale_gate_missing_approval_advice(proposal):
    from core.merchant.domain.finding_display import finding_display_text
    text = f'Số dư thấp; {proposal}; Vượt hạn mức ngày.'
    assert finding_display_text(text, approval_method='mandate') == (
        'Số dư thấp. Vượt hạn mức ngày. Đã tự duyệt theo quy tắc chi tiền.'
    )
    # Historical and pending findings retain the Gate preview until approval is recorded.
    assert finding_display_text(text, invoice_status='pending_approval') == humanize_question_text(text)


def test_recorded_approval_keeps_risk_information_in_same_gate_clause():
    from core.merchant.domain.finding_display import finding_display_text
    text = 'cổng thanh toán trả Cần duyệt do thiếu phê duyệt, số dư thấp.'
    assert finding_display_text(text, approval_method='mandate') == (
        'số dư thấp. Đã tự duyệt theo quy tắc chi tiền.'
    )


def test_finding_serializer_preserves_historical_advice_and_evidence():
    from datetime import datetime, timezone
    from core.merchant.application.serializers import serialize_finding
    text = 'cổng thanh toán trả Cần duyệt do thiếu phê duyệt.'
    row = dict(
        finding_id='fnd_original', job_id='job_original', attempt=1, bot_id='treasury',
        bot_version=1, skill_version=1, prompt_hash='original', severity='green',
        severity_reported='green', reason_codes=['OK'],
        reason={'text': text, 'provenance': 'untrusted', 'source': 'bot_reason'},
        evidence=[{'tool_call_id': 'tcl_original'}], provenance='untrusted',
        created_at=datetime(2026, 11, 26, tzinfo=timezone.utc),
    )
    historical = serialize_finding(row)
    assert historical['reason'] == row['reason']
    assert historical['evidence'] == row['evidence']
    current = serialize_finding(row, approval_method='mandate', invoice_status='scheduled')
    assert current['reason'] == {**row['reason'], 'text': 'Đã tự duyệt theo quy tắc chi tiền.'}
    assert current['evidence'] == row['evidence']
    assert row['reason']['text'] == text
