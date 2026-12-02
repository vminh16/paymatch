"""Unit & HTTP tests for Phase 2 A2 read-only Console trace (RBAC, projection, gateway/runtime ingest, SQL guards)."""

from __future__ import annotations

import base64
import json
import pathlib
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from paymatch_contracts.console import ConsoleJobPage, ConsoleJobSummary, ConsoleJobTrace

from core.control.domain.trace import (
    UNKNOWN_TOOL_ID,
    normalize_trace_error_code,
    normalize_trace_tool_id,
    project_console_job_summary,
    project_console_job_trace,
)
from core.entrypoints.console_api import create_console_app
from core.entrypoints.internal_api import create_internal_app
from core.shared.clock import FixedClock
from core.shared.config import CoreSettings
from core.shared.hashing import anonymize_tenant_ref
from core.shared.jwt_tokens import Ed25519KeyManager, StaticJwksVerifier
from core.tools.domain.registry import V1_TOOL_SPECS

VN_TZ = timezone(timedelta(hours=7))
NOW = datetime(2026, 11, 26, 10, 30, tzinfo=VN_TZ)
JOB_ID = "job_01M882G20CAMSQWE8SVGP02RHD"
JOB_ID_2 = "job_01M882G20CAMSQWE8SVGP02RHE"
TENANT_A = "ten_01M88D3C06B97Y4G0S9W8BVKNG"
TENANT_SECRET = "test-tenant-ref-secret"
KNOWN_TOOLS = frozenset(V1_TOOL_SPECS.keys())
MIGRATION_021 = pathlib.Path(__file__).resolve().parents[1] / "migrations" / "021_console_trace.sql"
SEEDER_PY = pathlib.Path(__file__).resolve().parents[1] / "src" / "core" / "persistence" / "seeder.py"


class _FakeResult:
    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self._rows = list(rows or [])

    def fetchone(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)


class _FakeConsoleConn:
    def __init__(self, state: dict[str, Any], login_role: str | None) -> None:
        self.state = state
        self.login_role = login_role
        self.local_role: str | None = login_role

    @contextmanager
    def transaction(self):
        yield self

    def execute(self, sql: str, params: Any = None) -> _FakeResult:
        q = " ".join(sql.split())
        p = tuple(params) if isinstance(params, (list, tuple)) else ()

        if q == "SET LOCAL ROLE staff":
            self.local_role = "staff"
            return _FakeResult()

        if "SELECT staff_id, name FROM control.staff_users WHERE staff_id = %s" in q:
            u = self.state["staff_users"].get(p[0])
            return _FakeResult([u] if u else [])

        if "SELECT role FROM control.staff_roles WHERE staff_id = %s" in q:
            roles = self.state["staff_roles"].get(p[0], [])
            return _FakeResult([{"role": r} for r in roles])

        if "SELECT risk.list_console_jobs(" in q:
            # Verify narrow console_api login path (NOT SET LOCAL ROLE staff)
            self.state["fn_call_roles"].append(("list_console_jobs", self.local_role))
            staff_id = p[0]
            db_roles = set(self.state["db_staff_roles"].get(staff_id, []))
            if not (db_roles & {"platform_admin", "risk_lead"}):
                raise psycopg.errors.RaiseException("STAFF_FORBIDDEN")
            self.state["list_calls"].append(p)
            return _FakeResult([{"result": {"items": self.state["job_rows"]}}])

        if "SELECT risk.get_console_job_trace(" in q:
            self.state["fn_call_roles"].append(("get_console_job_trace", self.local_role))
            staff_id, job_id = p[0], p[1]
            db_roles = set(self.state["db_staff_roles"].get(staff_id, []))
            if not (db_roles & {"platform_admin", "risk_lead"}):
                raise psycopg.errors.RaiseException("STAFF_FORBIDDEN")
            self.state["trace_calls"].append(p)
            trace = self.state["traces"].get(job_id)
            if trace is None:
                return _FakeResult([{"result": {"found": False}}])
            return _FakeResult([{"result": {"found": True, **trace}}])

        if "INSERT INTO risk.trace_access_log" in q:
            if "'list_jobs'" in q:
                entry = {
                    "log_id": p[0],
                    "staff_id": p[1],
                    "action": "list_jobs",
                    "target_job_id": None,
                    "outcome": "ok",
                    "filter_summary": p[2].obj if hasattr(p[2], "obj") else p[2],
                    "accessed_at": p[3],
                }
            elif "'get_job_trace'" in q:
                entry = {
                    "log_id": p[0],
                    "staff_id": p[1],
                    "action": "get_job_trace",
                    "target_job_id": p[2],
                    "outcome": "ok",
                    "filter_summary": p[3].obj if hasattr(p[3], "obj") else p[3],
                    "accessed_at": p[4],
                }
            else:
                entry = {
                    "log_id": p[0],
                    "staff_id": p[1],
                    "action": p[2],
                    "target_job_id": p[3],
                    "outcome": p[4],
                    "filter_summary": p[5].obj if hasattr(p[5], "obj") else p[5],
                    "accessed_at": p[6],
                }
            self.state["trace_access_log"].append(entry)
            return _FakeResult()

        if "INSERT INTO risk.access_log" in q:
            self.state["cskh_access_log"].append(p)
            return _FakeResult()

        return _FakeResult([])


