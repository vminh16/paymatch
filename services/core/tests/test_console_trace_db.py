"""Postgres 16 DB integration tests for Phase 2 A2 Console read-only trace (roles, multi-attempt, LEASE_LOST, pruning)."""

from __future__ import annotations

import base64
import json
import time
from datetime import datetime, timedelta, timezone

import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from paymatch_contracts.console import ConsoleJobPage, ConsoleJobTrace
from psycopg.types.json import Jsonb

from core.control.application.trace import prune_expired_trace_metadata
from core.control.domain.trace import UNKNOWN_TOOL_ID
from core.entrypoints.console_api import create_console_app
from core.entrypoints.internal_api import create_internal_app
from core.persistence.db import Database
from core.shared.clock import FixedClock
from core.shared.config import CoreSettings
from core.shared.hashing import anonymize_tenant_ref
from core.shared.ids import new_id
from core.shared.jwt_tokens import Ed25519KeyManager, StaticJwksVerifier

VN_TZ = timezone(timedelta(hours=7))
NOW = datetime(2026, 11, 26, 10, 0, tzinfo=VN_TZ)
TENANT_A = "ten_01M88D3C06B97Y4G0S9W8BVKNG"
STAFF_OPERATOR = "stf_01M88AJW8RJ1TCEHH0JBCXPD34"  # RA + CS + PA
STAFF_CHECKER = "stf_01M88EBE6FT3ENPT0SZY0RRS6H"  # RL
TENANT_SECRET = "dev-tenant-ref-hmac-secret"
AGENT_KEY = "test-agent-service-key"


def _make_apps(console_db: Database, internal_db: Database):
    priv = Ed25519PrivateKey.generate()
    raw_pub = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    x_b64 = base64.urlsafe_b64encode(raw_pub).rstrip(b"=").decode("ascii")
    verifier = StaticJwksVerifier({"keys": [{"kty": "OKP", "crv": "Ed25519", "kid": "k1", "x": x_b64}]})

    c_app = create_console_app(
        CoreSettings(database_url=console_db.dsn, tenant_ref_hmac_secret=TENANT_SECRET),
        db=console_db,
        jwks_verifier=verifier,
        session_keys=Ed25519KeyManager(),
        clock=FixedClock(NOW),
    )
    i_app = create_internal_app(
        CoreSettings(database_url=internal_db.dsn, internal_agent_service_key=AGENT_KEY, sim_core_service_key="sim-key"),
        db=internal_db,
        capability_keys=Ed25519KeyManager(),
        clock=FixedClock(NOW),
        security_clock=FixedClock(NOW),
    )
    c_client = TestClient(c_app)
    i_client = TestClient(i_app)

    def sign_in(staff_id: str) -> dict[str, str]:
        now_s = int(time.time())
        sso = jwt.encode(
            {
                "iss": "sim-world",
                "aud": "paymatch-console",
                "sub": staff_id,
                "token_use": "sso_token",
                "iat": now_s,
                "exp": now_s + 3600,
            },
            priv,
            algorithm="EdDSA",
            headers={"kid": "k1"},
        )
        r = c_client.post("/console/auth/session", json={"sso_token": sso})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['staff_jwt']}"}

    return c_client, i_client, sign_in


def _seed_invoice_and_job(seeded_db: Database, *, status: str = "queued", attempt: int = 0) -> tuple[str, str]:
    doc_id = new_id("doc")
    inv_id = new_id("inv")
    job_id = new_id("job")
    with seeded_db.connect() as conn:
        with conn.transaction():
            vendor = conn.execute(
                "SELECT vendor_id, tax_id FROM core.vendors WHERE tenant_id = %s LIMIT 1",
                (TENANT_A,),
            ).fetchone()
            store = conn.execute(
                "SELECT store_id FROM core.stores WHERE tenant_id = %s LIMIT 1",
                (TENANT_A,),
            ).fetchone()
            assert vendor and store
            conn.execute(
                """
                INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, received_at)
                VALUES (%s, %s, 'xml', %s, %s, %s)
                """,
                (doc_id, TENANT_A, f"sha_{inv_id}", b"<HDon/>", NOW),
            )
            conn.execute(
                """
                INSERT INTO core.invoices (
                    invoice_id, tenant_id, document_id, store_id, vendor_id,
                    seller_tax_id, symbol, number, number_norm, invoice_type,
                    source, status, total_vnd, created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, '1C26TAA', '0000123', '123', 'goods', 'upload', 'investigating', 1500000, %s, %s)
                """,
                (inv_id, TENANT_A, doc_id, store["store_id"], vendor["vendor_id"], vendor["tax_id"], NOW, NOW),
            )
            conn.execute(
                """
                INSERT INTO core.jobs (
                    job_id, tenant_id, task_type, invoice_id, subject, status, attempt, created_at, updated_at
                )
                VALUES (%s, %s, 'investigate_invoice', %s, %s, %s, %s, %s, %s)
                """,
                (job_id, TENANT_A, inv_id, Jsonb({"invoice_id": inv_id}), status, attempt, NOW, NOW),
            )
    return inv_id, job_id


