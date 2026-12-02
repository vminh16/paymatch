"""Trace through merchant HTTP: record history, permission and source failure."""
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace

import pytest
from test_money_http import money_http, anyio_backend  # noqa: F401
from core.shared.ids import new_id
from core.tools.ports import UpstreamToolError


@pytest.fixture
async def trace_http(money_http):
    h = money_http
    d = h.db
    h.invoice_id = new_id('inv')
    d.inv = dict(invoice_id=h.invoice_id, tenant_id=d.tenant, store_id='shop', document_id='document',
                 purchase_order_id='order', source='upload', created_at=d.now, symbol='C26', number='12',
                 manual_fields=None)
    d.records = {
        'invoice_documents': [dict(received_at=d.now, filename='Hóa đơn tháng mười.pdf')],
        'users': [dict(user_id='person', name='Nguyễn Lan')],
        'jobs': [dict(job_id='job-old', task_type='investigate_invoice', created_at=d.now, started_at=d.now, completed_at=d.now, status='completed', attempt=2)],
        'findings': [dict(job_id='job-old', created_at=d.now, bot_id='tax', reason_codes=['NON_XML_SOURCE'], severity='yellow', superseded=True, reason={'text':'<x>BAD_CODE</x>'})],
        'tool_calls': [dict(job_id='job-old', created_at=d.now, bot_id='tax', tool_id='einvoice_portal', error=None, output={'text':'SECRET_RAW'})],
        'approvals': [dict(created_at=d.now, approver_user_id='person', method='single', amount_vnd=110000, superseded_at=d.now+timedelta(seconds=1))],
        'vendor_verifications': [dict(created_at=d.now, callback={'at':d.now.isoformat(), 'by_user_id':'person', 'result':'confirmed'}, decided_at=d.now, decided_by='person', status='approved')],
        'audit_events': [dict(created_at=d.now, actor_id='person', action='invoice.manual_fields_updated', data={'entered':{'total_vnd':110000}})],
        'outbox': [dict(occurred_at=d.now, type='invoice.status_changed', data={'from':'pending_approval', 'to':'rejected'})],
        'payment_intent_links': [dict(payment_intent_id='intent')],
        'escrow_links': [dict(escrow_id='escrow')],
    }
    h.gate.get_intent = lambda **kw: dict(tenant_id=d.tenant, invoice_id=h.invoice_id, created_at=d.now.isoformat(), authorized_at=d.now.isoformat(), executed_at=None, settled_at=None, status='authorized', amount_vnd=110000)
    h.gate.get_escrow = lambda **kw: dict(purchase_order_id='order', source_invoice_id=h.invoice_id, release_invoice_id=None, created_at=d.now.isoformat(), released_at=None, refunded_at=None, status='held', amount_vnd=110000)
    original = d.execute
    def execute(sql, params=()):
        if sql.lstrip().startswith('SELECT'):
            if 'FROM core.invoices' in sql:
                rows = [deepcopy(d.inv)] if params == (d.tenant, h.invoice_id) and d.inv['tenant_id'] == d.tenant else []
            else:
                table = next((t for t in d.records if 'FROM core.'+t+' ' in sql+' '), None)
                if table is None: return original(sql, params)
                assert params[0] == d.tenant
                rows = deepcopy(d.records[table])
            return SimpleNamespace(fetchone=lambda: rows[0] if rows else None, fetchall=lambda: rows)
        return original(sql, params)
    d.execute = execute
    h.path = '/m/invoices/'+h.invoice_id+'/trace'
    return h


@pytest.mark.anyio
async def test_trace_history_has_code_labels_openable_evidence_and_no_raw_payload(trace_http):
    from paymatch_contracts.merchant import InvoiceTrace
    h = trace_http
    for role in ('owner', 'accountant'):
        response = await h.client.get(h.path, headers=h.headers(role))
        assert response.status_code == 200, response.text
        InvoiceTrace.model_validate(response.json())
        items = response.json()['items']
        assert len(items) >= 13
        assert [r['at'] for r in items] == sorted(r['at'] for r in items)
        assert any(r['actor'] == 'Nguyễn Lan' for r in items)
        for text in ('Tiếp nhận hóa đơn', 'Thuế', 'Đối chiếu', 'Nhập số liệu', 'Đã từ chối', 'Đã cho phép chi', 'Đang giữ cọc', 'Đã thay thế'):
            assert text in response.text, text
        for text in ('SECRET_RAW', 'BAD_CODE', '<x>', 'NON_XML_SOURCE', 'einvoice_portal', 'job-old', 'authorized', 'superseded'):
            assert text not in response.text
        assert all(r['evidence']['source'] and r['evidence']['document'] and r['evidence']['facts'] for r in items)