class _FakeConsoleDb:
    def __init__(self, state: dict[str, Any]) -> None:
        self.state = state

    @contextmanager
    def connect(self, *, role: str | None = None, tenant_id: str | None = None, autocommit: bool = False):
        yield _FakeConsoleConn(self.state, role)

    def ping(self) -> bool:
        return True


def _build_console_trace_fixture():
    priv = Ed25519PrivateKey.generate()
    raw_pub = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    x_b64 = base64.urlsafe_b64encode(raw_pub).rstrip(b"=").decode("ascii")
    verifier = StaticJwksVerifier({"keys": [{"kty": "OKP", "crv": "Ed25519", "kid": "k1", "x": x_b64}]})

    tref = anonymize_tenant_ref(TENANT_A, TENANT_SECRET)
    # Deliberately pollute raw rows with forbidden sensitive fields to prove allowlist projection strips them all!
    raw_job_row = {
        "job_id": JOB_ID,
        "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
        "task_type": "investigate_invoice",
        "status": "completed",
        "tenant_ref": tref,
        "tenant_id": TENANT_A,  # FORBIDDEN
        "invoice_id": "inv_01SECRET",  # FORBIDDEN
        "conversation_id": "cnv_01SECRET",  # FORBIDDEN
        "store_name": "Lá Xanh Q1",  # FORBIDDEN
        "current_attempt": 2,
        "attempt_count": 2,
        "bot_ids": ["procurement", "fraud-control"],
        "denied_count": 2,
        "error_code": None,
        "has_missing_logs": True,
        "legacy_data": False,
        "created_at": NOW.isoformat(),
        "started_at": NOW.isoformat(),
        "completed_at": (NOW + timedelta(seconds=12)).isoformat(),
        "duration_ms": 12000,
    }
    raw_trace = {
        "job_id": JOB_ID,
        "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
        "task_type": "investigate_invoice",
        "status": "completed",
        "tenant_ref": tref,
        "tenant_id": TENANT_A,  # FORBIDDEN
        "invoice_id": "inv_01SECRET",  # FORBIDDEN
        "prompt_text": "SECRET SYSTEM PROMPT",  # FORBIDDEN
        "current_attempt": 2,
        "created_at": NOW.isoformat(),
        "started_at": NOW.isoformat(),
        "completed_at": (NOW + timedelta(seconds=12)).isoformat(),
        "has_missing_logs": True,
        "legacy_data": False,
        "spans": [],
        "tool_calls": [],
        "attempts": [
            {
                "attempt": 1,
                "worker_id": "agent-worker-01",
                "status": "superseded",
                "started_at": NOW.isoformat(),
                "ended_at": (NOW + timedelta(seconds=5)).isoformat(),
                "lease_expires_at": (NOW + timedelta(seconds=3)).isoformat(),
                "duration_ms": 5000,
                "error_code": "LEASE_LOST",
                "model": "gpt-6-luna",
                "required_bot_ids": ["procurement"],
                "skipped_bots": [],
                "bots": [
                    {
                        "bot_id": "procurement",
                        "bot_version": 2,
                        "prompt_hash": "sha256:" + "a" * 64,
                        "skills_used": [{"skill_id": "procurement_checklist", "version": 1, "content_sha256": "b" * 64}],
                        "model": "gpt-6-luna",
                        "status": "incomplete",
                        "error_code": None,
                        "started_at": NOW.isoformat(),
                        "ended_at": None,
                        "duration_ms": None,
                    }
                ],
                "has_missing_logs": True,
                "missing_reasons": ["lease_lost", "incomplete_span"],
                "spans": [
                    {
                        "span_id": "spn_bot_1",
                        "parent_span_id": "spn_sup_1",
                        "kind": "bot",
                        "name": "bot.run",
                        "source": "runtime",
                        "bot_id": "procurement",
                        "bot_version": 2,
                        "tool_id": None,
                        "tool_call_id": None,
                        "correlation_id": "spn_bot_1",
                        "model": "gpt-6-luna",
                        "prompt_hash": "sha256:" + "a" * 64,
                        "skills_used": [{"skill_id": "procurement_checklist", "version": 1}],
                        "started_at": NOW.isoformat(),
                        "ended_at": None,
                        "duration_ms": None,
                        "status": "incomplete",
                        "error_code": None,
                        "provenance": None,
                        "missing_end": True,
                        "stack_trace": "Traceback (most recent call last): secret",  # FORBIDDEN
                        "prompt_text": "secret prompt",  # FORBIDDEN
                    }
                ],
                "tool_calls": [],
                "denied_tool_calls": [
                    {
                        "event_id": "tev_lease_1",
                        "tool_id": "price_check",
                        "bot_id": "procurement",
                        "bot_version": 2,
                        "source": "core_gateway",
                        "status": "denied",
                        "error_code": "LEASE_LOST",
                        "at": (NOW + timedelta(seconds=6)).isoformat(),
                        "duration_ms": 4,
                        "parent_span_id": "spn_bot_1",
                        "correlation_id": "spn_tc_old",
                        "input": {"secret_sku": "ABC"},  # FORBIDDEN
                    }
                ],
                "timeline_total": 2,
                "timeline_offset": 0,
                "timeline_limit": 100,
                "has_more_timeline": False,
            },
            {
                "attempt": 2,
                "worker_id": "agent-worker-02",
                "status": "completed",
                "started_at": (NOW + timedelta(seconds=6)).isoformat(),
                "ended_at": (NOW + timedelta(seconds=12)).isoformat(),
                "lease_expires_at": (NOW + timedelta(seconds=126)).isoformat(),
                "duration_ms": 6000,
                "error_code": None,
                "model": "gpt-6-luna",
                "required_bot_ids": ["procurement"],
                "skipped_bots": [],
                "bots": [
                    {
                        "bot_id": "procurement",
                        "bot_version": 2,
                        "prompt_hash": "sha256:" + "a" * 64,
                        "skills_used": [{"skill_id": "procurement_checklist", "version": 1}],
                        "model": "gpt-6-luna",
                        "status": "ok",
                        "error_code": None,
                        "started_at": (NOW + timedelta(seconds=7)).isoformat(),
                        "ended_at": (NOW + timedelta(seconds=10)).isoformat(),
                        "duration_ms": 3000,
                    }
                ],
                "has_missing_logs": False,
                "missing_reasons": [],
                "spans": [],
                "tool_calls": [
                    {
                        "tool_call_id": "tcl_01M881V688YK0A46F0RNNJENR1",
                        "tool_id": "price_check",
                        "bot_id": "procurement",
                        "bot_version": 2,
                        "provenance": "trusted",
                        "status": "ok",
                        "error_code": None,
                        "started_at": (NOW + timedelta(seconds=8)).isoformat(),
                        "ended_at": (NOW + timedelta(seconds=8, milliseconds=120)).isoformat(),
                        "duration_ms": 120,
                        "parent_span_id": "spn_bot_2",
                        "correlation_id": "spn_tc_2",
                        "source": "core_evidence",
                        "input": {"invoice_total": 999999},  # FORBIDDEN
                        "output": {"seller_phone": "0909123456"},  # FORBIDDEN
                        "reason": "free text reason",  # FORBIDDEN
                    }
                ],
                "denied_tool_calls": [
                    {
                        "event_id": "tev_local_1",
                        "tool_id": "exec_shell_not_in_registry",
                        "bot_id": "procurement",
                        "bot_version": 2,
                        "source": "runtime_local",
                        "status": "denied",
                        "error_code": "TOOL_NOT_GRANTED_LOCAL",
                        "at": (NOW + timedelta(seconds=9)).isoformat(),
                        "duration_ms": 0,
                        "parent_span_id": "spn_bot_2",
                        "correlation_id": "spn_deny_local",
                    }
                ],
                "timeline_total": 2,
                "timeline_offset": 0,
                "timeline_limit": 100,
                "has_more_timeline": False,
            },
        ],
    }

    state: dict[str, Any] = {
        "staff_users": {
            "stf_pa": {"staff_id": "stf_pa", "name": "Quản trị nền tảng"},
            "stf_rl": {"staff_id": "stf_rl", "name": "Trưởng nhóm rủi ro"},
            "stf_ra": {"staff_id": "stf_ra", "name": "Chuyên viên rủi ro"},
            "stf_cs": {"staff_id": "stf_cs", "name": "Chăm sóc khách hàng"},
            "stf_revoked": {"staff_id": "stf_revoked", "name": "Cựu quản trị"},
        },
        "staff_roles": {
            "stf_pa": ["platform_admin"],
            "stf_rl": ["risk_lead"],
            "stf_ra": ["risk_analyst"],
            "stf_cs": ["support_agent"],
            "stf_revoked": ["platform_admin"],  # JWT has PA, but DB role removed below!
        },
        "db_staff_roles": {
            "stf_pa": ["platform_admin"],
            "stf_rl": ["risk_lead"],
            "stf_ra": ["risk_analyst"],
            "stf_cs": ["support_agent"],
            "stf_revoked": ["risk_analyst"],  # Revoked in DB after JWT issued
        },
        "job_rows": [raw_job_row],
        "traces": {JOB_ID: raw_trace},
        "fn_call_roles": [],
        "list_calls": [],
        "trace_calls": [],
        "trace_access_log": [],
        "cskh_access_log": [],
    }
    db = _FakeConsoleDb(state)
    cfg = CoreSettings(tenant_ref_hmac_secret=TENANT_SECRET)
    app = create_console_app(
        cfg,
        db=db,
        jwks_verifier=verifier,
        session_keys=Ed25519KeyManager(),
        clock=FixedClock(NOW),
    )
    client = TestClient(app)

    def auth_for(staff_id: str) -> dict[str, str]:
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
        resp = client.post("/console/auth/session", json={"sso_token": sso})
        assert resp.status_code == 200, resp.text
        return {"Authorization": f"Bearer {resp.json()['staff_jwt']}"}

    return client, state, auth_for, tref


