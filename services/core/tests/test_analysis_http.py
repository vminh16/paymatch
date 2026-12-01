"""Day flow through merchant HTTP; only the PostgreSQL boundary is faked."""
from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace

import pytest
import asyncio
from contextlib import suppress
from httpx import ASGITransport, AsyncClient
from paymatch_contracts import merchant as models

from core.entrypoints.merchant_api import create_merchant_app
from core.shared.clock import FixedClock
from core.shared.config import CoreSettings
from core.shared.ids import new_id
from core.shared.jwt_tokens import Ed25519KeyManager
from test_mandate_http import MemoryDatabase


class AnalysisDatabase(MemoryDatabase):
    def __init__(self):
        super().__init__()
        self.user = new_id('usr')
        self.conversation = dict(conversation_id=new_id('cnv'), tenant_id=self.tenant, user_id=self.user,
                                 context=None, status='open', analysis_batches=[], updated_at=self.now)
        self.messages = [dict(role='user', text='Hôm nay có gì?')]
        self.invoices = [dict(invoice_id=new_id('inv'), tenant_id=self.tenant, status='new', total_vnd=26500000,
                              source='email', severity=None, store_id=None, reason_codes=[], vendor_name='Cà phê Tây Nguyên',
                              updated_at=self.now, approval_method=None)]
        self.jobs = {}
        self.events = []

    @contextmanager
    def connect(self, *, role, tenant_id):
        self.scope = tenant_id
        snapshot = deepcopy(self.__dict__)
        try:
            yield self
        except Exception:
            self.__dict__.update(snapshot)
            raise

    def execute(self, sql, params=()):
        sql = ' '.join(sql.split())
        rows = []
        if 'FROM core.conversations' in sql:
            c = self.conversation
            rows = [deepcopy(c)] if params == (c['tenant_id'], c['conversation_id'], c['user_id']) else []
        elif 'FROM core.conversation_messages' in sql:
            rows = self.messages
        elif sql.startswith('SELECT') and 'FROM core.invoices' in sql:
            assert params[0] == self.scope
            rows = [deepcopy(i) for i in self.invoices if i['tenant_id'] == self.scope
                    and (i['status'] == 'new' if "status = 'new'" in sql else i['invoice_id'] in params[1])]
        elif sql.startswith('SELECT') and 'FROM core.jobs' in sql:
            rows = [deepcopy(j) for j in self.jobs.values() if j['tenant_id'] == self.scope and j['job_id'] in params[1]]
        elif sql.startswith('UPDATE core.invoices'):
            for i in self.invoices:
                if i['tenant_id'] == params[1] and i['invoice_id'] == params[2] and i['status'] == 'new':
                    i.update(status='investigating', updated_at=params[0]); rows = [deepcopy(i)]
        elif sql.startswith('INSERT INTO core.jobs'):
            job, tenant, subject, invoice, now, _ = params
            self.jobs[job] = dict(job_id=job, tenant_id=tenant, subject=subject.obj, invoice_id=invoice,
                                  status='queued', bot_states=[], updated_at=now)
        elif sql.startswith('UPDATE core.conversations'):
            self.conversation.update(analysis_batches=params[0].obj, updated_at=params[1])
        elif sql.startswith('INSERT INTO core.outbox') or sql.startswith('INSERT INTO core.sse_events'):
            self.events.append(sql)
        else:
            return super().execute(sql, params)
        return SimpleNamespace(fetchone=lambda: rows[0] if rows else None, fetchall=lambda: deepcopy(rows))


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def analysis():
    db, keys = AnalysisDatabase(), Ed25519KeyManager()
    clock = FixedClock(db.now)
    app = create_merchant_app(CoreSettings(sse_max_idle_seconds=.01, sse_poll_interval_s=.005), db=db, clock=clock, security_clock=clock, session_keys=keys)
    def headers(role='owner', tenant=None, user=None, key=None):
        return {'Authorization': 'Bearer ' + keys.sign(dict(iss='core', aud='merchant-api', sub=user or db.user,
                tenant_id=tenant or db.tenant, role=role, exp=int(db.now.timestamp())+3600)),
                'Idempotency-Key': key or new_id('key')}
    async def tick():
        while True:
            await asyncio.sleep(.01)
    ticker = asyncio.create_task(tick())
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
            yield SimpleNamespace(client=client, db=db, headers=headers,
                                  path=f"/m/conversations/{db.conversation['conversation_id']}/analysis")
    finally:
        ticker.cancel()
        with suppress(asyncio.CancelledError):
            await ticker


