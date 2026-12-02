from concurrent.futures import ThreadPoolExecutor
from threading import Event

import psycopg
import pytest
from paymatch_contracts.console import ConsoleToolGrant, ConsoleToolGrantPage, ConsoleToolAuditPage
from psycopg.types.json import Jsonb

from core.shared.ids import new_id
from core.tools.application import executor

from test_console_trace_db import AGENT_KEY, STAFF_CHECKER, STAFF_OPERATOR, TENANT_A, _make_apps


def _new_question(db, client):
    job_id = new_id("job")
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO core.jobs (job_id, tenant_id, task_type, subject, status) VALUES (%s,%s,'question',%s,'queued')",
            (job_id, TENANT_A, Jsonb({
                "conversation_id": new_id("cnv"), "message_id": new_id("cmg"),
                "user": {"role": "owner", "store_ids": []}, "messages": [],
            })),
        )
    headers = {"X-Service-Key": AGENT_KEY}
    claim = client.post("/internal/jobs:claim", json={"worker_id": "grant-worker", "task_types": ["question"]}, headers=headers)
    assert claim.status_code == 200 and claim.json()["job_id"] == job_id, claim.text
    session = client.post(f"/internal/jobs/{job_id}/session", json={"worker_id": "grant-worker", "attempt": 1}, headers=headers)
    assert session.status_code == 200, session.text
    return job_id, session.json()


def _call_search(internal, auth):
    return internal.post("/internal/tools/invoice_search:invoke", headers=auth, json={"input": {}})


def _idempotent(auth):
    return {**auth, "Idempotency-Key": new_id("req")}


@pytest.mark.db
def test_revocation_serializes_with_tool_commit_and_fences_old_attempt(
    seeded_db, console_db, internal_db, monkeypatch,
):
    console, internal, login = _make_apps(console_db, internal_db)
    admin, lead = login(STAFF_OPERATOR), login(STAFF_CHECKER)
    assert console.get("/console/tenants", headers=lead).status_code == 200
    assert console.get("/console/tools", headers=lead).status_code == 403
    assert console.get("/console/tool-grants", headers=lead).status_code == 403
    assert console.get("/console/tools", headers=admin).status_code == 200
    params = {"tenant_id": TENANT_A, "tool_id": "invoice_search"}
    path = "/console/tool-grants"
    response = console.get(path, params=params, headers=admin)
    assert response.status_code == 200, response.text
    grant = ConsoleToolGrantPage.model_validate(response.json()).items[0]
    job_id, session = _new_question(seeded_db, internal)
    auth = {"Authorization": f"Bearer {session['supervisor']['capability_token']}"}

    started, finished = Event(), Event()
    original = executor.search_invoices

    def delay(*args, **kwargs):
        result = original(*args, **kwargs)
        started.set()
        assert finished.wait(8)
        return result

    monkeypatch.setattr(executor, "search_invoices", delay)
    revoke_path = f"{path}/{grant.grant_id}:revoke"
    reason = {"reason": "Kiểm tra phiên cũ"}
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(_call_search, internal, auth)
        try:
            assert started.wait(8)
            response = console.post(revoke_path, json=reason, headers=_idempotent(lead))
            assert response.status_code == 403
            request_headers = _idempotent(admin)
            revoked = console.post(revoke_path, json=reason, headers=request_headers)
            assert revoked.status_code == 200, revoked.text
            assert ConsoleToolGrant.model_validate(revoked.json()).status == "revoked"
            assert console.post(revoke_path, json=reason, headers=request_headers).json() == revoked.json()
        finally:
            finished.set()
        rejected = pending.result(timeout=8)
    assert rejected.status_code == 403 and rejected.json()["code"] == "TOOL_NOT_GRANTED"
    still_denied = _call_search(internal, auth)
    assert still_denied.status_code == 403 and still_denied.json()["code"] == "TOOL_NOT_GRANTED"
    renewed = console.post(path, json=params, headers=_idempotent(admin))
    assert renewed.status_code == 201, renewed.text
    assert renewed.json()["version"] == grant.version + 2 and renewed.json()["grant_id"] == grant.grant_id
    assert _call_search(internal, auth).status_code == 403

    heartbeat = internal.post(
        f"/internal/jobs/{job_id}/heartbeat", json={"worker_id": "grant-worker", "attempt": 1},
        headers={"X-Service-Key": AGENT_KEY},
    )
    assert heartbeat.status_code == 200, heartbeat.text
    renewed_token = next(item["capability_token"] for item in heartbeat.json()["tokens"] if item["holder"] == "supervisor")
    assert _call_search(internal, {"Authorization": f"Bearer {renewed_token}"}).status_code == 403
    _, next_session = _new_question(seeded_db, internal)
    assert _call_search(internal, {"Authorization": f"Bearer {next_session['supervisor']['capability_token']}"}).status_code == 200

    response = console.get("/console/audit-log", params=params, headers=lead)
    assert response.status_code == 200, response.text
    log = [entry for entry in ConsoleToolAuditPage.model_validate(response.json()).items if entry.grant_id == grant.grant_id]
    assert [entry.action for entry in log] == ["tool_grant.created", "tool_grant.revoked"]
    with seeded_db.connect() as conn:
        assert not conn.execute("SELECT 1 FROM core.tool_calls WHERE job_id = %s", (job_id,)).fetchone()
        events = conn.execute("SELECT error_code FROM core.job_tool_events WHERE job_id = %s", (job_id,)).fetchall()
        assert any(row["error_code"] == "TOOL_NOT_GRANTED" for row in events)
    with console_db.connect(role="staff") as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT * FROM control.tool_grant_audit")


