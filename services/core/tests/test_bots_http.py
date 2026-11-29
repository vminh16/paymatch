"""Bot list through HTTP/auth, with only the database boundary faked."""
from copy import deepcopy
from types import SimpleNamespace

import pytest
from paymatch_contracts import merchant as models
from test_mandate_http import mandate_http, anyio_backend  # noqa: F401


@pytest.mark.anyio
@pytest.mark.parametrize('role', ['owner', 'accountant', 'store_manager'])
async def test_bot_list_roles_isolation_and_shape(mandate_http, role):
    h = mandate_http
    manifest = dict(id='helper', name='Trợ lý', description='Hỏi đáp', skills=['helper@1'],
                    tools=[], triggers={'invoice_types': []}, task_types=['question'], required_for=[])
    version = dict(version=1, status='active', manifest=manifest, created_by='system',
                   created_at=h.db.now, reviewed_by=None)
    definitions = [dict(bot_id=bot, tenant_id=tenant, scope=scope, enabled=True, archived=False,
                        active_version=1, updated_at=h.db.now)
                   for bot, tenant, scope in [('system-bot', '', 'system'), ('own-bot', h.db.tenant, 'tenant'),
                                               ('other-bot', 'other', 'tenant')]]
    original = h.db.execute

    def execute(sql, params=()):
        if 'control.bot_definitions' in sql:
            assert params == (h.db.scope,)
            assert "d.tenant_id = '' OR d.tenant_id = %s" in sql
            rows = [dict(row, versions=[deepcopy(version)]) for row in definitions
                    if row['tenant_id'] in ('', params[0])]
            return SimpleNamespace(fetchall=lambda: rows)
        return original(sql, params)

    h.db.execute = execute
    response = await h.client.get('/m/bots', headers=h.headers(role))
    assert response.status_code == 200, response.text
    assert {b['bot_id'] for b in response.json()} == {'system-bot', 'own-bot'}
    for bot in response.json():
        models.Bot.model_validate(bot)
        assert 'tenant_id' not in bot
        assert bot['versions'][0]['manifest']['task_types'] == ['question']
        assert bot['versions'][0]['created_at'].endswith('Z')
    other = await h.client.get('/m/bots', headers=h.headers(role, tenant='other'))
    assert {b['bot_id'] for b in other.json()} == {'system-bot', 'other-bot'}
    assert (await h.client.get('/m/bots')).status_code == 401
    assert (await h.client.get('/m/bots', headers=h.headers('staff'))).status_code == 403
