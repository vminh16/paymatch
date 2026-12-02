"""Batch routes exercise HTTP, auth, contracts and transactions with a database fake."""
import asyncio
from contextlib import contextmanager, suppress
from copy import deepcopy
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from paymatch_contracts import merchant as models

from core.entrypoints.merchant_api import create_merchant_app
from core.shared.clock import FixedClock
from core.shared.config import CoreSettings
from core.shared.hashing import action_hash, payload_hash_batch
from core.shared.ids import new_id
from core.shared.jwt_tokens import Ed25519KeyManager, StaticJwksVerifier
from core.tools.ports import GateEvaluation, UpstreamToolError
from test_mandate_http import MemoryDatabase
from test_merchant_api import FakeIdentityProvider


class BatchDatabase(MemoryDatabase):
    def __init__(self):
        super().__init__()
        self.mandates = [{'tenant_id': self.tenant, 'version': 1, 'mode': 'ask_first', 'bulk_approvable': []}]
        self.invoices = {}
        self.previews = {}
        self.batches = {}
        self.approvals = {}
        self.events = []
        self.sse = []

    @contextmanager
    def connect(self, *, role, tenant_id):
        snapshot = deepcopy(self.__dict__)
        self.scope = tenant_id
        try:
            yield self
        except Exception:
            self.__dict__.update(snapshot)
            raise

    def execute(self, sql, params=()):
        sql = ' '.join(sql.split())
        rows = []
        values = tuple(getattr(p, 'obj', p) for p in params)
        if sql.startswith('SELECT') and 'FROM core.invoices' in sql:
            assert params[0] == self.scope
            if 'vendor_name_reg' in sql:
                rows = [deepcopy(row) for row in self.invoices.values()
                        if row['tenant_id'] == self.scope and row['status'] in ('pending_approval', 'blocked')]
            else:
                row = self.invoices.get(params[1])
                rows = [deepcopy(row)] if row and row['tenant_id'] == self.scope else []
        elif sql.startswith('SELECT') and 'FROM core.jobs' in sql:
            row = self.invoices[params[1]]
            rows = [{'job_id': row['job_id']}] if row.get('job_id') else []
        elif sql.startswith('INSERT INTO core.approval_batch_previews'):
            keys = ('preview_id', 'tenant_id', 'user_id', 'mandate_version', 'items', 'snapshots', 'action_hash', 'created_at', 'expires_at')
            self.previews[params[0]] = dict(zip(keys, values))
        elif sql.startswith('SELECT') and 'FROM core.approval_batch_previews' in sql:
            row = self.previews.get(params[1])
            rows = [deepcopy(row)] if row and row['tenant_id'] == self.scope and row['user_id'] == params[2] else []
        elif sql.startswith('DELETE FROM core.approval_batch_previews'):
            self.previews.pop(params[1])
        elif sql.startswith('INSERT INTO core.approval_batches'):
            self.batches[params[0]] = {'tenant_id': params[1], 'result': values[2]}
        elif sql.startswith('SELECT') and 'FROM core.approval_batches' in sql:
            row = self.batches.get(params[1])
            rows = [deepcopy(row)] if row and row['tenant_id'] == self.scope else []
        elif sql.startswith('UPDATE core.approvals'):
            for row in self.approvals.values():
                if row['tenant_id'] == params[2] and row['invoice_id'] == params[3]:
                    row['status'] = 'superseded'
        elif sql.startswith('INSERT INTO core.approvals'):
            keys = ('approval_id', 'tenant_id', 'invoice_id', 'job_id', 'amount_vnd', 'payee_account_id', 'channel',
                    'intent_hash', 'approver_user_id', 'mandate_version', 'bulk_batch_id', 'auth_proof_jti', 'created_at')
            row = dict(zip(keys, values), status='active', method='bulk')
            self.approvals[params[0]] = row
        elif sql.startswith('UPDATE core.invoices'):
            row = self.invoices[params[2]]
            row.update(status='approved', version=row['version'] + 1)
            rows = [deepcopy(row)]
        elif sql.startswith('INSERT INTO core.outbox'):
            self.events.append({'event_id': params[0], 'tenant_id': params[2], 'data': values[4],
                                'type': 'approval.created' if "'approval.created'" in sql else 'invoice.status_changed'})
        elif sql.startswith('INSERT INTO core.sse_events'):
            self.sse.append(values)
        else:
            return super().execute(sql, params)
        return SimpleNamespace(fetchone=lambda: rows[0] if rows else None, fetchall=lambda: rows)


