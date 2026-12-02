"""Read-only platform HTTP contract; Postgres behavior lives in DB-marked tests."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from test_console_api_http import _build_client, _FakeResult


def _login(client, sign, staff_id):
    response = client.post('/console/auth/session', json={'sso_token': sign(staff_id, [])})
    assert response.status_code == 200
    return {'Authorization': 'Bearer ' + response.json()['staff_jwt']}


def test_console_platform_tenants_auth_and_projection(monkeypatch):
    client, db, sign = _build_client()
    from test_console_api_http import _FakeConn
    original = _FakeConn.execute

    def execute(self, query, params=None):
        if 'control.console_tenants' in query:
            return _FakeResult([{'tenant_id': 'tenant-a', 'name': 'Chuỗi A', 'created_at': datetime(2026, 11, 26, tzinfo=timezone.utc), 'mandate_mode': 'ask_first'}])
        return original(self, query, params)

    monkeypatch.setattr(_FakeConn, 'execute', execute)
    assert client.get('/console/tenants').status_code == 401
    assert client.get('/console/tenants', headers=_login(client, sign, 'stf_cs')).status_code == 403
    for staff in ['stf_op', 'stf_lead']:
        response = client.get('/console/tenants', headers=_login(client, sign, staff))
        assert response.status_code == 200
        assert response.json() == {'items': [{'tenant_id': 'tenant-a', 'name': 'Chuỗi A', 'created_at': '2026-11-26T00:00:00Z', 'mandate_mode': 'ask_first'}], 'next_cursor': None}


def test_console_platform_stores_roles_empty_and_missing(monkeypatch):
    client, _, sign = _build_client()
    from test_console_api_http import _FakeConn
    original = _FakeConn.execute

    def execute(self, query, params=None):
        if 'control.console_stores' in query:
            if params[1] == 'missing':
                return _FakeResult([])
            if params[1] == 'empty':
                return _FakeResult([{'store_id': None, 'name': None, 'address': None}])
            return _FakeResult([{'store_id': 'store-a', 'name': 'Quán A', 'address': 'Hà Nội'}])
        return original(self, query, params)

    monkeypatch.setattr(_FakeConn, 'execute', execute)
    assert client.get('/console/tenants/tenant-a/stores').status_code == 401
    assert client.get('/console/tenants/tenant-a/stores', headers=_login(client, sign, 'stf_cs')).status_code == 403
    for staff in ['stf_op', 'stf_lead']:
        headers = _login(client, sign, staff)
        response = client.get('/console/tenants/tenant-a/stores', headers=headers)
        assert response.status_code == 200
        assert response.json() == [{'store_id': 'store-a', 'name': 'Quán A', 'address': 'Hà Nội'}]
        assert client.get('/console/tenants/empty/stores', headers=headers).json() == []
        assert client.get('/console/tenants/missing/stores', headers=headers).status_code == 404


@pytest.mark.parametrize('path,function,row', [
    ('/console/model-configs', 'FROM control.model_configs', {'purpose': 'bot', 'primary_model': 'model-primary', 'fallback_model': 'model-backup', 'max_tokens': 1000, 'timeout_s': 30}),
    ('/console/bots', 'console_bots', {'bot_id': 'tax', 'name': 'Thuế', 'enabled': True, 'archived': False, 'active_version': 1, 'tenant_bot_count': None}),
    ('/console/tools', 'console_tools', {'tool_id': 'invoices', 'description': 'Tra hóa đơn', 'input_schema': {}, 'output_schema': {}, 'default_provenance': 'trusted', 'scope': 'tenant', 'granted_tenant_count': 2}),
])
def test_console_platform_admin_catalog(monkeypatch, path, function, row):
    client, _, sign = _build_client()
    from test_console_api_http import _FakeConn
    original = _FakeConn.execute

    def execute(self, query, params=None):
        if function in query:
            return _FakeResult([row])
        return original(self, query, params)

    monkeypatch.setattr(_FakeConn, 'execute', execute)
    assert client.get(path).status_code == 401
    for staff in ['stf_cs', 'stf_lead']:
        assert client.get(path, headers=_login(client, sign, staff)).status_code == 403
    response = client.get(path, headers=_login(client, sign, 'stf_op'))
    assert response.status_code == 200
    assert response.json() == [row]


def test_console_platform_tool_grants_filters_and_pagination(monkeypatch):
    client, _, sign = _build_client()
    from test_console_api_http import _FakeConn
    original = _FakeConn.execute
    calls = []
    rows = [{'grant_id': key, 'tenant_id': 'tenant-a', 'tenant_name': 'Chuỗi A', 'tool_id': 'invoices', 'enabled': True, 'created_at': datetime(2026, 11, 26, tzinfo=timezone.utc)} for key in ['grant-b', 'grant-a']]

    def execute(self, query, params=None):
        if 'control.console_tool_grants' in query:
            calls.append(params)
            return _FakeResult(rows if params[3] is None else rows[1:])
        return original(self, query, params)

    monkeypatch.setattr(_FakeConn, 'execute', execute)
    path = '/console/tool-grants?tenant_id=tenant-a&tool_id=invoices&limit=1'
    assert client.get(path).status_code == 401
    for staff in ['stf_cs', 'stf_lead']:
        assert client.get(path, headers=_login(client, sign, staff)).status_code == 403
    headers = _login(client, sign, 'stf_op')
    response = client.get(path, headers=headers)
    assert response.status_code == 200
    assert response.json()['items'][0]['grant_id'] == 'grant-b'
    cursor = response.json()['next_cursor']
    assert cursor
    second = client.get(path + '&cursor=' + cursor, headers=headers).json()
    assert second['items'][0]['grant_id'] == 'grant-a'
    assert second['next_cursor'] is None
    assert calls[0][1:3] == ('tenant-a', 'invoices')
    assert calls[1][4] == 'grant-b'
    assert client.get('/console/tool-grants?cursor=bad', headers=headers).status_code == 400


def test_console_platform_metrics_real_counts_and_unknown_rates(monkeypatch):
    client, _, sign = _build_client()
    from test_console_api_http import _FakeConn
    original = _FakeConn.execute
    calls = []

    def execute(self, query, params=None):
        if 'control.console_bot_metrics' in query:
            calls.append(params)
            return _FakeResult([] if params[1] == 'missing' else [{'jobs': 2, 'green': 1, 'yellow': 2, 'red': 1}])
        return original(self, query, params)

    monkeypatch.setattr(_FakeConn, 'execute', execute)
    path = '/console/bots/tax/metrics?window_days=7'
    assert client.get(path).status_code == 401
    for staff in ['stf_cs', 'stf_lead']:
        assert client.get(path, headers=_login(client, sign, staff)).status_code == 403
    headers = _login(client, sign, 'stf_op')
    response = client.get(path, headers=headers)
    assert response.status_code == 200
    assert response.json() == {'window_days': 7, 'jobs': 2, 'findings_by_severity': {'green': 1, 'yellow': 2, 'red': 1}, 'timeout_rate': None, 'invalid_output_rate': None, 'false_alarm_rate': None}
    assert (calls[0][3] - calls[0][2]).days == 7
    assert client.get('/console/bots/missing/metrics', headers=headers).status_code == 404
    assert client.get('/console/bots/tax/metrics?window_days=0', headers=headers).status_code == 400


def test_console_platform_policies_all_roles_and_no_secret_fields(monkeypatch):
    client, db, sign = _build_client()
    from test_console_api_http import _FakeConn
    original = _FakeConn.execute
    limits = {'auto_pay_per_invoice_vnd': 30000000, 'auto_pay_per_day_vnd': 50000000, 'updated_at': '2026-11-26T00:00:00Z'}

    def execute(self, query, params=None):
        if "kind = 'platform_limits'" in query:
            return _FakeResult([{'value': {**limits, 'api_key': 'secret', 'LLM_API_KEY': 'secret'}}])
        return original(self, query, params)

    monkeypatch.setattr(_FakeConn, 'execute', execute)
    assert client.get('/console/policies').status_code == 401
    for roles in [['risk_analyst'], ['support_agent'], ['platform_admin'], ['risk_lead']]:
        db.state['staff_roles']['stf_cs'] = roles
        response = client.get('/console/policies', headers=_login(client, sign, 'stf_cs'))
        assert response.status_code == 200
        assert response.json() == {'platform_limits': limits, 'kill_switches': []}
        assert 'secret' not in response.text
        assert 'api_key' not in response.text.lower()
    monkeypatch.setattr(_FakeConn, 'execute', original)
    assert client.get('/console/policies', headers=_login(client, sign, 'stf_op')).status_code == 503


def test_console_metrics_setting_preserves_merchant_and_internal_health(monkeypatch):
    """Change guard: shared settings still construct the other two existing API callers."""
    from fastapi.testclient import TestClient
    from core.entrypoints.internal_api import create_internal_app
    from core.entrypoints.merchant_api import create_merchant_app
    from core.shared.config import CoreSettings

    monkeypatch.setenv('DATABASE_URL', 'postgresql://unused')
    monkeypatch.setenv('CONSOLE_METRICS_WINDOW_DAYS', '7')
    settings = CoreSettings.from_env()
    assert settings.console_metrics_window_days == 7
    _, db, _ = _build_client()
    for factory, path in [(create_merchant_app, '/m/healthz'), (create_internal_app, '/internal/healthz')]:
        response = TestClient(factory(settings, db=db)).get(path)
        assert response.status_code == 200
        assert response.json() == {'status': 'ok'}
