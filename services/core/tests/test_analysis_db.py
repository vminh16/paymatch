"""Real Postgres transactions/RLS for the explicit day-analysis command."""
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from core.entrypoints.merchant_api import create_merchant_app
from core.ingest.application.ingest_invoice import IngestCommand, ingest_invoice
from core.shared.config import CoreSettings
from core.shared.ids import new_id
from core.shared.jwt_tokens import StaticJwksVerifier
from conftest import TENANT_A, TENANT_B, OWNER_A, ACCOUNTANT_A, DEMO_DATA_DIR
from test_merchant_api import FakeIdentityProvider, StubGate, StubSim


@pytest.fixture
def analysis_db(seeded_db, merchant_db, fixed_clock):
    identity = FakeIdentityProvider()
    app = create_merchant_app(CoreSettings(), db=merchant_db, sim_world=StubSim(),
        gate_client=StubGate(db=seeded_db), clock=fixed_clock,
        jwks_verifier=StaticJwksVerifier(identity.jwks()))
    client = TestClient(app)
    headers = {}
    for role, user in [('owner', OWNER_A), ('accountant', ACCOUNTANT_A)]:
        session = client.post('/m/auth/session', json={'momo_token': identity.issue_momo_token(user, TENANT_A)})
        assert session.status_code == 200
        headers[role] = {'Authorization': 'Bearer '+session.json()['session_jwt'], 'Idempotency-Key': new_id('key')}
    with seeded_db.connect() as conn:
        conn.execute('UPDATE core.tenants SET auto_investigate=false WHERE tenant_id = ANY(%s)', ([TENANT_A, TENANT_B],))
        for tenant, file in [(TENANT_A, '1C26TTN_00001425.xml'), (TENANT_A, '1C26TBL_00000701.xml'), (TENANT_B, '1C26TTN_00001425.xml')]:
            result = ingest_invoice(conn, IngestCommand(tenant_id=tenant, raw_bytes=(DEMO_DATA_DIR/'inbox/attachments'/file).read_bytes(),
                filename=file, content_type='application/xml', source='email'), clock=fixed_clock)
            assert result.job_id is None
    def conversation(role):
        h = headers[role]
        created = client.post('/m/conversations', json={}, headers={**h, 'Idempotency-Key': new_id('key')})
        assert created.status_code == 201
        cid = created.json()['conversation_id']
        asked = client.post(f'/m/conversations/{cid}/messages', json={'text': 'Phân tích đi'}, headers={**h, 'Idempotency-Key': new_id('key')})
        assert asked.status_code == 202
        return f'/m/conversations/{cid}/analysis'
    return client, headers, conversation


@pytest.mark.db
def test_real_scope_idempotency_and_recovery(analysis_db):
    client, headers, conversation = analysis_db
    path = conversation('owner')
    before = client.get(path, headers=headers['owner']).json()
    assert before['proposal']['count'] == 2
    expected = set(before['proposal']['invoice_ids'])
    response = client.post(path, json={}, headers=headers['owner'])
    assert response.status_code == 202, response.text
    assert {r['invoice_id'] for r in response.json()['rows']} == expected
    assert client.post(path, json={}, headers=headers['owner']).json() == response.json()
    assert client.get(path, headers=headers['owner']).json()['batches'] == [response.json()]
    assert client.get(path, headers=headers['accountant']).status_code == 404
    for invoice in expected:
        jobs = client.get(f'/m/invoices/{invoice}/jobs', headers=headers['owner']).json()
        assert len(jobs) == 1
        assert jobs[0]['task_type'] == 'investigate_invoice'
        assert jobs[0]['subject'] == {'invoice_id': invoice}


@pytest.mark.db
def test_concurrent_owner_and_accountant_commands_cannot_queue_same_invoice_twice(analysis_db):
    client, headers, conversation = analysis_db
    paths = {role: conversation(role) for role in headers}
    def start(role):
        return client.post(paths[role], json={}, headers=headers[role])
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(start, headers))
    assert sorted(r.status_code for r in responses) == [202, 409]
    batch = next(r.json() for r in responses if r.status_code == 202)
    for row in batch['rows']:
        jobs = client.get(f"/m/invoices/{row['invoice_id']}/jobs", headers=headers['owner']).json()
        assert len(jobs) == 1