@pytest.fixture
def anyio_backend():
    return 'asyncio'


@pytest.fixture
async def batch_http():
    db = BatchDatabase()
    identity, keys, user = FakeIdentityProvider(), Ed25519KeyManager(), new_id('usr')
    clock = FixedClock(db.now)

    class Gate:
        decision = 'REQUIRE_APPROVAL'
        unavailable = False
        verification = False
        channel = 'bank_transfer'

        def evaluate_invoice(self, *, invoice_id, tenant_id):
            if self.unavailable:
                raise UpstreamToolError('gate', 'offline')
            inv = db.invoices[invoice_id]
            return GateEvaluation(decision=self.decision, intent_hash=inv.get('hash', 'a' * 64),
                                  amount_vnd=inv['total_vnd'], payee_account_id=new_id('vac'), channel=self.channel,
                                  allowed_methods=['single', 'bulk'], verification_required=self.verification, reasons=[], evaluated_at=db.now.isoformat())

    gate = Gate()
    app = create_merchant_app(CoreSettings(), db=db, gate_client=gate, clock=clock, security_clock=clock,
                              session_keys=keys, jwks_verifier=StaticJwksVerifier(identity.jwks()))

    def headers(role='owner', tenant=None):
        return {'Authorization': 'Bearer ' + keys.sign({'iss': 'core', 'aud': 'merchant-api', 'sub': user,
                'tenant_id': tenant or db.tenant, 'role': role, 'exp': int(db.now.timestamp()) + 3600}),
                'Idempotency-Key': new_id('key')}

    def invoice(**changes):
        row = {'invoice_id': new_id('inv'), 'tenant_id': db.tenant, 'status': 'pending_approval', 'severity': 'green',
               'verification_required': False, 'reason_codes': [], 'total_vnd': 100, 'version': 1,
               'job_id': new_id('job'), 'store_id': None, 'invoice_type': 'goods', 'updated_at': db.now, **changes}
        db.invoices[row['invoice_id']] = row
        return row['invoice_id']

    async def tick():
        while True:
            await asyncio.sleep(.01)

    ticker = asyncio.create_task(tick())
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
            yield SimpleNamespace(db=db, client=client, gate=gate, clock=clock, headers=headers, invoice=invoice,
                                  proof=lambda ah: identity.issue_auth_proof(user, ah), user=user)
    finally:
        ticker.cancel()
        with suppress(asyncio.CancelledError):
            await ticker


async def preview(h, ids):
    result = await h.client.post('/m/approval-batches:preview', headers=h.headers(), json={'invoice_ids': ids})
    assert result.status_code == 201, result.text
    models.ApprovalBatchPreview.model_validate(result.json())
    return result.json()


@pytest.mark.anyio
async def test_preview_stored_eligible_excluded_and_hash(batch_http):
    h = batch_http
    green = h.invoice()
    red = h.invoice(severity='red')
    verify = h.invoice(verification_required=True)
    paid = h.invoice(status='paid')
    result = await preview(h, [green, red, verify, paid, green])
    assert result['eligible_total_vnd'] == 100
    assert [i['excluded_reason'] for i in result['items']] == [None, 'NOT_BULK_APPROVABLE', 'VERIFICATION_REQUIRED', 'INVALID_STATE']
    assert result['action_hash'] == action_hash('approve_batch', result['preview_id'],
                                              payload_hash_batch(result['preview_id'], [(green, 'a' * 64)]))
    assert result['expires_at'].endswith('Z')


async def approve(h, result, *, headers=None, proof=None):
    return await h.client.post('/m/approval-batches', headers=headers or h.headers(), json={
        'preview_id': result['preview_id'], 'auth_proof': proof or h.proof(result['action_hash']),
    })