@pytest.mark.anyio
async def test_asking_only_proposes_code_selected_new_invoices_and_never_queues(analysis):
    h = analysis
    h.db.invoices += [dict(h.db.invoices[0], invoice_id=new_id('inv'), total_vnd=None, source='bill_pay'),
                      dict(h.db.invoices[0], invoice_id=new_id('inv'), status='paid', total_vnd=999),
                      dict(h.db.invoices[0], invoice_id=new_id('inv'), tenant_id=new_id('ten'), total_vnd=999)]
    for question in ('Hôm nay có gì?', 'phân tích đi'):
        h.db.messages[0]['text'] = question
        response = await h.client.get(h.path, headers=h.headers())
        assert response.status_code == 200, response.text
        data = models.ConversationAnalysis.model_validate(response.json())
        assert data.proposal.count == 2
        assert data.proposal.total_vnd == 26500000
        assert data.proposal.unknown_amount_count == 1
        assert data.proposal.label == 'Phân tích 2 hóa đơn mới'
        assert 'chưa phân tích' in data.proposal.summary.lower()
        assert set(data.proposal.source_labels) == {'Email', 'Hóa đơn điện nước'}
        assert len(data.proposal.invoice_ids) == 2
        assert data.batches == []
        assert h.db.jobs == {}


@pytest.mark.anyio
async def test_click_starts_once_restores_membership_and_keeps_agent_subject_unchanged(analysis):
    h = analysis
    h.db.invoices.append(dict(h.db.invoices[0], invoice_id=new_id('inv'), status='paid'))
    headers = h.headers('accountant', key='start-once')
    started = await h.client.post(h.path, json={}, headers=headers)
    assert started.status_code == 202, started.text
    batch = models.AnalysisBatch.model_validate(started.json())
    assert (batch.completed_count, batch.total_count) == (0, 1)
    assert batch.rows[0].status.value == 'investigating'
    assert len(h.db.jobs) == 1
    assert list(h.db.jobs.values())[0]['subject'] == {'invoice_id': h.db.invoices[0]['invoice_id']}
    replay = await h.client.post(h.path, json={}, headers=headers)
    assert replay.json() == started.json()
    assert len(h.db.jobs) == 1
    restored = await h.client.get(h.path, headers=h.headers('accountant'))
    assert restored.json()['batches'] == [started.json()]
    assert restored.json()['proposal'] is None
    job = list(h.db.jobs.values())[0]
    job.update(status='completed', bot_states=[dict(bot_id='tax', state='done', severity='green')])
    h.db.invoices[0].update(status='paid', severity='green', approval_method='mandate')
    restored = await h.client.get(h.path, headers=h.headers())
    row = restored.json()['batches'][0]['rows'][0]
    assert restored.json()['batches'][0]['completed_count'] == 1
    assert row['auto_paid_vnd'] == 26500000
    assert row['primary_action'] == 'Xem biên nhận'


@pytest.mark.anyio
async def test_start_requires_role_private_conversation_key_and_new_invoice_state(analysis):
    h = analysis
    for suffix in ('', '/events'):
        assert (await h.client.get(h.path+suffix, headers=h.headers('store_manager'))).status_code == 403
        assert (await h.client.get(h.path+suffix, headers=h.headers(tenant=new_id('ten')))).status_code == 404
        assert (await h.client.get(h.path+suffix, headers=h.headers(user=new_id('usr')))).status_code == 404
    assert (await h.client.post(h.path, json={}, headers=h.headers('store_manager'))).status_code == 403
    missing = h.headers(); missing.pop('Idempotency-Key')
    assert (await h.client.post(h.path, json={}, headers=missing)).status_code == 400
    for context in ({'bot_id': 'tax'}, {'invoice_id': new_id('inv')}, {'purchase_order_id': new_id('po')}):
        h.db.conversation['context'] = context
        assert (await h.client.post(h.path, json={}, headers=h.headers())).status_code == 409
    h.db.conversation['context'] = None
    h.db.conversation['status'] = 'archived'
    assert (await h.client.post(h.path, json={}, headers=h.headers())).status_code == 409
    h.db.conversation['status'] = 'open'
    h.db.messages = []
    assert (await h.client.post(h.path, json={}, headers=h.headers())).status_code == 409
    h.db.messages = [dict(role='user', text='Phân tích đi')]
    h.db.invoices[0]['status'] = 'investigating'
    assert (await h.client.post(h.path, json={}, headers=h.headers())).status_code == 409
    assert not h.db.jobs


