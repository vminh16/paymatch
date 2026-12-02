"""T17 integration: real seed, RLS, allowlisted responses and computed aggregates."""
from __future__ import annotations

from datetime import datetime, timedelta

import psycopg
import pytest
from psycopg.types.json import Jsonb

from test_console_api_db import _make_console_client, TENANT_A, TENANT_B, STAFF_OPERATOR, STAFF_CHECKER, VN_TZ

pytestmark = pytest.mark.db


def _assert_no_sensitive_fields(value, schema=False):
    if isinstance(value, dict):
        for key, child in value.items():
            assert not any(part in key.lower() for part in (['api_key', 'secret', 'password', 'raw_bytes'] if schema else ['api_key', 'secret', 'password', 'raw_bytes', 'invoice_id', 'wallet_id', 'tax_id', 'mailbox', 'manifest', 'reason', 'evidence']))
            _assert_no_sensitive_fields(child, schema or key in {'input_schema', 'output_schema'})
    elif isinstance(value, list):
        for child in value:
            _assert_no_sensitive_fields(child, schema)


def test_console_platform_seed_roles_pagination_and_allowlist(seeded_db, console_db):
    with seeded_db.connect() as conn:
        conn.execute("INSERT INTO control.staff_users (staff_id, name) VALUES ('t17-cs', 'Hỗ trợ'), ('t17-ra', 'Rủi ro')")
        conn.execute("INSERT INTO control.staff_roles (staff_id, role) VALUES ('t17-cs', 'support_agent'), ('t17-ra', 'risk_analyst')")
    client, sign_in = _make_console_client(console_db)
    admin = sign_in(STAFF_OPERATOR)
    lead = sign_in(STAFF_CHECKER)
    support = sign_in('t17-cs')
    analyst = sign_in('t17-ra')
    paths = [('/console/tenants', [admin, lead]), (f'/console/tenants/{TENANT_A}/stores', [admin, lead]), ('/console/tools', [admin]), ('/console/tool-grants', [admin]), ('/console/bots', [admin]), ('/console/bots/tax/metrics', [admin]), ('/console/model-configs', [admin]), ('/console/policies', [admin, lead, support, analyst])]
    for path, permitted in paths:
        assert client.get(path).status_code == 401
        for headers in permitted:
            response = client.get(path, headers=headers)
            assert response.status_code == 200, response.text
            _assert_no_sensitive_fields(response.json())
        for headers in [admin, lead, support, analyst]:
            if headers not in permitted:
                assert client.get(path, headers=headers).status_code == 403
    first = client.get('/console/tenants?limit=1', headers=admin).json()
    assert len(first['items']) == 1
    assert first['next_cursor']
    second = client.get('/console/tenants', params={'limit': 1, 'cursor': first['next_cursor']}, headers=admin).json()
    assert second['next_cursor'] is None
    assert {first['items'][0]['tenant_id'], second['items'][0]['tenant_id']} == {TENANT_A, TENANT_B}
    stores = client.get(f'/console/tenants/{TENANT_A}/stores', headers=lead).json()
    assert len(stores) == 16
    assert all(set(s) == {'store_id', 'name', 'address'} for s in stores)
    assert client.get('/console/tenants/missing/stores', headers=admin).status_code == 404
    grants = client.get('/console/tool-grants', params={'tenant_id': TENANT_A, 'tool_id': 'invoices'}, headers=admin).json()
    assert len(grants['items']) == 1
    assert grants['items'][0]['tenant_id'] == TENANT_A
    assert grants['items'][0]['tool_id'] == 'invoices'
    tools = client.get('/console/tools', headers=admin).json()
    assert next(t for t in tools if t['tool_id'] == 'invoices')['granted_tenant_count'] == 2
    policies = client.get('/console/policies', headers=support).json()
    assert policies['platform_limits']['auto_pay_per_invoice_vnd'] == 30000000
    assert policies['platform_limits']['auto_pay_per_day_vnd'] == 50000000
    assert client.get('/console/bots/missing/metrics', headers=admin).status_code == 404