@pytest.mark.anyio
async def test_trace_keeps_business_order_when_records_share_one_time(trace_http):
    # Demo data stamps every record with the same business time; alphabetical ties put payment before receipt.
    h = trace_http
    descriptions = [r['description'] for r in (await h.client.get(h.path, headers=h.headers('owner'))).json()['items']]
    expected = ['Tiếp nhận hóa đơn', 'Xếp hàng điều tra', 'Bắt đầu điều tra', 'Đối chiếu nguồn dữ liệu · Tra cứu cổng hóa đơn điện tử (1 lượt)',
                'Ghi nhận kết luận', 'Kết thúc điều tra', 'Từ Chờ duyệt sang Đã từ chối', 'Duyệt từng hóa đơn', 'Tạo lệnh chi', 'Đã cho phép chi']
    assert [d for d in descriptions if d in expected] == expected


@pytest.mark.anyio
async def test_trace_checks_tenant_and_store_before_reading_sources(trace_http):
    h = trace_http
    def forbidden_source(**kw):
        raise AssertionError('Sources must not be read before scope checks')
    h.gate.get_intent = forbidden_source
    h.gate.get_escrow = forbidden_source
    assert (await h.client.get(h.path, headers=h.headers('store_manager'))).status_code == 404
    h.db.inv['tenant_id'] = 'other'
    assert (await h.client.get(h.path, headers=h.headers())).status_code == 404
    assert (await h.client.get(h.path)).status_code == 401


@pytest.mark.anyio
async def test_trace_gate_failure_never_returns_partial_history(trace_http):
    h = trace_http
    def fail(**kw): raise UpstreamToolError('UPSTREAM_UNAVAILABLE', 'raw English')
    h.gate.get_intent = fail
    response = await h.client.get(h.path, headers=h.headers())
    assert response.status_code == 503
    assert 'Không tải được' in response.json()['detail']
    assert 'raw English' not in response.text

@pytest.mark.anyio
async def test_trace_uses_stored_callback_and_manual_entry_fields(trace_http):
    h = trace_http
    h.db.records['vendor_verifications'][0]['callback'] = {
        'at': (h.db.now + timedelta(seconds=30)).isoformat(), 'by_user_id': 'person',
        'result': 'not_reachable', 'note': 'SECRET_RAW', 'called_phone_on_file': True,
    }
    h.db.records['audit_events'][0]['data'] = {'entered': {'total_vnd': 120000}, 'before': {'total_vnd': 1}}
    response = await h.client.get(h.path, headers=h.headers())
    assert response.status_code == 200
    items = response.json()['items']
    callback = next(row for row in items if row['description'] == 'Chưa liên lạc được người bán')
    assert callback['actor'] == 'Nguyễn Lan'
    assert callback['at'] == (h.db.now + timedelta(seconds=30)).isoformat()
    manual = next(row for row in items if row['description'] == 'Nhập số liệu từ chứng từ')
    assert manual['evidence']['amount_vnd'] == 120000
    assert 'SECRET_RAW' not in response.text

@pytest.mark.anyio
@pytest.mark.parametrize('source', ['intent_missing', 'intent_other_tenant', 'escrow_missing', 'escrow_other_order'])
async def test_trace_rejects_missing_or_mismatched_linked_resources(trace_http, source):
    h = trace_http
    if source == 'intent_missing':
        h.gate.get_intent = lambda **kw: None
    elif source == 'intent_other_tenant':
        h.gate.get_intent = lambda **kw: dict(tenant_id='another', invoice_id=h.invoice_id)
    elif source == 'escrow_missing':
        h.gate.get_escrow = lambda **kw: None
    else:
        h.gate.get_escrow = lambda **kw: dict(purchase_order_id='another')
    response = await h.client.get(h.path, headers=h.headers())
    assert response.status_code == 503
    assert 'items' not in response.json()
    assert 'Không tải được truy vết' in response.json()['detail']

@pytest.mark.anyio
async def test_trace_allows_assigned_store_manager_without_mutating_invoice(trace_http):
    from httpx import ASGITransport, AsyncClient
    from core.entrypoints.merchant_api import create_merchant_app
    from core.shared.clock import FixedClock
    from core.shared.config import CoreSettings
    from core.shared.jwt_tokens import Ed25519KeyManager

    h = trace_http
    keys = Ed25519KeyManager()
    app = create_merchant_app(CoreSettings(), db=h.db, gate_client=h.gate,
                              session_keys=keys, clock=FixedClock(h.db.now))
    token = keys.sign(dict(iss='core', aud='merchant-api', sub='person', tenant_id=h.db.tenant,
                          role='store_manager', store_ids=['shop'], exp=int(h.db.now.timestamp())+3600))
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        response = await client.get(h.path, headers={'Authorization': 'Bearer '+token})
    assert response.status_code == 200, response.text
    assert any(row['description'] == 'Tiếp nhận hóa đơn' for row in response.json()['items'])
    assert h.db.inv['number'] == '12'

