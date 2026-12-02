"""Code-owned analysis proposal and result text; no model decides membership or money."""
from core.merchant.domain.digest import SOURCE_LABELS
from core.merchant.domain.reason_labels import owner_reason_label
from core.risk.domain.aggregation import REASON_CODE_RULES, SEVERITY_RANK


def analysis_proposal(invoices: list[dict]) -> dict | None:
    if not invoices:
        return None
    total = sum(i['total_vnd'] for i in invoices if i.get('total_vnd') is not None)
    missing = sum(i.get('total_vnd') is None for i in invoices)
    sources = sorted({SOURCE_LABELS.get(i['source'], 'Nguồn khác') for i in invoices})
    amount = f"{total:,}".replace(',', '.') + 'đ'
    summary = f"Đã thu thập {len(invoices)} hóa đơn mới từ {', '.join(sources)}, tổng tiền đã biết {amount}; tất cả chưa phân tích."
    if missing:
        summary += f" Có {missing} hóa đơn chưa có số tiền, cần bổ sung từ chứng từ."
    return dict(invoice_ids=[i['invoice_id'] for i in invoices], count=len(invoices), total_vnd=total,
                unknown_amount_count=missing, source_labels=sources, summary=summary,
                label=f"Phân tích {len(invoices)} hóa đơn mới")


def analysis_row(invoice: dict, job: dict, role: str) -> dict:
    status = invoice['status']
    auto_paid = status == 'paid' and invoice.get('approval_method') == 'mandate'
    codes = dict.fromkeys(c for c in invoice.get('reason_codes', []) if c != 'OK')
    ordered_codes = sorted(codes, key=lambda c: (
        SEVERITY_RANK[REASON_CODE_RULES[c].floor] if c in REASON_CODE_RULES else SEVERITY_RANK['yellow']
    ), reverse=True)
    labels = [owner_reason_label(c) for c in invoice.get('reason_codes', []) if c != 'OK']
    if auto_paid:
        reason = 'An toàn theo quy tắc chi đã ký; cổng thanh toán kiểm lại và đã chi thành công.'
    elif status == 'paid':
        reason = 'Đã thanh toán thành công sau phê duyệt.'
    elif job['status'] == 'failed':
        reason = 'Phân tích chưa hoàn tất; mở hóa đơn để kiểm tra và thử lại.'
    elif status == 'blocked':
        reason = '; '.join(labels) or 'Hóa đơn bị chặn vì rủi ro cần kiểm tra.'
        reason += ' Mở bằng chứng để xem cách xử lý hoặc từ chối.'
    elif status == 'pending_approval':
        policy = {
            'ask_first': 'Quy tắc đã ký yêu cầu hỏi chủ chuỗi trước khi chi',
            'review_only': 'Quy tắc đã ký chỉ cho đối soát, chưa cho tự chi',
        }.get(invoice.get('mandate_mode'), 'Chưa đủ điều kiện tự chi; mở hóa đơn để xem quy tắc và kiểm tra của cổng thanh toán')
        reason = ('; '.join(labels) or policy) + '; cần chủ chuỗi xem và duyệt.'
    elif status == 'scheduled':
        reason = 'Đã lên lịch theo quy tắc chi; chưa chi tiền, sẽ được cổng thanh toán kiểm lại khi đến hạn.'
    elif status in {'approved', 'auto_pay_eligible', 'paying'}:
        reason = 'Đang chờ cổng thanh toán kiểm lại và thực hiện chi theo quy tắc.'
    elif status == 'investigating':
        reason = 'Đội trợ lý đang kiểm tra hóa đơn.'
    elif status == 'rejected':
        reason = 'Chủ chuỗi đã từ chối hóa đơn này.'
    elif status == 'payment_failed':
        reason = 'Chi tiền chưa thành công; mở hóa đơn để xem lý do và xử lý.'
    else:
        reason = '; '.join(labels) or 'Mở hóa đơn để xem kết quả kiểm tra.'
    action = 'Xem biên nhận' if status == 'paid' else (
        'Duyệt' if status == 'pending_approval' and role == 'owner' and invoice.get('mandate_mode') != 'review_only'
        else 'Xem lý do')
    return dict(invoice_id=invoice['invoice_id'], job_id=job['job_id'],
                vendor_name=invoice.get('vendor_name') or 'Người bán chưa có trong danh bạ',
                total_vnd=invoice.get('total_vnd'), source_label=SOURCE_LABELS.get(invoice['source'], 'Nguồn khác'),
                status=status, severity=invoice.get('severity'), job_status=job['status'],
                bot_states=list(job.get('bot_states') or []), reason=reason,
                reason_labels=[owner_reason_label(c) for c in ordered_codes],
                auto_paid_vnd=invoice.get('total_vnd') if auto_paid else None, primary_action=action)