@pytest.mark.db
def test_db_role_boundaries_hmac_parity_and_staff_role_check(
    seeded_db: Database,
    console_db: Database,
    merchant_db: Database,
) -> None:
    # Add an RA-only staff user to verify DB rejects non-PA/RL roles
    ra_only = "stf_01M88TESTRAONLY00000000000"
    with seeded_db.connect() as conn:
        with conn.transaction():
            conn.execute(
                "INSERT INTO control.staff_users (staff_id, name) VALUES (%s, 'RA Only')",
                (ra_only,),
            )
            conn.execute(
                "INSERT INTO control.staff_roles (staff_id, role) VALUES (%s, 'risk_analyst')",
                (ra_only,),
            )
            # HMAC parity between SQL risk._hmac_tenant_ref and Python anonymize_tenant_ref
            sql_ref = conn.execute(
                "SELECT risk._hmac_tenant_ref(%s, %s) AS tref",
                (TENANT_A, TENANT_SECRET),
            ).fetchone()["tref"]
            assert sql_ref == anonymize_tenant_ref(TENANT_A, TENANT_SECRET)

    # staff group role MUST NOT directly read operational trace tables or execute narrow console functions
    with console_db.connect(role="staff") as conn:
        for tbl in (
            "core.job_attempts",
            "core.job_trace_spans",
            "core.job_trace_event_receipts",
            "core.job_tool_events",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(f"SELECT * FROM {tbl}").fetchall()
            conn.rollback()
            conn.execute("SET LOCAL ROLE staff")

        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "SELECT risk.list_console_jobs(%s, %s, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 10)",
                (STAFF_OPERATOR, TENANT_SECRET),
            )
        conn.rollback()

    # console_api login role CAN execute risk.list_console_jobs, and DB enforces PA/RL staff role
    with console_db.connect() as conn:
        ok = conn.execute(
            "SELECT risk.list_console_jobs(%s, %s, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 10) AS res",
            (STAFF_CHECKER, TENANT_SECRET),
        ).fetchone()
        assert isinstance(ok["res"]["items"], list)

        with pytest.raises(psycopg.errors.RaiseException, match="STAFF_FORBIDDEN"):
            conn.execute(
                "SELECT risk.list_console_jobs(%s, %s, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 10)",
                (ra_only, TENANT_SECRET),
            )
        conn.rollback()

    # merchant role MUST NOT read risk.trace_access_log or call gateway-only writer
    with merchant_db.connect(role="merchant", tenant_id=TENANT_A) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT * FROM risk.trace_access_log").fetchall()
        conn.rollback()
        conn.execute("SET LOCAL ROLE merchant")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                """
                SELECT core.record_gateway_tool_event(
                    'tev_bad', %s, 'job_01M882G20CAMSQWE8SVGP02RHD', 1, 'w1', 'procurement', 1,
                    'price_check', NULL, 'denied', 'LEASE_LOST', NULL, NULL, NULL, now(), now(), 1
                )
                """,
                (TENANT_A,),
            )
        conn.rollback()


