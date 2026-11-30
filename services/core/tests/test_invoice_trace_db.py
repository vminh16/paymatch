"""Exercise trace reads with actual migrations, merchant RLS, and ingested data."""
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from paymatch_contracts.merchant import InvoiceTrace
from psycopg.types.json import Jsonb

from conftest import DEMO_DATA_DIR, TENANT_A, TENANT_B, OWNER_A
from core.entrypoints.merchant_api import create_merchant_app
from core.ingest.application.ingest_invoice import IngestCommand, ingest_invoice
from core.shared.config import CoreSettings
from core.shared.ids import new_id
from core.shared.jwt_tokens import Ed25519KeyManager
from test_merchant_api import _complete_cups_job


@pytest.mark.db
def test_trace_real_migrations_ingest_findings_manual_and_store_scope(seeded_db, merchant_db, fixed_clock):
    with seeded_db.connect() as conn:
        store = conn.execute('SELECT store_id FROM core.stores WHERE tenant_id=%s ORDER BY store_id LIMIT 1', (TENANT_A,)).fetchone()['store_id']
        result = ingest_invoice(conn, IngestCommand(
            tenant_id=TENANT_A, raw_bytes=(DEMO_DATA_DIR / 'inbox/attachments/1C26TNX_00000744.xml').read_bytes(),
            filename='Chứng từ nhập hàng.xml', content_type='application/xml', source='upload', store_id_hint=store,
        ), clock=fixed_clock)
    _complete_cups_job(seeded_db, result.job_id, fixed_clock)
    with seeded_db.connect() as conn:
        conn.execute(
            "INSERT INTO core.audit_events (audit_id, tenant_id, actor_type, actor_id, action, resource_type, resource_id, data, created_at) "
            "VALUES (%s,%s,'user',%s,'invoice.manual_fields_updated','invoice',%s,%s,%s)",
            (new_id('aud'), TENANT_A, OWNER_A, result.invoice_id, Jsonb({'entered': {'total_vnd': 120000}}), fixed_clock.now()),
        )
    keys = Ed25519KeyManager()
    app = create_merchant_app(CoreSettings(), db=merchant_db, session_keys=keys, clock=fixed_clock, gate_client=SimpleNamespace())
    def headers(role='owner', tenant=TENANT_A, stores=()):
        return {'Authorization': 'Bearer ' + keys.sign(dict(iss='core', aud='merchant-api', sub=OWNER_A,
            tenant_id=tenant, role=role, store_ids=list(stores), exp=int(time.time())+3600))}  # token expiry is checked against real time, not the fixed business clock
    path = f'/m/invoices/{result.invoice_id}/trace'
    with TestClient(app) as client:
        for role in ('owner', 'accountant', 'store_manager'):
            response = client.get(path, headers=headers(role, stores=[store]))
            assert response.status_code == 200, response.text
            trace = InvoiceTrace.model_validate(response.json())
            assert any(row.description == 'Tiếp nhận hóa đơn' for row in trace.items)
            assert any(row.description == 'Ghi nhận kết luận' for row in trace.items)
            started = next(row for row in trace.items if row.description == 'Bắt đầu điều tra')
            assert started.at == fixed_clock.now()
            descriptions = [row.description for row in trace.items]
            assert descriptions.index('Xếp hàng điều tra') < descriptions.index('Bắt đầu điều tra') < descriptions.index('Ghi nhận kết luận') < descriptions.index('Kết thúc điều tra')
            manual = next(row for row in trace.items if row.description == 'Nhập số liệu từ chứng từ')
            assert manual.evidence.amount_vnd == 120000
            assert manual.actor != 'PayMatch'
        assert client.get(path, headers=headers('store_manager')).status_code == 404
        assert client.get(path, headers=headers(tenant=TENANT_B)).status_code == 404
        assert client.get(path).status_code == 401


@pytest.mark.db
def test_question_claim_preserves_payload_and_real_time_lease(seeded_db, fixed_clock):
    from datetime import datetime, timezone
    from test_internal_api import _make_client, AGENT_KEY

    job_id = new_id('job')
    subject = {'conversation_id': new_id('cnv'), 'message_id': new_id('msg'), 'private_history': 'not public'}
    with seeded_db.connect() as conn:
        conn.execute(
            "INSERT INTO core.jobs (job_id, tenant_id, task_type, subject, status, created_at, updated_at) "
            "VALUES (%s,%s,'question',%s,'queued',%s,%s)",
            (job_id, TENANT_A, Jsonb(subject), fixed_clock.now(), fixed_clock.now()),
        )
    client, _ = _make_client(seeded_db, fixed_clock)
    before_claim = datetime.now(timezone.utc)
    response = client.post('/internal/jobs:claim', json={'worker_id':'question-worker','task_types':['question']},
                           headers={'X-Service-Key':AGENT_KEY})
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {'job_id','task_type','tenant_id','attempt','lease_expires_at','subject'}
    assert payload['job_id'] == job_id
    assert payload['task_type'] == 'question'
    assert payload['tenant_id'] == TENANT_A
    assert payload['attempt'] == 1
    assert payload['subject'] == {k: subject[k] for k in ('conversation_id','message_id')}
    assert datetime.fromisoformat(payload['lease_expires_at']) > before_claim
    with seeded_db.connect() as conn:
        job = conn.execute('SELECT started_at FROM core.jobs WHERE job_id=%s', (job_id,)).fetchone()
    assert job['started_at'] == fixed_clock.now()