# ---------------------------------------------------------------------------
# 1. Domain allowlist & strict projection tests
# ---------------------------------------------------------------------------


def test_domain_normalization_and_unknown_tool_fixed_code() -> None:
    assert normalize_trace_tool_id("price_check", KNOWN_TOOLS) == "price_check"
    assert normalize_trace_tool_id("load_skill", KNOWN_TOOLS) == "load_skill"
    assert normalize_trace_tool_id("arbitrary_unregistered_tool", KNOWN_TOOLS) == UNKNOWN_TOOL_ID
    assert normalize_trace_tool_id("", KNOWN_TOOLS) == UNKNOWN_TOOL_ID
    assert normalize_trace_tool_id(None, KNOWN_TOOLS) is None

    assert normalize_trace_error_code("KILL_SWITCH_ACTIVE") == "KILL_SWITCH_ACTIVE"
    assert normalize_trace_error_code("VALIDATION_FAILED") == "INVALID_INPUT"
    assert normalize_trace_error_code("psycopg.OperationalError: password=secret") == "RUNTIME_ERROR"
    assert normalize_trace_error_code(None) is None


def test_projection_strips_all_sensitive_fields_and_matches_contract() -> None:
    tref = anonymize_tenant_ref(TENANT_A, TENANT_SECRET)
    projected = project_console_job_summary(
        {
            "job_id": JOB_ID,
            "trace_id": JOB_ID,
            "task_type": "investigate_invoice",
            "status": "completed",
            "tenant_ref": tref,
            "tenant_id": TENANT_A,
            "invoice_id": "inv_LEAK",
            "payload": {"secret": True},
            "current_attempt": 1,
            "attempt_count": 1,
            "bot_ids": ["procurement"],
            "denied_count": 0,
            "error_code": "free text leak",
            "has_missing_logs": False,
            "legacy_data": False,
            "created_at": NOW,
            "started_at": NOW,
            "completed_at": NOW,
            "duration_ms": 250,
        },
        iso_fn=lambda d: d.isoformat() if isinstance(d, datetime) else d,
    )
    ConsoleJobSummary.model_validate(projected)
    assert projected["error_code"] == "RUNTIME_ERROR"
    serialized = json.dumps(projected)
    for forbidden in (TENANT_A, "inv_LEAK", "payload", "secret", "free text leak"):
        assert forbidden not in serialized