@pytest.mark.anyio
async def test_trace_labels_a_created_payment_without_inventing_authorization(trace_http):
    h = trace_http
    h.gate.get_intent = lambda **kw: dict(tenant_id=h.db.tenant, invoice_id=h.invoice_id,
        created_at=h.db.now.isoformat(), status='created', amount_vnd=110000)
    response = await h.client.get(h.path, headers=h.headers())
    assert response.status_code == 200
    payments = [row for row in response.json()['items'] if row['evidence']['source'] == 'Hồ sơ lệnh chi']
    assert len(payments) == 1
    assert payments[0]['description'] == 'Tạo lệnh chi'
    assert payments[0]['evidence']['facts'] == ['Trạng thái hiện tại: Đã tạo lệnh']

@pytest.mark.anyio
async def test_trace_preserves_uploaded_names_but_labels_system_documents(trace_http):
    h = trace_http
    filename = 'inv_01M88CMHND5A2ET0YSWY4D3S90.pdf'
    h.db.records['invoice_documents'][0]['filename'] = filename
    uploaded = await h.client.get(h.path, headers=h.headers())
    assert uploaded.status_code == 200
    assert filename in uploaded.text
    h.db.inv['source'] = 'scenario'
    generated = await h.client.get(h.path, headers=h.headers())
    assert generated.status_code == 200
    ingest = next(row for row in generated.json()['items'] if row['description'] == 'Tiếp nhận hóa đơn')
    assert ingest['evidence']['document'] == 'Hóa đơn C26 · 12'
    assert filename not in generated.text
    assert 'Chứng từ mô phỏng' in generated.text


@pytest.mark.anyio
async def test_trace_start_uses_causality_even_with_legacy_wall_clock(trace_http):
    h = trace_http
    h.db.records['jobs'][0]['started_at'] += timedelta(days=4)
    rows = (await h.client.get(h.path, headers=h.headers())).json()['items']
    descriptions = [r['description'] for r in rows]
    assert descriptions.index('Xếp hàng điều tra') < descriptions.index('Bắt đầu điều tra') < descriptions.index('Ghi nhận kết luận') < descriptions.index('Kết thúc điều tra')


@pytest.mark.anyio
async def test_trace_groups_two_jobs_with_manual_entry_between_outbox_events(trace_http):
    h = trace_http
    r = h.db.records
    r['jobs'].append(dict(r['jobs'][0], job_id='job-new', attempt=1))
    r['findings'].append(dict(r['findings'][0], job_id='job-new', bot_id='treasury', superseded=False))
    r['tool_calls'].append(dict(r['tool_calls'][0], job_id='job-new', tool_id='account_balance'))
    r['outbox'] = [
        dict(seq=1000, occurred_at=h.db.now, type='invoice.ingested', data={}),
        dict(seq=1018, occurred_at=h.db.now, type='job.completed', data={'job_id':'job-old'}),
        dict(seq=1019, occurred_at=h.db.now, type='invoice.status_changed', data={'from':'investigating','to':'pending_approval'}),
        dict(seq=1020, occurred_at=h.db.now, type='invoice.status_changed', data={'from':'pending_approval','to':'investigating'}),
        dict(seq=1054, occurred_at=h.db.now, type='job.completed', data={'job_id':'job-new'}),
    ]
    rows = (await h.client.get(h.path, headers=h.headers())).json()['items']
    groups = [[row for row in rows if (row.get('investigation') or {}).get('number') == n] for n in (1, 2)]
    assert [[r['description'] for r in group] for group in groups] == [
        ['Xếp hàng điều tra','Bắt đầu điều tra','Đối chiếu nguồn dữ liệu · Tra cứu cổng hóa đơn điện tử (1 lượt)','Ghi nhận kết luận','Kết thúc điều tra'],
        ['Xếp hàng điều tra','Bắt đầu điều tra','Đối chiếu nguồn dữ liệu · Tra cứu số dư (1 lượt)','Ghi nhận kết luận','Kết thúc điều tra'],
    ]
    assert all(row['investigation']['replaced'] for row in groups[0])
    assert all(not row['investigation']['replaced'] for row in groups[1])
    assert groups[0][3]['actor'] == 'Thuế'
    assert groups[1][3]['actor'] == 'Thủ quỹ'
    manual = next(r for r in rows if r['description'] == 'Nhập số liệu từ chứng từ')
    assert rows.index(groups[0][-1]) < rows.index(manual) < rows.index(groups[1][0])


