from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from core.control.application.prompt_release import load_professional_prompt
from core.entrypoints.internal_api import create_internal_app
from core.shared.config import CoreSettings
from core.shared.ids import new_id
from core.shared.jwt_tokens import Ed25519KeyManager

from conftest import TENANT_A


@pytest.mark.db
def test_attempt_keeps_prompt_release_when_application_restarts(seeded_db, internal_db, monkeypatch) -> None:
    job_id = new_id("job")
    with seeded_db.connect() as conn:
        conn.execute(
            "INSERT INTO core.jobs (job_id, tenant_id, task_type, subject, status) VALUES (%s,%s,'question',%s,'queued')",
            (
                job_id, TENANT_A, Jsonb({
                    "conversation_id": new_id("cnv"), "message_id": new_id("cmg"),
                    "user": {"role": "owner", "store_ids": []}, "messages": [],
                }),
            ),
        )

    cfg = CoreSettings(internal_agent_service_key="prompt-test", professional_prompt_enabled=True)
    keys = Ed25519KeyManager()
    headers = {"X-Service-Key": "prompt-test"}
    body = {"worker_id": "prompt-worker", "attempt": 1}
    app = TestClient(create_internal_app(cfg, db=internal_db, capability_keys=keys))
    claim = app.post("/internal/jobs:claim", json={"worker_id": "prompt-worker", "task_types": ["question"]}, headers=headers)
    assert claim.status_code == 200 and claim.json()["job_id"] == job_id
    path = f"/internal/jobs/{job_id}/session"
    first = app.post(path, json=body, headers=headers)
    assert first.status_code == 200, first.text
    snapshot = first.json()
    assert snapshot["professional_prompt"]["revision"].startswith("sha256:")
    selected_model = snapshot["professional_prompt"]["selected_model_config"]
    assert selected_model["purpose"] == "bot"
    expected = next(bot for bot in snapshot["bots"] if bot["bot_id"] == "procurement")
    assert expected["prompt_skills"] and expected["role_md"]

    changed = deepcopy(load_professional_prompt(2))
    changed["bots"]["procurement"]["role_md"] = "Bản sửa sau khi mở phiên"
    with seeded_db.connect() as conn:
        conn.execute(
            "UPDATE control.model_configs SET primary_model = %s, version = version + 1 WHERE purpose = 'bot'",
            ("model-after-restart",),
        )
    monkeypatch.setattr("core.entrypoints.internal_api.load_professional_prompt", lambda _: changed)
    restarted = TestClient(create_internal_app(cfg, db=internal_db, capability_keys=keys))
    reopened = restarted.post(path, json=body, headers=headers)
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["professional_prompt"] == snapshot["professional_prompt"]
    configs = restarted.get("/internal/model-configs", headers=headers).json()
    assert next(row for row in configs if row["purpose"] == "bot")["primary_model"] == "model-after-restart"
    actual = next(bot for bot in reopened.json()["bots"] if bot["bot_id"] == "procurement")
    assert actual["role_md"] == expected["role_md"]
    assert actual["prompt_skills"] == expected["prompt_skills"]