# ---------------------------------------------------------------------------
# 2. Multi-role RBAC, DB verification, allowlist projection & audit logging
# ---------------------------------------------------------------------------


def test_console_trace_multi_role_rbac_and_db_role_check() -> None:
    client, state, auth_for, tref = _build_console_trace_fixture()

    # Unauthenticated -> 401
    assert client.get("/console/jobs").status_code == 401
    assert client.get(f"/console/jobs/{JOB_ID}/trace").status_code == 401

    # RA-only & CS-only -> 403 FORBIDDEN on BOTH endpoints, audited to risk.trace_access_log (NOT risk.access_log)
    for staff_id in ("stf_ra", "stf_cs"):
        hdr = auth_for(staff_id)
        r_list = client.get("/console/jobs", headers=hdr)
        assert r_list.status_code == 403
        assert r_list.json()["code"] == "FORBIDDEN"

        r_trace = client.get(f"/console/jobs/{JOB_ID}/trace", headers=hdr)
        assert r_trace.status_code == 403
        assert r_trace.json()["code"] == "FORBIDDEN"

    # DB-level role enforcement: JWT had PA, but DB revoked PA -> 403 STAFF_FORBIDDEN
    revoked_hdr = auth_for("stf_revoked")
    assert client.get("/console/jobs", headers=revoked_hdr).status_code == 403
    assert client.get(f"/console/jobs/{JOB_ID}/trace", headers=revoked_hdr).status_code == 403

    # PA and RL -> 200 OK via narrow console_api login path (local_role is None, NEVER 'staff')
    for staff_id in ("stf_pa", "stf_rl"):
        hdr = auth_for(staff_id)
        r_list = client.get("/console/jobs", params={"tenant_ref": tref}, headers=hdr)
        assert r_list.status_code == 200, r_list.text
        page = ConsoleJobPage.model_validate(r_list.json())
        assert len(page.items) == 1
        assert page.items[0].tenant_ref == tref

        r_trace = client.get(f"/console/jobs/{JOB_ID}/trace", headers=hdr)
        assert r_trace.status_code == 200, r_trace.text
        trace = ConsoleJobTrace.model_validate(r_trace.json())
        assert len(trace.attempts) == 2
        assert trace.attempts[0].status == "superseded"
        assert trace.attempts[0].denied_tool_calls[0].error_code == "LEASE_LOST"
        # Unknown tool normalized to fixed sentinel '__unknown_tool__'
        assert trace.attempts[1].denied_tool_calls[0].tool_id == UNKNOWN_TOOL_ID
        assert trace.attempts[1].denied_tool_calls[0].source == "runtime_local"

        # Zero leakage of forbidden fields anywhere in response JSON
        raw_json = r_list.text + r_trace.text
        for secret in (
            TENANT_A,
            "inv_01SECRET",
            "cnv_01SECRET",
            "Lá Xanh Q1",
            "SECRET SYSTEM PROMPT",
            "Traceback",
            "0909123456",
            "exec_shell_not_in_registry",
            "free text reason",
            "secret_sku",
        ):
            assert secret not in raw_json

    # Narrow DB path: every call to risk.list_console_jobs / risk.get_console_job_trace ran WITHOUT SET LOCAL ROLE staff
    assert state["fn_call_roles"]
    assert all(role is None for _, role in state["fn_call_roles"])

    # Read audit logged strictly once per request to risk.trace_access_log; risk.access_log (CSKH) untouched!
    assert len(state["cskh_access_log"]) == 0
    # 2 (stf_ra) + 2 (stf_cs) + 2 (stf_revoked) + 2 (stf_pa) + 2 (stf_rl) = 10 requests -> 10 audit rows
    assert len(state["trace_access_log"]) == 10
    outcomes_by_staff = [(e["staff_id"], e["action"], e["outcome"]) for e in state["trace_access_log"]]
    assert ("stf_ra", "list_jobs", "refused") in outcomes_by_staff
    assert ("stf_cs", "get_job_trace", "refused") in outcomes_by_staff
    assert ("stf_revoked", "get_job_trace", "refused") in outcomes_by_staff
    assert ("stf_pa", "list_jobs", "ok") in outcomes_by_staff
    assert ("stf_rl", "get_job_trace", "ok") in outcomes_by_staff