@pytest.mark.anyio
async def test_trace_status_line_shows_both_states_in_vietnamese(trace_http):
    h = trace_http
    h.db.records['outbox'][0]['data']['from'] = 'pending_approval'
    rows = (await h.client.get(h.path, headers=h.headers())).json()['items']
    assert any(r['description'] == 'Từ Chờ duyệt sang Đã từ chối' for r in rows)


@pytest.mark.anyio
async def test_trace_collapses_one_source_per_job_and_keeps_failure_count(trace_http):
    h = trace_http
    original = h.db.records['tool_calls'][0]
    h.db.records['tool_calls'] = [original, dict(original), dict(original, error={'code':'FORBIDDEN'})]
    rows = (await h.client.get(h.path, headers=h.headers())).json()['items']
    lookups = [r for r in rows if r['description'].startswith('Đối chiếu nguồn dữ liệu')]
    assert len(lookups) == 1
    assert lookups[0]['description'] == 'Đối chiếu nguồn dữ liệu · Tra cứu cổng hóa đơn điện tử (3 lượt)'
    assert lookups[0]['evidence']['facts'] == ['Số lượt tra cứu: 3', 'Thành công: 2', 'Thất bại: 1']


@pytest.mark.anyio
async def test_trace_payment_current_status_appears_once_with_all_four_steps(trace_http):
    h = trace_http
    h.gate.get_intent = lambda **kw: dict(tenant_id=h.db.tenant, invoice_id=h.invoice_id,
        created_at=h.db.now, authorized_at=h.db.now, executed_at=h.db.now, settled_at=h.db.now,
        status='settled', amount_vnd=110000)
    rows = (await h.client.get(h.path, headers=h.headers())).json()['items']
    payments = [r for r in rows if r['evidence']['source'] == 'Hồ sơ lệnh chi']
    assert [r['description'] for r in payments] == ['Tạo lệnh chi','Đã cho phép chi','Gửi lệnh chuyển tiền','Đã chi tiền']
    assert sum(f.startswith('Trạng thái hiện tại:') for r in payments for f in r['evidence']['facts']) == 1


@pytest.mark.anyio
async def test_trace_ingest_finding_actor_is_paymatch(trace_http):
    h = trace_http
    h.db.records['findings'][0]['bot_id'] = 'ingest'
    rows = (await h.client.get(h.path, headers=h.headers())).json()['items']
    assert next(r for r in rows if r['description'] == 'Ghi nhận kết luận')['actor'] == 'PayMatch'


@pytest.mark.anyio
async def test_trace_payment_and_approval_follow_core_event_causality_not_gate_time(trace_http):
    h = trace_http
    h.db.records['approvals'][0]['approval_id'] = 'approval'
    h.db.records['outbox'] = [
        dict(seq=10, occurred_at=h.db.now, type='job.completed', data={'job_id':'job-old'}),
        dict(seq=11, occurred_at=h.db.now, type='invoice.status_changed', data={'from':'investigating','to':'pending_approval'}),
        dict(seq=12, occurred_at=h.db.now, type='approval.created', data={'approval_id':'approval'}),
        dict(seq=13, occurred_at=h.db.now, type='invoice.status_changed', data={'from':'pending_approval','to':'paying'}),
        dict(seq=14, occurred_at=h.db.now, type='invoice.status_changed', data={'from':'paying','to':'paid'}),
    ]
    h.gate.get_intent = lambda **kw: dict(tenant_id=h.db.tenant, invoice_id=h.invoice_id,
        created_at='2099-01-01T00:00:00Z', authorized_at='2099-01-01T00:00:00Z',
        executed_at='2099-01-01T00:00:00Z', settled_at='2099-01-01T00:00:00Z', status='settled', amount_vnd=110000)
    rows = (await h.client.get(h.path, headers=h.headers())).json()['items']
    descriptions = [r['description'] for r in rows]
    assert descriptions.index('Kết thúc điều tra') < descriptions.index('Duyệt từng hóa đơn') < descriptions.index('Tạo lệnh chi') < descriptions.index('Đã chi tiền') < descriptions.index('Từ Đang chi sang Đã chi')


@pytest.mark.anyio
async def test_shared_status_labels_keep_existing_paid_trace_transition(trace_http):
    h = trace_http
    h.db.records['outbox'] = [
        dict(occurred_at=h.db.now, type='invoice.status_changed',
             data={'from': 'scheduled', 'to': 'paid'}),
    ]
    response = await h.client.get(h.path, headers=h.headers('owner'))
    assert response.status_code == 200, response.text
    assert 'Từ Đã xếp lịch sang Đã chi' in [row['description'] for row in response.json()['items']]