@pytest.mark.anyio
async def test_approve_eligible_only_get_and_events(batch_http):
    h = batch_http
    first, second = h.invoice(), h.invoice()
    excluded = h.invoice(severity='yellow', reason_codes=['NON_XML_SOURCE'])
    result = await preview(h, [first, excluded, second])
    response = await approve(h, result)
    assert response.status_code == 201, response.text
    batch = response.json()
    assert [i['result'] for i in batch['items']] == ['approved', 'excluded', 'approved']
    fetched = await h.client.get('/m/approval-batches/' + batch['batch_id'], headers=h.headers('accountant'))
    assert fetched.json() == batch
    assert len(h.db.approvals) == 2
    assert {a['bulk_batch_id'] for a in h.db.approvals.values()} == {batch['batch_id']}
    assert {a['mandate_version'] for a in h.db.approvals.values()} == {1}
    assert [e['type'] for e in h.db.events].count('approval.created') == 2
    assert [e['type'] for e in h.db.events].count('invoice.status_changed') == 2
    assert len(h.db.sse) == 2


@pytest.mark.anyio
@pytest.mark.parametrize(('change', 'reason'), [
    ({'hash': 'b' * 64}, 'INTENT_HASH_MISMATCH'),
    ({'version': 2}, 'INTENT_HASH_MISMATCH'),
    ({'job_id': 'another-job'}, 'INTENT_HASH_MISMATCH'),
    ({'status': 'paid'}, 'INVALID_STATE'),
    ({'verification_required': True}, 'VERIFICATION_REQUIRED'),
    ({'severity': 'red'}, 'NOT_BULK_APPROVABLE'),
    ({'reason_codes': ['NON_XML_SOURCE']}, 'NOT_BULK_APPROVABLE'),
    ({'has_held_escrow': True}, 'NOT_BULK_APPROVABLE'),
])
async def test_changed_invoice_excluded_others_approved(batch_http, change, reason):
    h = batch_http
    changed, stable = h.invoice(), h.invoice()
    result = await preview(h, [changed, stable])
    h.db.invoices[changed].update(change)
    response = await approve(h, result)
    assert response.status_code == 201, response.text
    assert [i['excluded_reason'] for i in response.json()['items']] == [reason, None]
    assert [i['result'] for i in response.json()['items']] == ['excluded', 'approved']
    assert len(h.db.approvals) == 1


@pytest.mark.anyio
async def test_expired_preview(batch_http):
    h = batch_http
    result = await preview(h, [h.invoice()])
    h.db.previews[result['preview_id']]['expires_at'] = h.db.now - timedelta(seconds=1)
    response = await approve(h, result)
    assert (response.status_code, response.json()['code']) == (409, 'INVALID_STATE')
    assert not h.db.approvals


@pytest.mark.anyio
async def test_mandate_changed(batch_http):
    h = batch_http
    result = await preview(h, [h.invoice()])
    h.db.mandates.append({**h.db.mandates[0], 'version': 2, 'mode': 'review_only'})
    response = await approve(h, result)
    assert (response.status_code, response.json()['code']) == (409, 'INVALID_STATE')
    assert response.json()['errors'] == [{'field': 'mandate', 'code': 'MANDATE_CHANGED'}]
    assert not h.db.approvals


@pytest.mark.anyio
async def test_same_preview_twice_and_replayed_other_payload_proof(batch_http):
    h = batch_http
    first = await preview(h, [h.invoice()])
    second = await preview(h, [h.invoice()])
    proof = h.proof(first['action_hash'])
    wrong = await approve(h, second, proof=proof)
    assert (wrong.status_code, wrong.json()['code']) == (403, 'STEP_UP_INVALID')
    assert (await approve(h, first, proof=proof)).status_code == 201
    twice = await approve(h, first)
    assert (twice.status_code, twice.json()['code']) == (409, 'INVALID_STATE')
    # A consumed jti cannot be reused even with a correctly signed different action hash.
    import jwt
    jti = jwt.decode(proof, options={'verify_signature': False})['jti']
    new_proof = h.proof(second['action_hash'])
    h.db.proofs.add(jwt.decode(new_proof, options={'verify_signature': False})['jti'])
    replay = await approve(h, second, proof=new_proof)
    assert (replay.status_code, replay.json()['code']) == (403, 'STEP_UP_INVALID')
    assert len(h.db.approvals) == 1
    assert jti in h.db.proofs