@pytest.mark.db
def test_db_multi_attempt_lease_lost_gateway_denials_and_trace_projection(
    seeded_db: Database,
    console_db: Database,
    internal_db: Database,
) -> None:
    _, job_id = _seed_invoice_and_job(seeded_db)
    c_client, i_client, sign_in = _make_apps(console_db, internal_db)
    svc_hdr = {"X-Service-Key": AGENT_KEY}

    # Attempt 1 claimed by worker-1
    claim1 = i_client.post(
        "/internal/jobs:claim",
        headers=svc_hdr,
        json={"worker_id": "worker-1", "task_types": ["investigate_invoice"]},
    )
    assert claim1.status_code == 200
    assert claim1.json()["job_id"] == job_id
    assert claim1.json()["attempt"] == 1

    sess1 = i_client.post(
        f"/internal/jobs/{job_id}/session",
        headers=svc_hdr,
        json={"worker_id": "worker-1", "attempt": 1},
    )
    assert sess1.status_code == 200
    proc_bot = next(b for b in sess1.json()["bots"] if b["bot_id"] == "procurement")
    tok1 = proc_bot["capability_token"]

    # Emit runtime span + runtime_local denial on attempt 1
    r_tr1 = i_client.post(
        f"/internal/jobs/{job_id}/trace-events",
        headers=svc_hdr,
        json={
            "worker_id": "worker-1",
            "attempt": 1,
            "events": [
                {
                    "event_id": "tev_att1_span",
                    "span_id": "spn_att1_bot",
                    "phase": "start",
                    "kind": "bot",
                    "name": "bot.run",
                    "source": "runtime",
                    "bot_id": "procurement",
                    "bot_version": proc_bot["bot_version"],
                    "model": "gpt-6-luna",
                    "prompt_hash": "sha256:" + "a" * 64,
                    "status": "running",
                    "at": NOW.isoformat(),
                },
                {
                    "event_id": "tev_att1_local",
                    "span_id": "spn_att1_local",
                    "parent_span_id": "spn_att1_bot",
                    "phase": "point",
                    "kind": "tool",
                    "name": "tool.local_denied",
                    "source": "runtime_local",
                    "bot_id": "procurement",
                    "bot_version": proc_bot["bot_version"],
                    "tool_id": "evil_unregistered_tool",
                    "status": "denied",
                    "error_code": "TOOL_NOT_GRANTED_LOCAL",
                    "at": NOW.isoformat(),
                    "duration_ms": 0,
                },
            ],
        },
    )
    assert r_tr1.status_code == 204

    # Authenticated 403 TOOL_NOT_GRANTED on attempt 1 (inbox not granted to procurement)
    r403 = i_client.post(
        "/internal/tools/inbox:invoke",
        headers={"Authorization": f"Bearer {tok1}", "X-Trace-Parent-Span-Id": "spn_att1_bot"},
        json={"input": {}},
    )
    assert r403.status_code == 403

    # Verify NONE of those denials entered core.tool_calls (evidence/prefetch integrity!)
    with seeded_db.connect() as conn:
        tc_count = conn.execute(
            "SELECT COUNT(*) AS c FROM core.tool_calls WHERE job_id = %s",
            (job_id,),
        ).fetchone()["c"]
        assert tc_count == 0

    # Expire attempt 1 lease and claim attempt 2 by worker-2 -> attempt 1 becomes superseded/LEASE_LOST
    with seeded_db.connect() as conn:
        with conn.transaction():
            conn.execute(
                "UPDATE core.jobs SET lease_expires_at = clock_timestamp() - interval '10 seconds' WHERE job_id = %s",
                (job_id,),
            )

    claim2 = i_client.post(
        "/internal/jobs:claim",
        headers=svc_hdr,
        json={"worker_id": "worker-2", "task_types": ["investigate_invoice"]},
    )
    assert claim2.status_code == 200
    assert claim2.json()["attempt"] == 2

    # Stale attempt 1 token invokes tool -> 409 LEASE_LOST recorded by gateway into historical attempt 1!
    r_stale_tool = i_client.post(
        "/internal/tools/invoices:invoke",
        headers={"Authorization": f"Bearer {tok1}"},
        json={"input": {}},
    )
    assert r_stale_tool.status_code == 409
    assert r_stale_tool.json()["code"] == "LEASE_LOST"

    # Stale worker-1 trace-events rejected with 409 LEASE_LOST
    r_stale_tr = i_client.post(
        f"/internal/jobs/{job_id}/trace-events",
        headers=svc_hdr,
        json={
            "worker_id": "worker-1",
            "attempt": 1,
            "events": [
                {
                    "event_id": "tev_stale_reject",
                    "span_id": "spn_stale",
                    "phase": "point",
                    "kind": "bot",
                    "name": "bot.run",
                    "source": "runtime",
                    "status": "ok",
                    "at": NOW.isoformat(),
                }
            ],
        },
    )
    assert r_stale_tr.status_code == 409

    # Attempt 2 opens session and invokes a real granted tool (invoices) -> stored in core.tool_calls
    sess2 = i_client.post(
        f"/internal/jobs/{job_id}/session",
        headers=svc_hdr,
        json={"worker_id": "worker-2", "attempt": 2},
    )
    assert sess2.status_code == 200
    proc_bot2 = next(b for b in sess2.json()["bots"] if b["bot_id"] == "procurement")
    r_inv2 = i_client.post(
        "/internal/tools/invoices:invoke",
        headers={"Authorization": f"Bearer {proc_bot2['capability_token']}"},
        json={"input": {}},
    )
    assert r_inv2.status_code == 200

    # Console trace endpoint (PA & RL): verifies both attempts, zero payload leak, unknown tool sentinel
    pa_hdr = sign_in(STAFF_OPERATOR)
    tref = anonymize_tenant_ref(TENANT_A, TENANT_SECRET)

    r_list = c_client.get("/console/jobs", params={"tenant_ref": tref}, headers=pa_hdr)
    assert r_list.status_code == 200, r_list.text
    page = ConsoleJobPage.model_validate(r_list.json())
    assert any(it.job_id == job_id for it in page.items)

    r_trace = c_client.get(f"/console/jobs/{job_id}/trace", headers=pa_hdr)
    assert r_trace.status_code == 200, r_trace.text
    trace = ConsoleJobTrace.model_validate(r_trace.json())
    assert len(trace.attempts) == 2

    att1, att2 = trace.attempts[0], trace.attempts[1]
    assert att1.status == "superseded"
    assert att1.error_code == "LEASE_LOST"
    assert att1.has_missing_logs is True
    assert "lease_lost" in att1.missing_reasons
    assert "incomplete_span" in att1.missing_reasons
    assert att1.spans[0].status == "incomplete"
    assert att1.spans[0].missing_end is True
    denied_codes_att1 = {(d.source, d.tool_id, d.error_code) for d in att1.denied_tool_calls}
    assert ("runtime_local", UNKNOWN_TOOL_ID, "TOOL_NOT_GRANTED_LOCAL") in denied_codes_att1
    assert ("core_gateway", "inbox", "TOOL_NOT_GRANTED") in denied_codes_att1
    assert ("core_gateway", "invoices", "LEASE_LOST") in denied_codes_att1
    assert len(att1.tool_calls) == 0

    assert len(att2.tool_calls) == 1
    assert att2.tool_calls[0].tool_id == "invoices"
    assert att2.tool_calls[0].source == "core_evidence"

    # Zero sensitive merchant identifiers/payloads in serialized JSON
    raw_out = json.dumps(r_trace.json())
    assert TENANT_A not in raw_out
    assert "0000123" not in raw_out
    assert "evil_unregistered_tool" not in raw_out


