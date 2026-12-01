"""Postgres coverage: real SQL, roles/RLS, transactions, outbox and worker paths.

Run by the reviewer with Docker: pytest -q services/core/tests/test_bulk_approval_db.py
"""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from core.entrypoints.merchant_api import create_merchant_app
from core.entrypoints.worker import process_core_outbox_once
from core.shared.clock import FixedClock
from core.shared.config import CoreSettings
from core.shared.hashing import intent_hash_invoice
from core.shared.ids import new_id
from core.shared.jwt_tokens import Ed25519KeyManager, StaticJwksVerifier
from test_merchant_api import FakeIdentityProvider, StubGate, OWNER_A, TENANT_A
from test_worker_and_flows import _escrow_world

pytestmark = pytest.mark.db


@pytest.fixture
def batch_pg(seeded_db, merchant_db, worker_db, fixed_clock):
    ids = _escrow_world(seeded_db, fixed_clock, link_status="refunded")
    with seeded_db.connect() as conn:
        for invoice in (ids['source'], ids['delivery']):
            conn.execute("UPDATE core.invoices SET status = 'pending_approval', severity = 'green' WHERE invoice_id = %s", (invoice,))
            conn.execute("INSERT INTO core.jobs (job_id, tenant_id, invoice_id, task_type, subject, status, completed_at) "
                         "VALUES (%s, %s, %s, 'investigate_invoice', '{}', 'completed', %s)",
                         (new_id('job'), TENANT_A, invoice, fixed_clock.now()))

    class BatchGate(StubGate):
        channel = 'bank_transfer'
        released = None

        def evaluate_invoice(self, *, invoice_id, tenant_id):
            ev = super().evaluate_invoice(invoice_id=invoice_id, tenant_id=tenant_id)
            with seeded_db.connect() as conn:
                document = conn.execute('SELECT d.sha256 FROM core.invoices i JOIN core.invoice_documents d '
                                        'ON d.document_id = i.document_id WHERE i.invoice_id = %s', (invoice_id,)).fetchone()
            return replace(ev, allowed_methods=['single', 'bulk'], channel=self.channel, intent_hash=intent_hash_invoice(
                invoice_id=invoice_id, document_sha256=document['sha256'], payee_account_id=ev.payee_account_id,
                amount_vnd=ev.amount_vnd, channel=self.channel))

        def release_escrow(self, *, escrow_id, approval_id, goods_receipt_id):
            self.released = (escrow_id, approval_id, goods_receipt_id)
            return {'escrow_id': escrow_id, 'status': 'released'}

    gate, identity, keys = BatchGate(db=seeded_db), FakeIdentityProvider(), Ed25519KeyManager()
    security_clock = FixedClock(datetime.now(timezone.utc))
    app = create_merchant_app(CoreSettings(), db=merchant_db, gate_client=gate, clock=fixed_clock,
                              security_clock=security_clock, session_keys=keys,
                              jwks_verifier=StaticJwksVerifier(identity.jwks()))

    def headers(role='owner', tenant=TENANT_A):
        return {'Authorization': 'Bearer ' + keys.sign({'iss': 'core', 'aud': 'merchant-api', 'sub': OWNER_A,
                'tenant_id': tenant, 'role': role, 'exp': int(datetime.now(timezone.utc).timestamp()) + 3600}),
                'Idempotency-Key': new_id('key')}

    with TestClient(app) as client:
        yield SimpleNamespace(client=client, ids=ids, gate=gate, headers=headers, db=seeded_db, merchant=merchant_db,
                              worker=worker_db, clock=fixed_clock, security_clock=security_clock,
                              proof=lambda ah: identity.issue_auth_proof(OWNER_A, ah))


def preview(h, invoices=None):
    response = h.client.post('/m/approval-batches:preview', headers=h.headers(),
                             json={'invoice_ids': invoices or [h.ids['source'], h.ids['delivery']]})
    assert response.status_code == 201, response.text
    return response.json()


def approve(h, p, *, headers=None, proof=None):
    return h.client.post('/m/approval-batches', headers=headers or h.headers(),
                         json={'preview_id': p['preview_id'], 'auth_proof': proof or h.proof(p['action_hash'])})


def test_bulk_sql_approvals_events_rls_idempotency_and_worker_schedule(batch_pg):
    h = batch_pg
    p, headers = preview(h), h.headers()
    proof = h.proof(p['action_hash'])
    response = approve(h, p, headers=headers, proof=proof)
    assert response.status_code == 201, response.text
    assert approve(h, p, headers=headers, proof=proof).json() == response.json()
    batch = response.json()
    assert all(i['result'] == 'approved' for i in batch['items'])
    with h.db.connect() as conn:
        approvals = conn.execute('SELECT * FROM core.approvals WHERE bulk_batch_id = %s', (batch['batch_id'],)).fetchall()
        assert len(approvals) == 2
        assert {a['method'] for a in approvals} == {'bulk'}
        assert {a['mandate_version'] for a in approvals} == {p['mandate_version']}
    foreign = new_id('ten')
    with h.merchant.connect(role='merchant', tenant_id=foreign) as conn:
        assert conn.execute('SELECT * FROM core.approval_batches').fetchall() == []
        assert conn.execute('SELECT * FROM core.approval_batch_previews').fetchall() == []
    assert h.client.get('/m/approval-batches/' + batch['batch_id'], headers=h.headers(tenant=foreign)).status_code == 404
    with h.worker.connect() as conn:
        process_core_outbox_once(conn, h.gate, clock=h.clock)
    with h.db.connect() as conn:
        assert conn.execute('SELECT status FROM core.invoices WHERE invoice_id = %s', (h.ids['delivery'],)).fetchone()['status'] == 'scheduled'


