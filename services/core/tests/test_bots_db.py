"""Postgres/RLS proof for the merchant bot read route (reviewer runs with Docker)."""
import pytest
from psycopg.types.json import Jsonb
from paymatch_contracts import merchant as models
from test_conversations_http import chat  # noqa: F401
from conftest import TENANT_A, TENANT_B

pytestmark = pytest.mark.db


def test_bot_list_with_postgres_isolates_tenants_and_returns_versions(chat):
    h = chat
    manifest = dict(id='tenant-helper', name='Trợ lý', description='Hỏi đáp', skills=['helper@1'],
                    tools=[], triggers={'invoice_types': []}, task_types=['question'])
    with h['db'].connect() as conn:
        for tenant, bot_id in [(TENANT_A, 'own-helper'), (TENANT_B, 'other-helper')]:
            conn.execute("INSERT INTO control.bot_definitions (bot_id, tenant_id, scope) VALUES (%s, %s, 'tenant')",
                         (bot_id, tenant))
            for version in (1, 2):
                conn.execute("""INSERT INTO control.bot_versions (bot_id, tenant_id, version, status, manifest)
                                VALUES (%s, %s, %s, 'draft', %s)""", (bot_id, tenant, version, Jsonb(manifest)))
    for role in ('owner', 'accountant', 'store_manager'):
        response = h['m'].get('/m/bots', headers=h['h'][role])
        assert response.status_code == 200, response.text
        bots = [models.Bot.model_validate(bot) for bot in response.json()]
        assert 'other-helper' not in {bot.bot_id for bot in bots}
        assert any(bot.scope.value == 'system' for bot in bots)
        own = next(bot for bot in bots if bot.bot_id == 'own-helper')
        assert [v.version for v in own.versions] == [2, 1]
        assert own.active_version is None
