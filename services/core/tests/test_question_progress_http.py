"""Question progress through HTTP; only the database boundary is replaced."""
import asyncio
from contextlib import nullcontext, suppress
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from paymatch_contracts.merchant import BotFinishedEventData

from core.entrypoints.internal_api import create_internal_app
from core.shared.config import CoreSettings
from core.shared.ids import new_id


class ProgressDatabase:
    def __init__(self):
        self.job = dict(job_id=new_id('job'), tenant_id=new_id('ten'), task_type='question',
                        bot_states=[], bots_called=[])
        self.events = []

    def connect(self, **kwargs):
        return nullcontext(self)

    def transaction(self):
        return nullcontext()

    def execute(self, sql, params=()):
        sql = ' '.join(sql.split())
        row = None
        if 'lookup_job_tenant' in sql:
            row = {'tenant_id': self.job['tenant_id']}
        elif sql.startswith('SELECT * FROM core.jobs'):
            row = self.job
        elif sql.startswith('INSERT INTO core.sse_events'):
            self.events.append((params[3], params[4].obj))
        elif sql.startswith('UPDATE core.jobs'):
            self.job.update(bot_states=params[0].obj, bots_called=params[1].obj)
        elif not sql.startswith('INSERT INTO core.outbox'):
            raise AssertionError(sql)
        return SimpleNamespace(fetchone=lambda: row)


@pytest.fixture
def anyio_backend():
    return 'asyncio'


@pytest.mark.anyio
@pytest.mark.parametrize('severity', [None, 'yellow'])
async def test_question_bot_finished_keeps_bot_id_without_requiring_severity(severity):
    db = ProgressDatabase()
    app = create_internal_app(CoreSettings(internal_agent_service_key='test-key'), db=db)
    async def tick():
        while True:
            await asyncio.sleep(0.01)
    ticker = asyncio.create_task(tick())
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
            event = dict(type='bot.finished', bot_id='tax', at=datetime.now(timezone.utc).isoformat())
            if severity:
                event['severity'] = severity
            response = await client.post(f"/internal/jobs/{db.job['job_id']}/progress",
                headers={'X-Service-Key': 'test-key'},
                json=dict(worker_id='worker', attempt=1, events=[event]))
            assert response.status_code == 204, response.text
            kind, payload = db.events[0]
            assert kind == 'bot.finished'
            assert payload['bot_id'] == 'tax'
            BotFinishedEventData.model_validate(payload)
            assert payload.get('severity') == severity
            assert ('severity' in payload) == (severity is not None)
            assert db.job['bot_states'] == [dict(bot_id='tax', state='done', severity=severity)]
    finally:
        ticker.cancel()
        with suppress(asyncio.CancelledError):
            await ticker