@pytest.mark.anyio
async def test_accountant_forbidden_and_tenant_isolation(batch_http):
    h = batch_http
    invoice = h.invoice()
    denied = await h.client.post('/m/approval-batches:preview', headers=h.headers('accountant'), json={'invoice_ids': [invoice]})
    assert denied.status_code == 403
    result = await preview(h, [invoice])
    assert (await approve(h, result, headers=h.headers('accountant'))).status_code == 403
    foreign_tenant = new_id('ten')
    h.db.mandates.append({**h.db.mandates[0], 'tenant_id': foreign_tenant})
    foreign = h.headers(tenant=foreign_tenant)
    hidden = await h.client.post('/m/approval-batches:preview', headers=foreign, json={'invoice_ids': [invoice]})
    assert hidden.status_code == 404
    assert (await approve(h, result, headers=foreign)).status_code == 409
    batch = (await approve(h, result)).json()
    assert (await h.client.get('/m/approval-batches/' + batch['batch_id'], headers=foreign)).status_code == 404


@pytest.mark.anyio
async def test_more_than_200_ids_is_400(batch_http):
    h = batch_http
    response = await h.client.post('/m/approval-batches:preview', headers=h.headers(), json={'invoice_ids': [h.invoice()] * 201})
    assert (response.status_code, response.json()['code']) == (400, 'VALIDATION_FAILED')


@pytest.mark.anyio
@pytest.mark.parametrize('failure', ['deny', 'unavailable', 'verification'])
async def test_gate_fail_closed_at_write(batch_http, failure):
    h = batch_http
    result = await preview(h, [h.invoice()])
    if failure == 'deny':
        h.gate.decision = 'DENY'
    elif failure == 'unavailable':
        h.gate.unavailable = True
    else:
        h.gate.verification = True
    response = await approve(h, result)
    assert response.status_code == (503 if failure == 'unavailable' else 201), response.text
    if failure != 'unavailable':
        assert response.json()['items'][0]['excluded_reason'] == ('GATE_DENIED' if failure == 'deny' else 'VERIFICATION_REQUIRED')
    assert not h.db.approvals
    assert not h.db.events


@pytest.mark.anyio
async def test_batch_idempotency_and_preview_idempotency(batch_http):
    h = batch_http
    ids, headers = [h.invoice()], h.headers()
    first = await h.client.post('/m/approval-batches:preview', headers=headers, json={'invoice_ids': ids})
    again = await h.client.post('/m/approval-batches:preview', headers=headers, json={'invoice_ids': ids})
    assert first.status_code == 201 and first.json() == again.json()
    result, headers = first.json(), h.headers()
    proof = h.proof(result['action_hash'])
    first = await approve(h, result, headers=headers, proof=proof)
    again = await approve(h, result, headers=headers, proof=proof)
    assert first.status_code == 201 and first.json() == again.json()
    assert len(h.db.approvals) == 1
    conflict = await approve(h, result, headers=headers)
    assert (conflict.status_code, conflict.json()['code']) == (409, 'IDEMPOTENCY_KEY_REUSED')


@pytest.mark.anyio
@pytest.mark.parametrize('mode', ['review_only', None])
async def test_preview_requires_payment_mandate(batch_http, mode):
    h = batch_http
    h.db.mandates = [] if mode is None else [{**h.db.mandates[0], 'mode': mode}]
    response = await h.client.post('/m/approval-batches:preview', headers=h.headers(), json={'invoice_ids': [h.invoice()]})
    assert (response.status_code, response.json()['code']) == (409, 'INVALID_STATE')