@pytest.mark.db
def test_prefetch_revoke_requires_confirmation_and_disables_tenant_bot(seeded_db, console_db, internal_db):
    console, _, login = _make_apps(console_db, internal_db)
    admin = login(STAFF_OPERATOR)
    with seeded_db.connect() as conn:
        conn.execute(
            "INSERT INTO control.bot_definitions (bot_id, tenant_id, scope, active_version) VALUES (%s,%s,'tenant',1)",
            ("local-procurement", TENANT_A),
        )
        conn.execute(
            "INSERT INTO control.bot_versions (bot_id, tenant_id, version, status, manifest) VALUES (%s,%s,1,'active',%s)",
            ("local-procurement", TENANT_A, Jsonb({"tools": ["invoices"]})),
        )
    params = {"tenant_id": TENANT_A, "tool_id": "invoices"}
    grant = console.get("/console/tool-grants", params=params, headers=admin).json()["items"][0]
    assert grant["required_bot_ids"]
    path = f"/console/tool-grants/{grant['grant_id']}:revoke"
    response = console.post(path, json={"reason": "Tạm ngưng"}, headers=_idempotent(admin))
    assert response.status_code == 409, response.text
    response = console.post(
        path, json={"reason": "Tạm ngưng", "confirm_required_prefetch": True}, headers=_idempotent(admin),
    )
    assert response.status_code == 200, response.text
    with seeded_db.connect() as conn:
        assert not conn.execute("SELECT enabled FROM control.bot_definitions WHERE bot_id = 'local-procurement'").fetchone()["enabled"]
        assert conn.execute("SELECT status FROM control.bot_versions WHERE bot_id = 'local-procurement'").fetchone()["status"] == "disabled"
        assert conn.execute("SELECT data FROM core.outbox WHERE type = 'bot.status_changed'").fetchone()["data"]["to"] == "disabled"
    assert console.post("/console/tool-grants", json=params, headers=_idempotent(admin)).status_code == 201
    with seeded_db.connect() as conn:
        assert not conn.execute("SELECT enabled FROM control.bot_definitions WHERE bot_id = 'local-procurement'").fetchone()["enabled"]