def test_console_trace_validation_and_not_found_audit() -> None:
    client, state, auth_for, _ = _build_console_trace_fixture()
    hdr = auth_for("stf_pa")

    assert client.get("/console/jobs", params={"tenant_ref": TENANT_A}, headers=hdr).status_code == 400
    assert client.get("/console/jobs", params={"task_type": "drop_table"}, headers=hdr).status_code == 400
    assert client.get("/console/jobs", params={"status": "hacked"}, headers=hdr).status_code == 400
    assert client.get("/console/jobs/not-a-job-id/trace", headers=hdr).status_code == 400
    assert client.get(f"/console/jobs/{JOB_ID_2}/trace", headers=hdr).status_code == 404

    assert len(state["trace_access_log"]) == 5
    assert state["trace_access_log"][3]["target_job_id"] == "invalid_ref"
    assert state["trace_access_log"][3]["outcome"] == "refused"
    assert state["trace_access_log"][4]["target_job_id"] == JOB_ID_2
    assert state["trace_access_log"][4]["outcome"] == "not_found"


def test_console_trace_projection_failure_is_audited_once_as_error() -> None:
    client, state, auth_for, _ = _build_console_trace_fixture()
    state["job_rows"][0].pop("job_id")
    with pytest.raises(KeyError):
        client.get("/console/jobs", headers=auth_for("stf_pa"))

    assert [row["outcome"] for row in state["trace_access_log"]] == ["error"]


def test_console_trace_audit_does_not_store_raw_filter_text() -> None:
    client, state, auth_for, _ = _build_console_trace_fixture()
    response = client.get("/console/jobs", params={"bot_id": "person@example.com"}, headers=auth_for("stf_pa"))

    assert response.status_code == 200
    filter_summary = state["trace_access_log"][0]["filter_summary"]
    assert set(filter_summary) == {"bot_id_ref"}
    assert "person@example.com" not in json.dumps(filter_summary)


# ---------------------------------------------------------------------------
# 3. Internal API: trace-events lease fencing, no merchant SSE leak, gateway 401/403/423/409,
#    and progress real bot_version from attempt snapshot
# ---------------------------------------------------------------------------