@pytest.mark.anyio
@pytest.mark.parametrize('channel', ['bank_transfer'])
@pytest.mark.parametrize(
    ('proposed', 'due_on', 'scheduled_for', 'expected'),
    [
        (None, date(2026, 11, 26), None, date(2026, 11, 26)),
        (date(2026, 11, 28), date(2026, 11, 30), None, date(2026, 11, 27)),
        (None, date(2026, 11, 29), None, date(2026, 11, 27)),
        (None, None, None, date(2026, 11, 26)),
        (date(2026, 11, 22), None, None, date(2026, 11, 26)),
        (date(2026, 11, 28), None, date(2026, 11, 29), date(2026, 11, 29)),
    ],
    ids=['weekday', 'treasury-weekend', 'due-weekend', 'today-fallback', 'past-friday', 'existing-schedule-unchanged'],
)
async def test_bulk_events_enter_existing_worker_path(batch_http, fixed_clock, channel, proposed, due_on, scheduled_for, expected):
    from contextlib import nullcontext
    from core.entrypoints.worker import process_core_outbox_once
    h = batch_http
    h.gate.channel = channel
    h.clock = fixed_clock
    invoice = h.invoice(purchase_order_id=new_id('po'), due_on=due_on, scheduled_for=scheduled_for)
    result = await preview(h, [invoice])
    response = await approve(h, result)
    assert response.status_code == 201
    approval_id = response.json()['items'][0]['approval_id']
    releases = []
    h.gate.release_escrow = lambda **kwargs: releases.append(kwargs) or {'escrow_id': 'held-escrow'}

    class WorkerDatabase:
        receipts = set()

        def transaction(self):
            return nullcontext()

        def execute(self, sql, params=()):
            sql = ' '.join(sql.split())
            rows = []
            if 'FROM core.outbox o' in sql:
                rows = [deepcopy(e) for e in h.db.events if e['event_id'] not in self.receipts]
            elif sql.startswith('INSERT INTO core.outbox_receipts'):
                if params[1] not in self.receipts:
                    self.receipts.add(params[1])
                    rows = [{'event_id': params[1]}]
            elif 'SELECT i.purchase_order_id FROM core.approvals' in sql:
                if channel == 'escrow':
                    rows = [{'purchase_order_id': h.db.invoices[invoice]['purchase_order_id']}]
            elif sql.startswith('SELECT 1 FROM core.escrow_links'):
                pass  # D-ESCROW-AUTO lookup: this purchase order has no escrow
            elif 'SELECT l.escrow_id, a.approval_id' in sql:
                rows = [{'escrow_id': 'held-escrow', 'approval_id': approval_id, 'goods_receipt_id': 'receipt'}]
            elif 'FROM core.findings' in sql:
                if proposed:
                    rows = [{'proposed_pay_on': proposed}]
            elif sql.startswith('UPDATE core.invoices') and "status = 'scheduled'" in sql:
                h.db.invoices[invoice].update(status='scheduled', scheduled_for=params[0])
                rows = [{'status': 'scheduled'}]
            elif 'FROM core.jobs' in sql:
                rows = [{'job_id': h.db.invoices[invoice]['job_id'], 'attempt': 1}]
            else:
                return h.db.execute(sql, params)
            return SimpleNamespace(fetchone=lambda: rows[0] if rows else None, fetchall=lambda: rows)

    worker = WorkerDatabase()
    assert process_core_outbox_once(worker, h.gate, clock=h.clock) == 2
    process_core_outbox_once(worker, h.gate, clock=h.clock)
    assert h.db.invoices[invoice]['status'] == 'scheduled'
    assert h.db.invoices[invoice]['scheduled_for'] == expected
    assert releases == ([{'escrow_id': 'held-escrow', 'approval_id': approval_id, 'goods_receipt_id': 'receipt'}]
                        if channel == 'escrow' else [])


