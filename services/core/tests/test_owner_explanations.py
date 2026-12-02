from core.merchant.domain.analysis import analysis_row
from core.merchant.domain.digest import SOURCE_LABELS, _reason_label_vi
from core.merchant.domain.finding_display import finding_display_text


def test_owner_reason_labels_explain_business_and_next_step_without_changing_risk():
    from core.risk.domain.aggregation import REASON_CODE_RULES
    assert 'người bán' in _reason_label_vi('HIDDEN_INSTRUCTION')
    assert 'kiểm tra lại' in _reason_label_vi('BOT_INVALID_OUTPUT')
    assert _reason_label_vi('FUTURE_CODE') == 'Cần kiểm tra thêm'
    assert REASON_CODE_RULES['HIDDEN_INSTRUCTION'].floor == 'red'
    assert 'không đúng định dạng' not in finding_display_text('BOT_INVALID_OUTPUT')


def test_sources_do_not_invent_a_channel_for_simulated_input():
    assert SOURCE_LABELS['scenario'] == 'Tiếp nhận hóa đơn'
    assert SOURCE_LABELS['email'] == 'Email'
    assert SOURCE_LABELS['upload'] == 'Tải lên'


def test_analysis_explains_signed_ask_first_policy_and_retains_payment_semantics():
    invoice = dict(invoice_id='any', status='pending_approval', severity='green', reason_codes=['OK'],
                   source='scenario', total_vnd=123, mandate_mode='ask_first')
    job = dict(job_id='any', status='completed')
    row = analysis_row(invoice, job, 'owner')
    assert 'hỏi chủ chuỗi trước khi chi' in row['reason']
    assert row['auto_paid_vnd'] is None
    assert row['primary_action'] == 'Duyệt'
    invoice.update(status='paid', approval_method='single')
    row = analysis_row(invoice, job, 'owner')
    assert row['auto_paid_vnd'] is None
    assert row['total_vnd'] == 123