class _FakeInternalConn:
    def __init__(self, state: dict[str, Any]) -> None:
        self.state = state

    @contextmanager
    def transaction(self):
        yield self

    def execute(self, sql: str, params: Any = None) -> _FakeResult:
        q = " ".join(sql.split())
        p = tuple(params) if isinstance(params, (list, tuple)) else ()

        if "SELECT core.lookup_job_tenant(" in q:
            return _FakeResult([{"tenant_id": TENANT_A if p[0] == JOB_ID else None}])

        if "SELECT * FROM core.jobs" in q and "lease_expires_at >= clock_timestamp()" in q:
            job = self.state["job"]
            matches = p == (job["job_id"], job["tenant_id"], job["worker_id"], job["attempt"])
            active = job["status"] == "running" and job["lease_expires_at"] >= job["db_now"]
            return _FakeResult([job] if matches and active else [])

        if "SELECT job_id FROM core.jobs" in q:
            job = self.state["job"]
            return _FakeResult([{"job_id": job["job_id"]}] if p == (job["job_id"], job["tenant_id"]) else [])

        if "SELECT bot_versions FROM core.job_attempts" in q:
            return _FakeResult([{"bot_versions": self.state["attempt_bot_versions"]}])

        if "INSERT INTO core.job_trace_event_receipts" in q:
            key = (p[0], p[1], p[2], p[3])
            if key in self.state["receipts"]:
                return _FakeResult([])
            self.state["receipts"].add(key)
            return _FakeResult([{"event_id": p[3]}])

        if "INSERT INTO core.job_trace_spans" in q:
            self.state["spans"].append(p)
            return _FakeResult()

        if "INSERT INTO core.job_tool_events" in q:
            self.state["tool_events"].append(p)
            return _FakeResult()

        if "SELECT core.record_gateway_tool_event(" in q:
            if self.state.get("fail_gateway_trace_write"):
                raise psycopg.OperationalError("simulated aux write error")
            self.state["gateway_events"].append(p)
            return _FakeResult([{"recorded": True}])

        if "FROM control.policies" in q and "kill_switch" in q:
            if self.state.get("kill_switch_active"):
                return _FakeResult([{"scope": "tool", "target_id": "price_check"}])
            return _FakeResult([])

        if "INSERT INTO core.sse_events" in q:
            self.state["sse_events"].append(p)
            return _FakeResult()

        if "INSERT INTO core.outbox" in q:
            self.state["outbox_events"].append(p)
            return _FakeResult()

        if "UPDATE core.jobs SET bot_states =" in q:
            self.state["updated_bot_states"] = p[0].obj if hasattr(p[0], "obj") else p[0]
            self.state["updated_bots_called"] = p[1].obj if hasattr(p[1], "obj") else p[1]
            return _FakeResult()

        if "INSERT INTO core.tool_calls" in q:
            self.state["tool_calls_inserted"].append(p)
            return _FakeResult()

        return _FakeResult([])


class _FakeInternalDb:
    def __init__(self, state: dict[str, Any]) -> None:
        self.state = state

    @contextmanager
    def connect(self, *, role: str | None = None, tenant_id: str | None = None, autocommit: bool = False):
        yield _FakeInternalConn(self.state)

    def ping(self) -> bool:
        return True


def _build_internal_fixture():
    cap_keys = Ed25519KeyManager()
    state: dict[str, Any] = {
        "job": {
            "job_id": JOB_ID,
            "tenant_id": TENANT_A,
            "task_type": "investigate_invoice",
            "status": "running",
            "attempt": 1,
            "worker_id": "worker-1",
            "lease_expires_at": NOW + timedelta(seconds=120),
            "db_now": NOW,
            "bot_states": [],
            "bots_called": [],
            "invoice_id": "inv_01M881V688YK0A46F0RNNJENR1",
            "subject": {"invoice_id": "inv_01M881V688YK0A46F0RNNJENR1"},
        },
        "attempt_bot_versions": {"procurement": 3},
        "receipts": set(),
        "spans": [],
        "tool_events": [],
        "gateway_events": [],
        "sse_events": [],
        "outbox_events": [],
        "tool_calls_inserted": [],
        "kill_switch_active": False,
        "fail_gateway_trace_write": False,
    }
    db = _FakeInternalDb(state)
    cfg = CoreSettings(internal_agent_service_key="agent-secret-key", sim_core_service_key="sim-secret-key")
    app = create_internal_app(
        cfg,
        db=db,
        capability_keys=cap_keys,
        clock=FixedClock(NOW),
        security_clock=FixedClock(NOW),
    )
    client = TestClient(app)

    def sign_cap(
        *,
        sub: str = "procurement",
        bot_version: int | None = 3,
        attempt: int = 1,
        worker_id: str = "worker-1",
        tools: list[str] | None = None,
    ) -> dict[str, str]:
        tok, _ = cap_keys.issue_capability_token(
            sub=sub,
            tenant_id=TENANT_A,
            job_id=JOB_ID,
            attempt=attempt,
            worker_id=worker_id,
            tools=tools if tools is not None else ["price_check"],
            bot_version=bot_version,
            invoice_id="inv_01M881V688YK0A46F0RNNJENR1",
            store_ids=None,
            now_ts=int(NOW.timestamp()),
            ttl_seconds=120,
        )
        return {"Authorization": f"Bearer {tok}"}

    return client, app, state, sign_cap