@pytest.mark.anyio
async def test_gate_unavailable_after_first_write_rolls_back_entire_batch(batch_http):
    h = batch_http
    first, second = h.invoice(), h.invoice()
    result = await preview(h, [first, second])
    evaluate = h.gate.evaluate_invoice

    def fail_second(*, invoice_id, tenant_id):
        if invoice_id == second:
            raise UpstreamToolError('UPSTREAM_UNAVAILABLE', 'offline')
        return evaluate(invoice_id=invoice_id, tenant_id=tenant_id)

    h.gate.evaluate_invoice = fail_second
    response = await approve(h, result)
    assert (response.status_code, response.json()['code']) == (503, 'UPSTREAM_UNAVAILABLE')
    assert not h.db.approvals and not h.db.events and not h.db.sse and not h.db.proofs
    assert h.db.invoices[first]['status'] == 'pending_approval'
    assert result['preview_id'] in h.db.previews


@pytest.mark.anyio
async def test_proof_and_preview_expiry_rechecked_after_gate(batch_http):
    h = batch_http
    result = await preview(h, [h.invoice()])
    evaluate = h.gate.evaluate_invoice

    def slow_gate(**kwargs):
        ev = evaluate(**kwargs)
        h.clock.advance(timedelta(seconds=301))
        return ev

    h.gate.evaluate_invoice = slow_gate
    response = await approve(h, result)
    assert (response.status_code, response.json()['code']) == (403, 'STEP_UP_INVALID')
    assert not h.db.approvals and not h.db.proofs


@pytest.mark.anyio
@pytest.mark.parametrize('failure', ['deny', 'verification', 'unavailable', 'missing_job'])
async def test_preview_gate_exclusions_and_unavailability(batch_http, failure):
    h = batch_http
    invoice = h.invoice(job_id=None) if failure == 'missing_job' else h.invoice()
    if failure == 'deny':
        h.gate.decision = 'DENY'
    elif failure == 'verification':
        h.gate.verification = True
    elif failure == 'unavailable':
        h.gate.unavailable = True
    response = await h.client.post('/m/approval-batches:preview', headers=h.headers(), json={'invoice_ids': [invoice]})
    assert response.status_code == (503 if failure == 'unavailable' else 201), response.text
    if failure != 'unavailable':
        expected = {'deny': 'GATE_DENIED', 'verification': 'VERIFICATION_REQUIRED', 'missing_job': 'INVALID_STATE'}
        assert response.json()['items'][0]['excluded_reason'] == expected[failure]
        assert response.json()['eligible_total_vnd'] == 0


@pytest.mark.anyio
@pytest.mark.parametrize('amount', [None, -100])
async def test_preview_preserves_amount_of_excluded_nonpayable_invoice(batch_http, amount):
    h = batch_http
    result = await preview(h, [h.invoice(status='no_payment_due', total_vnd=amount)])
    assert result['items'][0]['amount_vnd'] == amount
    assert result['items'][0]['excluded_reason'] == 'INVALID_STATE'
    assert result['eligible_total_vnd'] == 0


@pytest.mark.anyio
@pytest.mark.parametrize('change', [{'reason_codes': ['NON_XML_SOURCE']}, {'has_held_escrow': True}])
async def test_preview_and_queue_exclude_unsafe_bulk_invoices(batch_http, change):
    h = batch_http
    excluded, eligible = h.invoice(**change), h.invoice()
    result = await preview(h, [excluded, eligible])
    assert [i['excluded_reason'] for i in result['items']] == ['NOT_BULK_APPROVABLE', None]
    response = await h.client.get('/m/approval-queue', headers=h.headers())
    assert response.status_code == 200, response.text
    assert sum(g['bulk_approvable_count'] for g in response.json()['groups']) == 1


@pytest.mark.anyio
@pytest.mark.parametrize('stage', ['preview', 'approval'])
async def test_escrow_channel_excluded_even_if_gate_advertises_bulk(batch_http, stage):
    h = batch_http
    invoice = h.invoice()
    if stage == 'preview':
        h.gate.channel = 'escrow'
    result = await preview(h, [invoice])
    if stage == 'approval':
        h.gate.channel = 'escrow'
        result = (await approve(h, result)).json()
    assert result['items'][0]['excluded_reason'] == 'NOT_BULK_APPROVABLE'
    assert not h.db.approvals
