"""Deterministic history projection; never render model, tool or audit payload text."""
from datetime import datetime, timezone

from core.merchant.domain.question_display import BOT_LABELS, STATUS_LABELS, TOOL_LABELS
from core.risk.domain.aggregation import REASON_CODE_RULES


def project_trace(invoice, records):
    users = {r['user_id']: r['name'] for r in records['users']}
    document = 'Hóa đơn ' + ' · '.join(filter(None, (invoice.get('symbol'), invoice.get('number'))))
    document = document.strip() if invoice.get('number') else 'Hóa đơn chưa có số'
    rows = []
    events = sorted(records['outbox'], key=lambda e: e.get('seq', 0))
    event_positions = {id(event): event.get('seq', i + 1) for i, event in enumerate(events)}
    investigation = None
    anchor = 0

    def add(at, actor, description, source, *, facts=(), amount=None, doc=document, step=0):
        if at is None:
            return
        instant = datetime.fromisoformat(at) if isinstance(at, str) else at
        rows.append(dict(order=(anchor, step), investigation=investigation, at=instant.astimezone(timezone.utc).isoformat(), actor=actor,
                         description=description, evidence=dict(source=source, document=doc,
                         facts=list(facts) or [description], amount_vnd=amount)))

    def person(identifier):
        return users.get(identifier, 'PayMatch')

    docs = records['invoice_documents']
    source = {'upload': 'Chứng từ tải lên', 'email': 'Thư nhận hóa đơn',
              'bill_pay': 'Hóa đơn MoMo', 'scenario': 'Chứng từ mô phỏng'}.get(invoice.get('source'), 'Tiếp nhận hóa đơn')
    received_document = (docs[0].get('filename') or document) if docs and invoice.get('source') == 'upload' else document
    add(docs[0]['received_at'] if docs else invoice['created_at'], 'PayMatch',
        'Tiếp nhận hóa đơn', source, doc=received_document)
    jobs = [j for j in records['jobs'] if j.get('task_type', 'investigate_invoice') == 'investigate_invoice']
    starts = [e for e in events if e['type'] == 'invoice.ingested' or
              (e['type'] == 'invoice.status_changed' and e['data'].get('to') == 'investigating')]
    for number, job in enumerate(jobs, 1):
        start = starts[number - 1] if number <= len(starts) else None
        completion = next((e for e in events if e['type'] == 'job.completed' and e['data'].get('job_id') == job['job_id']), None)
        anchor = event_positions[id(start)] + 0.1 if start else (event_positions[id(completion)] - 0.5 if completion else number - 1)
        investigation = dict(number=number, replaced=number < len(jobs))
        facts = [f"Số lần nhận xử lý đã lưu: {job['attempt']}",
                 'Trạng thái hiện tại: ' + STATUS_LABELS.get(job['status'], 'Chưa xác định')]
        add(job['created_at'], 'PayMatch', 'Xếp hàng điều tra', 'Hồ sơ điều tra', facts=facts, step=1)
        add(job.get('started_at'), 'Kế toán trưởng', 'Bắt đầu điều tra', 'Hồ sơ điều tra', facts=facts, step=2)
        _add_job_records(job, records, add)
        add(job.get('completed_at'), 'Kế toán trưởng', 'Kết thúc điều tra', 'Hồ sơ điều tra', facts=facts, step=5)
    investigation = None
    anchor = 0
    for finding in [f for f in records['findings'] if not f.get('job_id')]:
        facts = [REASON_CODE_RULES[c].label_vi for c in finding['reason_codes'] if c in REASON_CODE_RULES]
        facts.append(STATUS_LABELS.get(finding['severity'], 'Chưa xác định'))
        if finding['superseded']:
            facts.append('Đã thay thế')
        add(finding['created_at'], 'PayMatch' if finding['bot_id'] == 'ingest' else BOT_LABELS.get(finding['bot_id'], 'Trợ lý kiểm tra'),
            'Ghi nhận kết luận', 'Kết luận kiểm tra hóa đơn', facts=facts, step=4)
    def position(at, *, before=False):
        # Only business-clock records may be matched to business-clock outbox events.
        matching = [e for e in events if e['occurred_at'] == at]
        if matching:
            return event_positions[id(matching[0])] - 0.25 if before else event_positions[id(matching[-1])]
        earlier = [e for e in events if e['occurred_at'] < at]
        return event_positions[id(earlier[-1])] + 0.25 if earlier else 0

    def resource_position(event_type, field, resource, at):
        event = next((e for e in events if e['type'] == event_type and resource.get(field)
                      and e['data'].get(field) == resource[field]), None)
        return event_positions[id(event)] if event else position(at)

    for approval in records['approvals']:
        anchor = resource_position('approval.created', 'approval_id', approval, approval['created_at'])
        method = {'single': 'Duyệt từng hóa đơn', 'bulk': 'Duyệt hàng loạt', 'mandate': 'Tự duyệt theo quy tắc chi tiền'}[approval['method']]
        add(approval['created_at'], person(approval.get('approver_user_id')), method,
            'Hồ sơ duyệt chi', amount=approval['amount_vnd'], step=8)
        anchor = resource_position('approval.superseded', 'approval_id', approval, approval['superseded_at']) if approval.get('superseded_at') else anchor
        add(approval.get('superseded_at'), 'PayMatch', 'Đã thay thế lần duyệt', 'Hồ sơ duyệt chi', step=8)
    for verification in records['vendor_verifications']:
        anchor = position(verification['created_at'])
        add(verification['created_at'], 'PayMatch', 'Yêu cầu xác minh tài khoản người bán', 'Hồ sơ xác minh người bán', step=7)
        callback = verification.get('callback') or {}
        result = {'confirmed': 'Người bán đã xác nhận', 'denied_by_vendor': 'Người bán phủ nhận yêu cầu',
                  'not_reachable': 'Chưa liên lạc được người bán'}.get(callback.get('result'), 'Đã ghi nhận cuộc gọi xác minh')
        add(callback.get('at'), person(callback.get('by_user_id')), result, 'Cuộc gọi xác minh người bán', step=7)
        add(verification.get('decided_at'), person(verification.get('decided_by')),
            {'approved': 'Đã chấp nhận tài khoản người bán', 'rejected': 'Đã từ chối tài khoản người bán'}.get(verification['status'], 'Đã ghi nhận quyết định xác minh'), 'Hồ sơ xác minh người bán', step=7)
    manual_starts = iter(e for e in starts if e['type'] == 'invoice.status_changed')
    for audit in records['audit_events']:
        anchor = position(audit['created_at'], before=True)
        if audit['action'] == 'invoice.manual_fields_updated':
            start = next((e for e in manual_starts if e['occurred_at'] == audit['created_at']), None)
            if start:
                anchor = event_positions[id(start)] - 0.1
        manual = audit['action'] == 'invoice.manual_fields_updated'
        entered = audit['data'].get('entered', {}) if manual else {}
        add(audit['created_at'], person(audit['actor_id']),
            'Nhập số liệu từ chứng từ' if manual else 'Ghi nhận thao tác trên hóa đơn',
            'Nhật ký thao tác hóa đơn', amount=entered.get('total_vnd'), step=7)
    for event in events:
        anchor = event_positions[id(event)]
        if event['type'] == 'invoice.status_changed':
            label = STATUS_LABELS.get(event['data'].get('to'))
            if label:
                previous = STATUS_LABELS.get(event['data'].get('from'), 'Chưa xác định')
                add(event['occurred_at'], 'PayMatch', f'Từ {previous} sang {label}', 'Sự kiện hóa đơn', step=6)
    for intent in records['intents']:
        # Core's payment transition anchors Gate history without comparing Gate timestamps.
        payment_start = next((e for e in events if e['type'] == 'invoice.status_changed'
                              and e['data'].get('to') == 'paying'), None)
        payment_end = next((e for e in events if e['type'] == 'invoice.status_changed'
                            and e['data'].get('to') in ('paid', 'payment_failed')), None)
        anchor = (event_positions[id(payment_start)] + 0.1 if payment_start else
                  event_positions[id(payment_end)] - 0.1 if payment_end else max(event_positions.values(), default=0))
        facts = ['Trạng thái hiện tại: ' + ('Đã tạo lệnh' if intent['status'] == 'created' else STATUS_LABELS.get(intent['status'], 'Chưa xác định'))]
        for field, description in (('created_at', 'Tạo lệnh chi'), ('authorized_at', 'Đã cho phép chi'),
                                   ('executed_at', 'Gửi lệnh chuyển tiền'), ('settled_at', 'Đã chi tiền')):
            add(intent.get(field), 'Cổng thanh toán PayMatch', description, 'Hồ sơ lệnh chi',
                amount=intent['amount_vnd'], facts=facts if field == 'created_at' else (), step=9)
    for escrow in records['escrows']:
        anchor = max(event_positions.values(), default=0)
        for field, description in (('created_at', 'Đang giữ cọc'), ('released_at', 'Đã giải ngân cọc'),
                                   ('refunded_at', 'Đã hoàn cọc')):
            add(escrow.get(field), 'Cổng thanh toán PayMatch', description, 'Hồ sơ cọc của đơn nhập hàng', amount=escrow['amount_vnd'], step=10)
    # Outbox sequence orders blocks; steps order records inside a block, regardless of clock skew.
    rows.sort(key=lambda row: row['order'])
    return [{k: v for k, v in row.items() if k != 'order'} for row in rows]