def test_internal_trace_events_lease_fencing_idempotency_and_zero_sse_leak() -> None:
    client, app, state, _ = _build_internal_fixture()
    svc_hdr = {"X-Service-Key": "agent-secret-key"}
    payload = {
        "worker_id": "worker-1",
        "attempt": 1,
        "events": [
            {
                "event_id": "tev_01",
                "span_id": "spn_bot_1",
                "parent_span_id": "spn_sup_1",
                "phase": "start",
                "kind": "bot",
                "name": "bot.run",
                "source": "runtime",
                "bot_id": "procurement",
                "bot_version": 3,
                "model": "gpt-6-luna",
                "prompt_hash": "sha256:" + "a" * 64,
                "status": "running",
                "at": NOW.isoformat(),
            },
            {
                "event_id": "tev_02",
                "span_id": "spn_local_deny",
                "parent_span_id": "spn_bot_1",
                "phase": "point",
                "kind": "tool",
                "name": "tool.local_denied",
                "source": "runtime_local",
                "bot_id": "procurement",
                "bot_version": 3,
                "tool_id": "unregistered_secret_tool",
                "status": "denied",
                "error_code": "TOOL_NOT_GRANTED_LOCAL",
                "at": NOW.isoformat(),
                "duration_ms": 0,
            },
        ],
    }

    # Missing auth -> 401
    assert client.post(f"/internal/jobs/{JOB_ID}/trace-events", json=payload).status_code == 401

    # Wrong attempt / wrong worker -> 409 LEASE_LOST
    bad_lease = client.post(
        f"/internal/jobs/{JOB_ID}/trace-events",
        headers=svc_hdr,
        json={**payload, "worker_id": "worker-stale"},
    )
    assert bad_lease.status_code == 409
    assert bad_lease.json()["code"] == "LEASE_LOST"

    # Extra forbidden field rejected by strict schema
    bad_extra = client.post(
        f"/internal/jobs/{JOB_ID}/trace-events",
        headers=svc_hdr,
        json={
            "worker_id": "worker-1",
            "attempt": 1,
            "events": [{**payload["events"][0], "prompt_text": "leak"}],
        },
    )
    assert bad_extra.status_code in (400, 422)

    # Valid batch -> 204, idempotent on replay, ZERO SSE/outbox events, ZERO core.tool_calls!
    ok1 = client.post(f"/internal/jobs/{JOB_ID}/trace-events", headers=svc_hdr, json=payload)
    assert ok1.status_code == 204
    ok2 = client.post(f"/internal/jobs/{JOB_ID}/trace-events", headers=svc_hdr, json=payload)
    assert ok2.status_code == 204

    assert len(state["spans"]) == 2
    assert len(state["tool_events"]) == 1
    # Unknown tool normalized to fixed sentinel '__unknown_tool__'
    assert state["tool_events"][0][6] == UNKNOWN_TOOL_ID
    assert state["sse_events"] == []
    assert state["outbox_events"] == []
    assert state["tool_calls_inserted"] == []
    assert app.state.trace_metrics.events_ingested == 2
    assert app.state.trace_metrics.events_deduplicated == 2