@pytest.mark.parametrize(('change', 'expected'), [
    ('amount', 'INTENT_HASH_MISMATCH'), ('status', 'INVALID_STATE'), ('deny', 'GATE_DENIED'),
    ('unavailable', 'UPSTREAM_UNAVAILABLE'), ('mandate', 'MANDATE_CHANGED'), ('expired', 'INVALID_STATE'),
])
def test_bulk_sql_rechecks_and_rolls_back(batch_pg, change, expected):
    h = batch_pg
    p = preview(h)
    with h.db.connect() as conn:
        if change == 'amount':
            conn.execute('UPDATE core.invoices SET total_vnd = total_vnd + 1 WHERE invoice_id = %s', (h.ids['source'],))
        elif change == 'status':
            conn.execute("UPDATE core.invoices SET status = 'paid' WHERE invoice_id = %s", (h.ids['source'],))
        elif change == 'mandate':
            conn.execute('UPDATE core.mandates SET version = version + 1 WHERE tenant_id = %s', (TENANT_A,))
        elif change == 'expired':
            conn.execute('UPDATE core.approval_batch_previews SET expires_at = %s', (datetime.now(timezone.utc) - timedelta(seconds=1),))
    if change == 'deny':
        h.gate.decision = 'DENY'
    elif change == 'unavailable':
        h.gate.unavailable = True
    response = approve(h, p)
    if change in {'amount', 'status', 'deny'}:
        assert response.status_code == 201, response.text
        assert response.json()['items'][0]['excluded_reason'] == expected
        assert response.json()['items'][1]['result'] == ('excluded' if change == 'deny' else 'approved')
    else:
        assert response.status_code == (503 if change == 'unavailable' else 409), response.text
        if change == 'mandate':
            assert response.json()['errors'][0]['code'] == expected
        else:
            assert response.json()['code'] == expected
        with h.db.connect() as conn:
            assert conn.execute("SELECT count(*) AS n FROM core.approvals WHERE method = 'bulk'").fetchone()['n'] == 0


def test_bulk_sql_escrow_is_excluded_from_preview_and_queue(batch_pg):
    h = batch_pg
    with h.db.connect() as conn:
        conn.execute("UPDATE core.escrow_links SET status = 'held' WHERE escrow_id = %s", (h.ids['esc'],))
    p = preview(h)
    assert all(i['excluded_reason'] == 'NOT_BULK_APPROVABLE' for i in p['items'])
    response = h.client.get('/m/approval-queue', headers=h.headers())
    group = next(g for g in response.json()['groups'] if g['key'] == h.ids['vendor_id'])
    assert group['bulk_approvable_count'] == 0
    response = approve(h, p)
    assert response.status_code == 201, response.text
    assert all(i['result'] == 'excluded' for i in response.json()['items'])
    assert h.gate.released is None


def test_bulk_sql_proof_replay_and_consumed_preview(batch_pg):
    h = batch_pg
    first = preview(h, [h.ids['delivery']])
    second = preview(h, [h.ids['source']])
    wrong = approve(h, second, proof=h.proof(first['action_hash']))
    assert (wrong.status_code, wrong.json()['code']) == (403, 'STEP_UP_INVALID')
    assert approve(h, first).status_code == 201
    assert approve(h, first).status_code == 409
    assert approve(h, second, headers=h.headers('accountant')).status_code == 403


def test_queue_counts_and_preview_share_eligibility(batch_pg):
    h = batch_pg
    with h.db.connect() as conn:
        conn.execute("UPDATE core.invoices SET status = 'blocked', severity = 'red', reason_codes = ARRAY['HIDDEN_INSTRUCTION'], "
                     "untrusted = '{\"vendor_name\": \"Untrusted label\"}' WHERE invoice_id = %s", (h.ids['source'],))
        name = conn.execute('SELECT name FROM core.vendors WHERE vendor_id = %s', (h.ids['vendor_id'],)).fetchone()['name']
    p = preview(h)
    response = h.client.get('/m/approval-queue?group_by=vendor', headers=h.headers('accountant'))
    assert response.status_code == 200, response.text
    group = next(g for g in response.json()['groups'] if g['key'] == h.ids['vendor_id'])
    assert group['label'] == name
    assert group['count'] == 2 and group['total_vnd'] == 20000
    assert group['bulk_approvable_count'] == sum(i['eligible'] for i in p['items']) == 1
    response = h.client.get('/m/approval-queue?group_by=reason_code', headers=h.headers())
    assert response.status_code == 200
    assert any(g['key'] == 'HIDDEN_INSTRUCTION' and g['label'] != 'Untrusted label' for g in response.json()['groups'])


@pytest.mark.db
@pytest.mark.parametrize('status, linked', [('pending', True), ('held', True), ('released', True),
                                            ('refunded', False), ('failed', False)])
def test_escrow_guard_blocks_only_while_the_escrow_can_still_pay(batch_pg, status, linked):
    from core.risk.application.escrow_guard import invoice_escrow_linked
    h = batch_pg
    with h.db.connect() as conn:
        conn.execute('UPDATE core.escrow_links SET status = %s WHERE escrow_id = %s', (status, h.ids['esc']))
        tenant = conn.execute('SELECT tenant_id FROM core.escrow_links WHERE escrow_id = %s', (h.ids['esc'],)).fetchone()['tenant_id']
        assert invoice_escrow_linked(conn, tenant, h.ids['po']) is linked