@pytest.mark.anyio
async def test_results_use_current_code_state_owner_permissions_and_do_not_claim_scheduled_as_paid(analysis):
    h = analysis
    started = await h.client.post(h.path, json={}, headers=h.headers())
    assert started.status_code == 202
    job = next(iter(h.db.jobs.values()))
    job.update(status='completed')
    inv = h.db.invoices[0]
    inv.update(status='scheduled', severity='green', approval_method='mandate')
    row = (await h.client.get(h.path, headers=h.headers())).json()['batches'][0]['rows'][0]
    assert row['auto_paid_vnd'] is None
    assert 'chưa chi tiền' in row['reason']
    inv.update(status='pending_approval', severity='yellow', reason_codes=['PACK_SIZE_CHANGED'])
    row = (await h.client.get(h.path, headers=h.headers())).json()['batches'][0]['rows'][0]
    assert row['primary_action'] == 'Duyệt'
    assert 'quy cách' in row['reason']
    acc = (await h.client.get(h.path, headers=h.headers('accountant'))).json()['batches'][0]['rows'][0]
    assert acc['primary_action'] == 'Xem lý do'
    inv.update(status='blocked', severity='red', reason_codes=['HIDDEN_INSTRUCTION'])
    row = (await h.client.get(h.path, headers=h.headers())).json()['batches'][0]['rows'][0]
    assert row['primary_action'] == 'Xem lý do'
    assert 'HIDDEN_INSTRUCTION' not in row['reason']
    assert 'bằng chứng' in row['reason'] and 'từ chối' in row['reason']


@pytest.mark.anyio
async def test_twenty_rows_share_a_snapshot_stream_and_reconnect_restores_job_progress(analysis):
    h = analysis
    h.db.invoices = [dict(h.db.invoices[0], invoice_id=new_id('inv')) for _ in range(20)]
    response = await h.client.post(h.path, json={}, headers=h.headers())
    assert response.status_code == 202
    assert response.json()['total_count'] == 20
    stream = await h.client.get(h.path+'/events', headers=h.headers())
    assert stream.status_code == 200
    assert stream.text.count('event: analysis.snapshot') == 1
    job = next(iter(h.db.jobs.values()))
    job.update(status='running', bot_states=[dict(bot_id='tax', state='running', severity=None)])
    recovered = await h.client.get(h.path+'/events', headers={**h.headers(), 'Last-Event-ID': 'expired'})
    import json
    snapshot = json.loads(next(line[6:] for line in recovered.text.splitlines() if line.startswith('data: ')))
    assert len(snapshot['batches'][0]['rows']) == 20
    assert snapshot['batches'][0]['rows'][0]['bot_states'] == job['bot_states']


@pytest.mark.anyio
async def test_bulk_candidates_are_selected_by_server_mandate_rules_and_preview_will_recheck_gate(analysis):
    h = analysis
    started = await h.client.post(h.path, json={}, headers=h.headers())
    assert started.status_code == 202
    job = next(iter(h.db.jobs.values()))
    job.update(status='completed')
    inv = h.db.invoices[0]
    inv.update(status='pending_approval', severity='yellow', reason_codes=['PACK_SIZE_CHANGED'])
    h.db.mandates = [dict(tenant_id=h.db.tenant, version=1, mode='auto_pay', bulk_approvable=[])]
    result = (await h.client.get(h.path, headers=h.headers())).json()['batches'][0]
    assert result['bulk_candidate_invoice_ids'] == []
    h.db.mandates[0]['bulk_approvable'] = [dict(reason_codes=['PACK_SIZE_CHANGED'], max_amount_vnd=30000000)]
    result = (await h.client.get(h.path, headers=h.headers())).json()['batches'][0]
    assert result['bulk_candidate_invoice_ids'] == [inv['invoice_id']]
    inv['verification_required'] = True
    result = (await h.client.get(h.path, headers=h.headers())).json()['batches'][0]
    assert result['bulk_candidate_invoice_ids'] == []