def test_console_platform_functions_do_not_expand_direct_db_access(console_db, merchant_db):
    for db, role in [(console_db, 'staff'), (merchant_db, 'merchant')]:
        with db.connect(role=role, tenant_id=TENANT_A) as conn:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute('SELECT * FROM control.console_tenants(%s, NULL, NULL, 50)', (STAFF_OPERATOR,))
            conn.rollback()
    with console_db.connect(role='staff') as conn:
        for table in ['core.tenants', 'core.stores', 'core.jobs', 'core.findings', 'core.invoices', 'control.tool_grants', 'control.bot_definitions', 'control.bot_versions']:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(f'SELECT * FROM {table}')
            conn.rollback()
    with console_db.connect() as conn:
        assert conn.execute("SELECT * FROM control.console_tenants('missing-staff', NULL, NULL, 50)").fetchall() == []


def test_console_platform_metrics_ignore_old_attempts_superseded_and_outside_window(seeded_db, console_db):
    now = datetime(2026, 11, 26, 10, 0, tzinfo=VN_TZ)
    with seeded_db.connect() as conn:
        conn.execute("INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, received_at) VALUES ('t17-doc', %s, 'xml', 't17-sha', %s, %s)", (TENANT_A, b'<HDon/>', now))
        conn.execute("INSERT INTO core.invoices (invoice_id, tenant_id, document_id, invoice_type, source, status) VALUES ('t17-invoice', %s, 't17-doc', 'goods', 'email', 'new')", (TENANT_A,))
        conn.execute("INSERT INTO core.jobs (job_id, tenant_id, task_type, subject, invoice_id, status, attempt) VALUES ('t17-job', %s, 'investigate_invoice', '{}'::jsonb, 't17-invoice', 'completed', 2)", (TENANT_A,))
        for key, severity, attempt, superseded, at in [('green', 'green', 2, False, now), ('yellow', 'yellow', 2, False, now), ('old-attempt', 'red', 1, False, now), ('superseded', 'red', 2, True, now), ('outside', 'red', 2, False, now - timedelta(days=31))]:
            conn.execute("INSERT INTO core.findings (finding_id, tenant_id, job_id, invoice_id, attempt, bot_id, severity, severity_reported, reason_codes, reason, provenance, superseded, created_at) VALUES (%s, %s, 't17-job', 't17-invoice', %s, 'tax', %s, %s, ARRAY['OK'], %s, 'trusted', %s, %s)", ('t17-' + key, TENANT_A, attempt, severity, severity, Jsonb({'text': 'không được lộ'}), superseded, at))
    client, sign_in = _make_console_client(console_db)
    response = client.get('/console/bots/tax/metrics', headers=sign_in(STAFF_OPERATOR))
    assert response.status_code == 200, response.text
    assert response.json() == {'window_days': 30, 'jobs': 1, 'findings_by_severity': {'green': 1, 'yellow': 1, 'red': 0}, 'timeout_rate': None, 'invalid_output_rate': None, 'false_alarm_rate': None}
    _assert_no_sensitive_fields(response.json())


def test_console_platform_includes_builtin_chief_without_changing_specialist_catalog(seeded_db, console_db):
    client, sign_in = _make_console_client(console_db)
    headers = sign_in(STAFF_OPERATOR)
    response = client.get('/console/bots', headers=headers)
    assert response.status_code == 200, response.text
    bots = response.json()
    assert len(bots) == 7
    chief = next(b for b in bots if b['bot_id'] == 'chief-accountant')
    assert chief == {
        'bot_id': 'chief-accountant', 'name': 'Kế toán trưởng',
        'enabled': True, 'archived': False, 'active_version': None, 'tenant_bot_count': None,
    }
    with seeded_db.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM control.bot_definitions WHERE scope='system'").fetchone()['n'] == 6
        assert conn.execute("SELECT * FROM control.console_bots('missing-staff')").fetchall() == []
    metrics = client.get('/console/bots/chief-accountant/metrics', headers=headers)
    assert metrics.status_code == 200, metrics.text
    assert metrics.json() == {
        'window_days': 30, 'jobs': 0,
        'findings_by_severity': {'green': 0, 'yellow': 0, 'red': 0},
        'timeout_rate': None, 'invalid_output_rate': None, 'false_alarm_rate': None,
    }
    assert client.get('/console/bots', headers=sign_in(STAFF_CHECKER)).status_code == 403
