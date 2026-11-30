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


@pytest.mark.db
def test_invoice_list_source_ref_finds_the_invoice_from_one_sim_message_or_bill(seeded_db, merchant_db, fixed_clock):
    xml = (DEMO_DATA_DIR / 'inbox/attachments/1C26TNX_00000744.xml').read_bytes()
    with seeded_db.connect() as conn:
        by_mail = ingest_invoice(conn, IngestCommand(
            tenant_id=TENANT_A, raw_bytes=xml, filename='hoa-don.xml', content_type='application/xml',
            source='email', external_message_id='msg_01M88SRCREF00000000000001', message_text='Gửi hóa đơn tháng 11.',
        ), clock=fixed_clock)
    keys = Ed25519KeyManager()
    app = create_merchant_app(CoreSettings(), db=merchant_db, session_keys=keys, clock=fixed_clock, gate_client=SimpleNamespace())
    hdr = {'Authorization': 'Bearer ' + keys.sign(dict(iss='core', aud='merchant-api', sub=OWNER_A, tenant_id=TENANT_A,
        role='owner', store_ids=[], exp=int(time.time()) + 3600))}
    with TestClient(app) as client:
        found = client.get('/m/invoices', params={'source_ref': 'msg_01M88SRCREF00000000000001'}, headers=hdr).json()['items']
        other = client.get('/m/invoices', params={'source_ref': 'msg_01M88SRCREF00000000000002'}, headers=hdr).json()['items']
        everything = client.get('/m/invoices', headers=hdr).json()['items']
    assert [i['invoice_id'] for i in found] == [by_mail.invoice_id]
    assert other == [] and len(everything) >= 1


@pytest.mark.db
def test_invoice_list_source_ref_matches_bills_only_from_bill_pay_and_only_in_the_tenant(seeded_db, merchant_db, fixed_clock):
    docs = sorted((DEMO_DATA_DIR / 'bills/documents').glob('*.xml'))
    with seeded_db.connect() as conn:
        bill = ingest_invoice(conn, IngestCommand(tenant_id=TENANT_A, raw_bytes=docs[0].read_bytes(),
            filename='bill_01M88SRCBILL0000000000001.xml', content_type='application/xml', source='bill_pay'), clock=fixed_clock)
        # An upload named like a bill must not be taken for that bill.
        ingest_invoice(conn, IngestCommand(tenant_id=TENANT_A, raw_bytes=docs[1].read_bytes(),
            filename='bill_01M88SRCBILL0000000000002.xml', content_type='application/xml', source='upload'), clock=fixed_clock)
        ingest_invoice(conn, IngestCommand(tenant_id=TENANT_B, raw_bytes=docs[2].read_bytes(),
            filename='bill_01M88SRCBILL0000000000003.xml', content_type='application/xml', source='bill_pay'), clock=fixed_clock)
    keys = Ed25519KeyManager()
    app = create_merchant_app(CoreSettings(), db=merchant_db, session_keys=keys, clock=fixed_clock, gate_client=SimpleNamespace())
    hdr = {'Authorization': 'Bearer ' + keys.sign(dict(iss='core', aud='merchant-api', sub=OWNER_A, tenant_id=TENANT_A,
        role='owner', store_ids=[], exp=int(time.time()) + 3600))}
    with TestClient(app) as client:
        get = lambda ref: [i['invoice_id'] for i in client.get('/m/invoices', params={'source_ref': ref}, headers=hdr).json()['items']]
        assert get('bill_01M88SRCBILL0000000000001') == [bill.invoice_id]
        assert get('bill_01M88SRCBILL0000000000002') == []
        assert get('bill_01M88SRCBILL0000000000003') == []
