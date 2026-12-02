"""Merchant analysis reasons remain readable without changing payment semantics."""
from core.merchant.domain.analysis import analysis_row


def test_analysis_labels_put_red_reasons_first_and_preserve_legacy_reason():
    invoice = dict(invoice_id='invoice', source='email', status='blocked', severity='red',
                   reason_codes=['VAT_DEDUCTION_RISK', 'HIDDEN_INSTRUCTION', 'NO_GOODS_RECEIPT',
                                 'PAYEE_CHANGE_REQUEST', 'OK', 'VAT_DEDUCTION_RISK'])
    row = analysis_row(invoice, dict(job_id='job', status='completed'), 'owner')
    assert row['reason_labels'] == [
        'Nội dung người bán có dấu hiệu can thiệp kiểm tra; xem chứng từ và cách xử lý an toàn',
        'Yêu cầu đổi tài khoản thụ hưởng',
        'Rủi ro khấu trừ thuế GTGT',
        'Chưa có phiếu nhập kho',
    ]
    assert row['reason'] == (
        'Rủi ro khấu trừ thuế GTGT; '
        'Nội dung người bán có dấu hiệu can thiệp kiểm tra; xem chứng từ và cách xử lý an toàn; '
        'Chưa có phiếu nhập kho; Yêu cầu đổi tài khoản thụ hưởng; Rủi ro khấu trừ thuế GTGT'
        ' Mở bằng chứng để xem cách xử lý hoặc từ chối.'
    )
    assert row['primary_action'] == 'Xem lý do'
    assert row['status'] == 'blocked'
    assert row['auto_paid_vnd'] is None


def test_analysis_unknown_reason_is_neutral_and_never_leaks_code():
    invoice = dict(invoice_id='invoice', source='upload', status='blocked', severity='red',
                   reason_codes=['FUTURE_CODE', 'PAYEE_CHANGE_REQUEST', 'FUTURE_CODE'])
    row = analysis_row(invoice, dict(job_id='job', status='completed'), 'owner')
    assert row['reason_labels'] == ['Yêu cầu đổi tài khoản thụ hưởng', 'Cần kiểm tra thêm']
    assert 'FUTURE_CODE' not in row['reason']


def test_analysis_without_risks_keeps_signed_policy_and_payment_explanation():
    invoice = dict(invoice_id='invoice', source='email', status='pending_approval', severity='green',
                   reason_codes=['OK'], mandate_mode='ask_first', total_vnd=123)
    job = dict(job_id='job', status='completed')
    row = analysis_row(invoice, job, 'owner')
    assert row['reason_labels'] == []
    assert row['reason'] == 'Quy tắc đã ký yêu cầu hỏi chủ chuỗi trước khi chi; cần chủ chuỗi xem và duyệt.'
    assert row['primary_action'] == 'Duyệt'
    assert row['auto_paid_vnd'] is None
    invoice.update(status='paid', approval_method='mandate')
    invoice.pop('reason_codes')
    row = analysis_row(invoice, job, 'accountant')
    assert row['reason_labels'] == []
    assert row['reason'] == 'An toàn theo quy tắc chi đã ký; cổng thanh toán kiểm lại và đã chi thành công.'
    assert row['auto_paid_vnd'] == 123
    assert row['primary_action'] == 'Xem biên nhận'