def test_internal_gateway_401_403_423_409_recording_and_aux_failure_isolation() -> None:
    client, app, state, sign_cap = _build_internal_fixture()

    # 1. Unverified 401 token -> increments metric, NEVER records onto any job!
    r401 = client.post(
        "/internal/tools/price_check:invoke",
        headers={"Authorization": "Bearer not-a-valid-jwt"},
        json={"input": {}},
    )
    assert r401.status_code == 401
    assert app.state.trace_metrics.unverified_token_rejections == 1
    assert len(state["gateway_events"]) == 0

    # 2. Authenticated 403 TOOL_NOT_GRANTED (known ungranted tool + unknown tool) -> recorded with tool_call_id=None
    hdr = sign_cap(tools=["price_check"])
    r403_known = client.post(
        "/internal/tools/inbox:invoke",
        headers={**hdr, "X-Trace-Span-Id": "spn_1", "X-Trace-Parent-Span-Id": "spn_bot_1"},
        json={"input": {}},
    )
    assert r403_known.status_code == 403
    assert r403_known.json()["code"] == "TOOL_NOT_GRANTED"
    assert state["gateway_events"][-1][7] == "inbox"
    assert state["gateway_events"][-1][8] is None  # tool_call_id MUST be None
    assert state["gateway_events"][-1][9] == "denied"
    assert state["gateway_events"][-1][10] == "TOOL_NOT_GRANTED"

    r403_unknown = client.post(
        "/internal/tools/does_not_exist:invoke",
        headers=hdr,
        json={"input": {}},
    )
    assert r403_unknown.status_code == 403
    assert state["gateway_events"][-1][7] == UNKNOWN_TOOL_ID
    assert state["gateway_events"][-1][10] == "UNKNOWN_TOOL"

    # 3. Authenticated 423 KILL_SWITCH_ACTIVE -> recorded with tool_call_id=None
    state["kill_switch_active"] = True
    r423 = client.post("/internal/tools/price_check:invoke", headers=hdr, json={"input": {}})
    assert r423.status_code == 423
    assert r423.json()["code"] == "KILL_SWITCH_ACTIVE"
    assert state["gateway_events"][-1][9] == "denied"
    assert state["gateway_events"][-1][10] == "KILL_SWITCH_ACTIVE"
    state["kill_switch_active"] = False

    # 4. Authenticated 409 LEASE_LOST (stale attempt token) -> gateway records LEASE_LOST on historical attempt!
    stale_hdr = sign_cap(attempt=1, worker_id="worker-1", tools=["price_check"])
    state["job"]["attempt"] = 2
    state["job"]["worker_id"] = "worker-2"
    r409 = client.post("/internal/tools/price_check:invoke", headers=stale_hdr, json={"input": {}})
    assert r409.status_code == 409
    assert r409.json()["code"] == "LEASE_LOST"
    assert state["gateway_events"][-1][3] == 1  # recorded against historical attempt 1!
    assert state["gateway_events"][-1][10] == "LEASE_LOST"

    # 5. Auxiliary trace write failure MUST NOT change HTTP error code/semantics
    state["fail_gateway_trace_write"] = True
    r403_aux_fail = client.post("/internal/tools/inbox:invoke", headers=hdr, json={"input": {}})
    assert r403_aux_fail.status_code == 403
    assert app.state.trace_metrics.aux_write_failures == 1
    assert state["tool_calls_inserted"] == []


def test_internal_progress_uses_real_bot_version_from_attempt_snapshot() -> None:
    client, _, state, _ = _build_internal_fixture()
    r = client.post(
        f"/internal/jobs/{JOB_ID}/progress",
        headers={"X-Service-Key": "agent-secret-key"},
        json={
            "worker_id": "worker-1",
            "attempt": 1,
            "events": [
                {"type": "bot.started", "bot_id": "procurement", "at": NOW.isoformat()},
            ],
        },
    )
    assert r.status_code == 204
    assert state["updated_bots_called"] == [{"bot_id": "procurement", "bot_version": 3, "times": 1}]


# ---------------------------------------------------------------------------
# 4. Static migration & demo reset / seeder guard checks (NO live reset!)
# ---------------------------------------------------------------------------


def test_migration_021_and_seeder_demo_reset_guards() -> None:
    sql = MIGRATION_021.read_text(encoding="utf-8")
    seeder = SEEDER_PY.read_text(encoding="utf-8")

    # All 5 new tables must be present in BOTH core.truncate_for_demo_reset() and seeder.truncate_all()
    for tbl in (
        "core.job_attempts",
        "core.job_trace_spans",
        "core.job_trace_event_receipts",
        "core.job_tool_events",
        "risk.trace_access_log",
    ):
        assert tbl in sql, f"{tbl} missing from 021_console_trace.sql"
        assert tbl in seeder, f"{tbl} missing from seeder.py truncate_all"

    # Narrow SECURITY DEFINER guards: console_api ONLY for read functions, internal_api for gateway writer
    assert "GRANT EXECUTE ON FUNCTION risk.list_console_jobs(" in sql
    assert "TO console_api, migrator;" in sql
    assert "REVOKE ALL ON FUNCTION risk.list_console_jobs(" in sql
    assert "FROM PUBLIC, staff, merchant;" in sql
    assert "REVOKE ALL ON FUNCTION core.record_gateway_tool_event(" in sql
    assert "TO internal_api, migrator;" in sql

    # Retention pruning function must NOT delete from authoritative evidence/audit tables
    prune_section = sql.split("CREATE OR REPLACE FUNCTION core.prune_trace_metadata", 1)[1].split(
        "CREATE OR REPLACE FUNCTION core.truncate_for_demo_reset", 1
    )[0]
    for protected in ("core.tool_calls", "core.findings", "core.audit_events", "risk.access_log"):
        assert f"DELETE FROM {protected}" not in prune_section