def _add_job_records(job, records, add):
    calls_by_source = {}
    for call in records['tool_calls']:
        if call.get('job_id') == job['job_id']:
            calls_by_source.setdefault(call['tool_id'], []).append(call)
    for tool_id, calls in calls_by_source.items():
        source = TOOL_LABELS.get(tool_id, 'Nguồn đối chiếu')
        failures = sum(bool(call['error']) for call in calls)
        actors = dict.fromkeys(BOT_LABELS.get(call['bot_id'], 'Trợ lý kiểm tra') for call in calls)
        add(calls[0]['created_at'], ', '.join(actors),
            f'Đối chiếu nguồn dữ liệu · {source} ({len(calls)} lượt)', source,
            facts=[f'Số lượt tra cứu: {len(calls)}', f'Thành công: {len(calls) - failures}',
                   f'Thất bại: {failures}'], step=3)
    for finding in records['findings']:
        if finding.get('job_id') != job['job_id']:
            continue
        facts = [REASON_CODE_RULES[c].label_vi for c in finding['reason_codes'] if c in REASON_CODE_RULES]
        facts.append(STATUS_LABELS.get(finding['severity'], 'Chưa xác định'))
        if finding['superseded']:
            facts.append('Đã thay thế')
        add(finding['created_at'], 'PayMatch' if finding['bot_id'] == 'ingest' else BOT_LABELS.get(finding['bot_id'], 'Trợ lý kiểm tra'),
            'Ghi nhận kết luận', 'Kết luận kiểm tra hóa đơn', facts=facts, step=4)