@pytest.mark.db
def test_db_legacy_job_and_retention_pruning_preserves_evidence(
    seeded_db: Database,
    console_db: Database,
    internal_db: Database,
    worker_db: Database,
) -> None:
    _, legacy_job_id = _seed_invoice_and_job(seeded_db, status="completed", attempt=1)
    tcl_id = new_id("tcl")
    with seeded_db.connect() as conn:
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO core.tool_calls (
                    tool_call_id, tenant_id, job_id, attempt, bot_id, tool_id,
                    input, output, provenance, created_at
                )
                VALUES (%s, %s, %s, 1, 'procurement', 'price_check', %s, %s, 'trusted', %s)
                """,
                (tcl_id, TENANT_A, legacy_job_id, Jsonb({"sku": "MILK"}), Jsonb({"delta_pct": 0}), NOW),
            )
            # Insert an old trace_access_log row and old operational metadata to verify batch pruning
            conn.execute(
                """
                INSERT INTO risk.trace_access_log (log_id, staff_id, action, target_job_id, outcome, accessed_at)
                VALUES (%s, %s, 'list_jobs', NULL, 'ok', %s)
                """,
                (new_id("tal"), STAFF_OPERATOR, NOW - timedelta(days=120)),
            )

    c_client, _, sign_in = _make_apps(console_db, internal_db)
    rl_hdr = sign_in(STAFF_CHECKER)
    r_leg = c_client.get(f"/console/jobs/{legacy_job_id}/trace", headers=rl_hdr)
    assert r_leg.status_code == 200, r_leg.text
    tr = ConsoleJobTrace.model_validate(r_leg.json())
    assert tr.legacy_data is True
    assert tr.has_missing_logs is True
    assert tr.attempts[0].status == "legacy"
    assert "legacy_no_trace_rows" in tr.attempts[0].missing_reasons
    assert len(tr.attempts[0].tool_calls) == 1
    assert tr.attempts[0].tool_calls[0].tool_call_id == tcl_id

    # Batch retention pruning via worker role removes old trace_access_log, NEVER touches core.tool_calls!
    with worker_db.connect() as conn:
        with conn.transaction():
            stats = prune_expired_trace_metadata(
                conn,
                now_wall=NOW,
                metadata_retention_days=30,
                audit_retention_days=90,
                batch_size=100,
            )
    assert stats["trace_access_log_deleted"] >= 1
    with seeded_db.connect() as conn:
        still_there = conn.execute(
            "SELECT 1 FROM core.tool_calls WHERE tool_call_id = %s",
            (tcl_id,),
        ).fetchone()
        assert still_there is not None
