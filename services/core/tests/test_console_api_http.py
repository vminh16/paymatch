"""Unit/HTTP tests for console-api (/console/*) with fake DB/ports, seeder & migration SQL guards."""

from __future__ import annotations

import base64
import json
import pathlib
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from core.entrypoints.console_api import create_console_app
from core.persistence.seeder import load_core_seed
from core.shared.clock import FixedClock
from core.shared.config import CoreSettings
from core.shared.jwt_tokens import Ed25519KeyManager, StaticJwksVerifier

VN_TZ = timezone(timedelta(hours=7))
MIGRATIONS = pathlib.Path(__file__).resolve().parents[1] / "migrations"
DEMO_DIR = pathlib.Path(__file__).resolve().parents[3] / "services" / "sim-world" / "data" / "demo"


class _FakeResult:
    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self._rows = list(rows or [])

    def fetchone(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)


class _FakeConn:
    def __init__(self, state: dict[str, Any]) -> None:
        self.state = state

    @contextmanager
    def transaction(self):
        yield self

    def execute(self, sql: str, params: Any = None) -> _FakeResult:
        q = " ".join(sql.split())
        p = tuple(params) if isinstance(params, (list, tuple)) else ()

        if "DELETE FROM control.console_idempotency_keys" in q:
            key = (p[0], p[1], p[2], p[3])
            cutoff = p[4]
            rec = self.state["idempotency"].get(key)
            if rec and rec["created_at"] < cutoff:
                self.state["idempotency"].pop(key, None)
            return _FakeResult()

        if "INSERT INTO control.console_idempotency_keys" in q:
            key = (p[0], p[1], p[2], p[3])
            if key in self.state["idempotency"]:
                return _FakeResult([])
            self.state["idempotency"][key] = {
                "request_hash": p[4],
                "status_code": None,
                "response_body": None,
                "created_at": p[5],
            }
            return _FakeResult([{"created_at": p[5]}])

        if "UPDATE control.console_idempotency_keys" in q:
            key = (p[2], p[3], p[4], p[5])
            body = p[1].obj if hasattr(p[1], "obj") else p[1]
            if key in self.state["idempotency"]:
                self.state["idempotency"][key]["status_code"] = p[0]
                self.state["idempotency"][key]["response_body"] = body
            return _FakeResult()

        if "FROM control.console_idempotency_keys" in q:
            key = (p[0], p[1], p[2], p[3])
            rec = self.state["idempotency"].get(key)
            return _FakeResult([rec] if rec else [])

        if "SELECT staff_id, name FROM control.staff_users WHERE staff_id = %s" in q:
            u = self.state["staff_users"].get(p[0])
            return _FakeResult([u] if u else [])

        if "SELECT staff_id, name FROM control.staff_users WHERE staff_id = ANY(%s)" in q:
            ids = set(p[0] or [])
            return _FakeResult([u for sid, u in self.state["staff_users"].items() if sid in ids])

        if "SELECT role FROM control.staff_roles WHERE staff_id = %s" in q:
            roles = self.state["staff_roles"].get(p[0], [])
            return _FakeResult([{"role": r} for r in roles])

        if "FROM control.kill_switch_release_requests WHERE request_id = %s" in q:
            rr = self.state["release_requests"].get(p[0])
            return _FakeResult([rr] if rr else [])

        if "FROM control.policies WHERE kind = 'kill_switch'" in q and "ORDER BY" in q:
            return _FakeResult(list(self.state["kill_switches"].values()))

        if "FROM control.kill_switch_release_requests WHERE kill_switch_id = ANY(%s)" in q:
            ids = set(p[0] or [])
            return _FakeResult([r for r in self.state["release_requests"].values() if r["kill_switch_id"] in ids])

        if "control.list_kill_switch_" in q:
            return _FakeResult([])

        if "FROM risk.alerts" in q and "ORDER BY" in q:
            return _FakeResult(list(self.state["alerts"].values()))

        if "INSERT INTO risk.access_log" in q:
            self.state.setdefault("access_log", []).append(
                {
                    "log_id": p[0],
                    "ticket_id": p[1],
                    "staff_id": p[2],
                    "resource_type": p[3],
                    "resource_id": p[4],
                    "outcome": p[5],
                    "accessed_at": p[6],
                }
            )
            return _FakeResult()

        if "SELECT indicator_id, kind, value_hash FROM risk.indicators WHERE indicator_id = ANY(%s)" in q:
            ids = set(p[0] or [])
            return _FakeResult([i for iid, i in self.state.get("indicators", {}).items() if iid in ids])

        return _FakeResult([])


class _FakeDb:
    def __init__(self, state: dict[str, Any], *, healthy: bool = True) -> None:
        self.state = state
        self.healthy = healthy
        self.roles_used: list[str | None] = []

    @contextmanager
    def connect(self, *, role: str | None = None, tenant_id: str | None = None, autocommit: bool = False):
        self.roles_used.append(role)
        yield _FakeConn(self.state)

    def ping(self) -> bool:
        return self.healthy


def _make_sso_fixture():
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    raw_pub = pub.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    x_b64 = base64.urlsafe_b64encode(raw_pub).rstrip(b"=").decode("ascii")
    jwks = {"keys": [{"kty": "OKP", "crv": "Ed25519", "kid": "k1", "x": x_b64}]}

    def sign_sso(staff_id: str, roles: list[str], *, aud: str = "paymatch-console", use: str = "sso_token") -> str:
        now = int(time.time())
        return jwt.encode(
            {
                "iss": "sim-world",
                "aud": aud,
                "sub": staff_id,
                "staff_roles": roles,
                "token_use": use,
                "iat": now,
                "exp": now + 3600,
            },
            priv,
            algorithm="EdDSA",
            headers={"kid": "k1"},
        )

    return StaticJwksVerifier(jwks), sign_sso


def _build_client(*, healthy: bool = True):
    state: dict[str, Any] = {
        "staff_users": {
            "stf_op": {"staff_id": "stf_op", "name": "Trần Minh Quân"},
            "stf_lead": {"staff_id": "stf_lead", "name": "Lê Bảo Ngọc"},
            "stf_cs": {"staff_id": "stf_cs", "name": "Nhân viên CSKH"},
        },
        "staff_roles": {
            "stf_op": ["risk_analyst", "support_agent", "platform_admin"],
            "stf_lead": ["risk_lead"],
            "stf_cs": ["support_agent"],
        },
        "alerts": {},
        "kill_switches": {},
        "release_requests": {
            "ksr_self": {
                "request_id": "ksr_self",
                "kill_switch_id": "ksw_1",
                "reason": "Tự đề xuất",
                "maker": "stf_lead",
                "checker": None,
                "decision_note": None,
                "status": "proposed",
                "created_at": datetime(2026, 11, 26, 9, 0, tzinfo=VN_TZ),
                "decided_at": None,
            }
        },
        "idempotency": {},
    }
    db = _FakeDb(state, healthy=healthy)
    verifier, sign_sso = _make_sso_fixture()
    keys = Ed25519KeyManager()
    app = create_console_app(
        CoreSettings(database_url="postgresql://console_api:dev@localhost/paymatch"),
        db=db,  # type: ignore[arg-type]
        jwks_verifier=verifier,
        session_keys=keys,
        clock=FixedClock(datetime(2026, 11, 26, 9, 30, tzinfo=VN_TZ)),
    )
    return TestClient(app), db, sign_sso


def test_healthz_and_readyz() -> None:
    client, _, _ = _build_client(healthy=True)
    assert client.get("/console/healthz").status_code == 200
    assert client.get("/console/readyz").status_code == 200

    bad_client, _, _ = _build_client(healthy=False)
    r = bad_client.get("/console/readyz")
    assert r.status_code == 503
    assert r.json()["code"] == "UPSTREAM_UNAVAILABLE"


def test_session_auth_and_me_use_staff_db_role() -> None:
    client, db, sign_sso = _build_client()

    assert client.get("/console/me").status_code == 401

    r_unk = client.post("/console/auth/session", json={"sso_token": sign_sso("stf_unknown", ["risk_analyst"])})
    assert r_unk.status_code == 401

    r_bad = client.post(
        "/console/auth/session",
        json={"sso_token": sign_sso("stf_op", ["risk_analyst"], use="momo_token")},
    )
    assert r_bad.status_code == 401

    r_ok = client.post(
        "/console/auth/session",
        json={"sso_token": sign_sso("stf_op", ["risk_analyst"])},
    )
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["staff"]["staff_id"] == "stf_op"
    assert set(body["staff"]["roles"]) == {"risk_analyst", "support_agent", "platform_admin"}
    assert db.roles_used == ["staff", "staff"]

    r_me = client.get("/console/me", headers={"Authorization": f"Bearer {body['staff_jwt']}"})
    assert r_me.status_code == 200
    assert r_me.json()["name"] == "Trần Minh Quân"


def test_rbac_least_privilege_and_maker_checker_guards() -> None:
    client, _, sign_sso = _build_client()

    def auth_headers(staff_id: str) -> dict[str, str]:
        r = client.post("/console/auth/session", json={"sso_token": sign_sso(staff_id, [])})
        assert r.status_code == 200
        return {"Authorization": f"Bearer {r.json()['staff_jwt']}"}

    cs_h = auth_headers("stf_cs")
    op_h = auth_headers("stf_op")
    lead_h = auth_headers("stf_lead")

    assert client.get("/console/kill-switches", headers=cs_h).status_code == 200
    assert client.get("/console/alerts", headers=cs_h).status_code == 403
    assert client.get("/console/kill-switches/targets", headers=cs_h).status_code == 403
    assert (
        client.post(
            "/console/kill-switches",
            headers={**cs_h, "Idempotency-Key": "k1"},
            json={"scope": "auto_pay_global", "target_id": None, "reason": "test"},
        ).status_code
        == 403
    )

    assert (
        client.post(
            "/console/kill-switch-release-requests/ksr_self:approve",
            headers={**op_h, "Idempotency-Key": "k2"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/console/kill-switch-release-requests/ksr_self:reject",
            headers={**op_h, "Idempotency-Key": "k3"},
            json={"note": "giữ lại"},
        ).status_code
        == 403
    )

    r_no_key = client.post(
        "/console/kill-switch-release-requests/ksr_self:approve",
        headers=lead_h,
    )
    assert r_no_key.status_code == 400
    assert r_no_key.json()["code"] == "VALIDATION_FAILED"

    r_self_app = client.post(
        "/console/kill-switch-release-requests/ksr_self:approve",
        headers={**lead_h, "Idempotency-Key": "k4"},
    )
    assert r_self_app.status_code == 409
    assert r_self_app.json()["code"] == "MAKER_CHECKER_VIOLATION"

    r_self_rej = client.post(
        "/console/kill-switch-release-requests/ksr_self:reject",
        headers={**lead_h, "Idempotency-Key": "k5"},
        json={"note": "tự từ chối"},
    )
    assert r_self_rej.status_code == 409
    assert r_self_rej.json()["code"] == "MAKER_CHECKER_VIOLATION"


def test_kill_switch_scope_and_reason_code_validation() -> None:
    client, _, sign_sso = _build_client()
    r = client.post("/console/auth/session", json={"sso_token": sign_sso("stf_op", [])})
    h = {"Authorization": f"Bearer {r.json()['staff_jwt']}", "Idempotency-Key": "ks-val-1"}

    r1 = client.post(
        "/console/kill-switches",
        headers=h,
        json={"scope": "auto_pay_global", "target_id": "ten_1", "reason": "sai"},
    )
    assert r1.status_code == 400

    r2 = client.post(
        "/console/kill-switches",
        headers=h,
        json={"scope": "bot", "target_id": None, "reason": "thiếu target"},
    )
    assert r2.status_code == 400

    # Invalid ReasonCode rejected on both POST /console/cross-alerts and GET /console/alerts
    r3 = client.post(
        "/console/cross-alerts",
        headers={**h, "Idempotency-Key": "rc-bad"},
        json={"indicator_ids": ["ind_1"], "reason_codes": ["NOT_A_REAL_CODE"], "note": "test"},
    )
    assert r3.status_code == 400
    assert r3.json()["code"] == "VALIDATION_FAILED"

    r4 = client.get("/console/alerts?reason_code=NOT_A_REAL_CODE", headers=h)
    assert r4.status_code == 400
    assert r4.json()["code"] == "VALIDATION_FAILED"


def test_core_seed_contains_staff_matching_identity_and_seeder_fails_loudly_when_missing(
    tmp_path: pathlib.Path,
) -> None:
    platform_cfg = json.loads((DEMO_DIR / "core_seed" / "platform_config.json").read_text(encoding="utf-8"))
    identity = json.loads((DEMO_DIR / "identity.json").read_text(encoding="utf-8"))
    assert platform_cfg["staff_users"] == identity["staff_users"]
    assert len(platform_cfg["staff_users"]) == 2

    # Build a minimal seed dir missing staff_users and verify seeder raises RuntimeError loudly
    (tmp_path / "tenant_and_stores.json").write_text('{"tenants":[],"stores":[],"users":[],"mandates":[]}', encoding="utf-8")
    (tmp_path / "vendors.json").write_text(
        '{"vendors":[],"vendor_accounts":[],"vendor_contracts":[]}', encoding="utf-8"
    )
    (tmp_path / "operations.json").write_text("{}", encoding="utf-8")
    (tmp_path / "platform_config.json").write_text(
        json.dumps(
            {
                "platform_limits": {
                    "auto_pay_per_invoice_vnd": 30000000,
                    "auto_pay_per_day_vnd": 50000000,
                    "updated_at": "2026-01-01T08:00:00+07:00",
                },
                "tool_grants": [],
            }
        ),
        encoding="utf-8",
    )

    class _NoopConn:
        @contextmanager
        def transaction(self):
            yield self

        def execute(self, *_args: Any, **_kwargs: Any) -> _FakeResult:
            return _FakeResult()

    with pytest.raises(RuntimeError, match="staff_users"):
        load_core_seed(_NoopConn(), seed_dir=tmp_path, reset=False)  # type: ignore[arg-type]


def test_anonymize_tenant_ref_uses_keyed_hmac_not_unkeyed_sha256() -> None:
    import hashlib
    from core.shared.hashing import anonymize_tenant_ref

    tid = "ten_01M88D3C06B97Y4G0S9W8BVKNG"
    ref_a = anonymize_tenant_ref(tid, "secret-alpha")
    ref_b = anonymize_tenant_ref(tid, "secret-beta")
    unkeyed = "tref_" + hashlib.sha256(tid.encode("utf-8")).hexdigest()[:16]
    unkeyed_prefixed = "tref_" + hashlib.sha256(f"paymatch-tenant-ref:{tid}".encode("utf-8")).hexdigest()[:16]

    assert ref_a.startswith("tref_")
    assert ref_a != ref_b
    assert ref_a != unkeyed
    assert ref_a != unkeyed_prefixed


def test_console_migration_016_grants_and_demo_reset_contract() -> None:
    sql = (MIGRATIONS / "016_console_api.sql").read_text(encoding="utf-8")
    assert "CREATE ROLE console_api LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS" in sql
    assert "GRANT staff TO console_api;" in sql
    assert "CREATE TABLE IF NOT EXISTS risk.cross_alert_metadata" in sql
    assert "ALTER TABLE risk.cross_alerts" not in sql
    assert "uq_policies_engaged_kill_switch_target" in sql
    assert "CREATE OR REPLACE FUNCTION core.truncate_for_demo_reset()" in sql
    reset_block = sql.split("CREATE OR REPLACE FUNCTION core.truncate_for_demo_reset()", 1)[-1]
    seeder = (MIGRATIONS.parent / "src/core/persistence/seeder.py").read_text(encoding="utf-8")
    for tbl in (
        "control.console_idempotency_keys",
        "control.kill_switch_release_requests",
        "risk.cross_alert_metadata",
        "risk.alert_occurrences",
    ):
        assert tbl in reset_block
        assert tbl in seeder


def test_console_c3_fixed_template_doc_and_migration_017_contract() -> None:
    from core.entrypoints.console_api import _render_masked_document_from_fields

    rendered = _render_masked_document_from_fields(
        {
            "document_id": "doc_01",
            "format": "xml",
            "sha256": "abc123",
            "seller_name": "Công ty Cà Phê Mẫu",
            "seller_tax_id": "0999010001",
            "symbol": "1C26TEV",
            "invoice_number": "0000501",
            "issued_on": "2026-11-25",
            "total_vnd": 15000000,
            "status": "paid",
            "severity": "green",
            "reason_codes": ["OK"],
            "seller_phone_masked": "***3456",
        },
        ticket_id="CS-20261126-0001",
    )
    assert "0999010001" in rendered
    assert "Tài khoản nhận" not in rendered  # one grant serves several chains: no approval-specific payee
    assert "***3456" in rendered
    assert "<HDon>" not in rendered  # fixed template, never raw XML

    sql = (MIGRATIONS / "017_console_c3.sql").read_text(encoding="utf-8")
    assert "SECURITY DEFINER" in sql
    assert "risk.lookup_evidence_chain" in sql
    assert "risk.lookup_evidence_document" in sql
    assert "CREATE OR REPLACE FUNCTION risk._mask_pii_text" not in sql
    assert "DROP FUNCTION IF EXISTS risk._mask_pii_text(TEXT)" in sql
    assert "GRANT EXECUTE ON FUNCTION risk.lookup_evidence_chain(TEXT, TEXT, TEXT, TEXT, TEXT) TO console_api, migrator" in sql
    assert "GRANT EXECUTE ON FUNCTION risk.lookup_evidence_document(TEXT, TEXT, TEXT) TO console_api, migrator" in sql
    assert "REVOKE ALL ON FUNCTION risk.lookup_evidence_chain(TEXT, TEXT, TEXT, TEXT, TEXT) FROM PUBLIC, staff" in sql
    assert "REVOKE ALL ON FUNCTION risk.lookup_evidence_document(TEXT, TEXT, TEXT) FROM PUBLIC, staff" in sql
    assert "raw_bytes" not in sql.split("CREATE OR REPLACE FUNCTION risk.lookup_evidence_document", 1)[-1].split("LANGUAGE plpgsql", 1)[0]
    assert "'withdrawn'" in sql
    assert "('ok', 'refused', 'not_found', 'ambiguous', 'error')" in sql
    assert "REVOKE INSERT, UPDATE ON core.payment_intent_links FROM merchant" in sql
    assert "GRANT SELECT ON core.invoices TO staff" not in sql
    reset_block = sql.split("CREATE OR REPLACE FUNCTION core.truncate_for_demo_reset()", 1)[-1]
    seeder = (MIGRATIONS.parent / "src/core/persistence/seeder.py").read_text(encoding="utf-8")
    assert "risk.evidence_document_grants" in reset_block
    assert "risk.evidence_document_grants" in seeder


def test_console_c3_http_clients_compose_default_urls_with_mock_transport() -> None:
    import httpx
    from core.entrypoints.console_api import HttpConsoleGateClient, HttpSimoChecker

    seen: list[tuple[str, str, str | None]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), request.headers.get("X-Service-Key", ""), request.headers.get("X-Ticket-Id")))
        if "/simo/indicators:check" in str(request.url):
            return httpx.Response(200, json={"listed": True, "list_ref": "SIMO-2026-1"})
        return httpx.Response(200, json={"payment_intent_id": "pi_01", "status": "settled"})

    transport = httpx.MockTransport(_handler)
    simo = HttpSimoChecker("http://sim-world:8200/sim", "sim-key-1", transport=transport)
    gate = HttpConsoleGateClient("http://gate:8100/gate", "gate-key-1", transport=transport)

    res_simo = simo.check_indicator(kind="account_hash", value_hash="a" * 64)
    assert res_simo["listed"] is True
    res_gate = gate.get_intent(payment_intent_id="pi_01", ticket_id="CS-20261126-0001")
    assert res_gate is not None and res_gate["status"] == "settled"

    assert seen[0] == (
        f"http://sim-world:8200/sim/simo/indicators:check?kind=account_hash&value_hash={'a' * 64}",
        "sim-key-1",
        None,
    )
    assert seen[1] == (
        "http://gate:8100/gate/intents/pi_01",
        "gate-key-1",
        "CS-20261126-0001",
    )


def test_console_c3_evidence_ticket_guard_and_hard_block_simo_check_http() -> None:
    now = datetime(2026, 11, 26, 10, 0, tzinfo=VN_TZ)
    state: dict[str, Any] = {
        "idempotency": {},
        "staff_users": {
            "stf_op": {"staff_id": "stf_op", "name": "Vận hành"},
            "stf_rl": {"staff_id": "stf_rl", "name": "Kiểm soát"},
        },
        "staff_roles": {
            "stf_op": ["risk_analyst", "support_agent", "platform_admin"],
            "stf_rl": ["risk_lead"],
        },
        "alerts": {},
        "kill_switches": {},
        "release_requests": {},
        "indicators": {
            "ind_unlisted": {
                "indicator_id": "ind_unlisted",
                "kind": "account_hash",
                "value_hash": "a" * 64,
            }
        },
        "access_log": [],
    }
    priv = Ed25519PrivateKey.generate()
    raw_pub = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    x_b64 = base64.urlsafe_b64encode(raw_pub).rstrip(b"=").decode("ascii")
    verifier = StaticJwksVerifier({"keys": [{"kty": "OKP", "crv": "Ed25519", "kid": "k1", "x": x_b64}]})

    class _FakeSimo:
        def check_indicator(self, *, kind: str, value_hash: str) -> dict[str, Any]:
            return {"listed": False, "kind": kind, "value_hash": value_hash}

    app = create_console_app(
        CoreSettings(database_url="postgresql://unused"),
        db=_FakeDb(state),  # type: ignore[arg-type]
        jwks_verifier=verifier,
        session_keys=Ed25519KeyManager(),
        clock=FixedClock(now),
        simo_checker=_FakeSimo(),
    )
    client = TestClient(app)

    def _headers(staff_id: str) -> dict[str, str]:
        ts = int(time.time())
        sso = jwt.encode(
            {"iss": "sim-world", "aud": "paymatch-console", "sub": staff_id, "token_use": "sso_token", "iat": ts, "exp": ts + 300},
            priv,
            algorithm="EdDSA",
            headers={"kid": "k1"},
        )
        r = client.post("/console/auth/session", json={"sso_token": sso})
        assert r.status_code == 200
        return {"Authorization": f"Bearer {r.json()['staff_jwt']}"}

    op_h = _headers("stf_op")

    # Missing X-Ticket-Id -> 403 TICKET_REQUIRED & access_log written with outcome='refused'
    r_no_ticket = client.get("/console/evidence?payment_intent_id=pi_123", headers=op_h)
    assert r_no_ticket.status_code == 403
    assert r_no_ticket.json()["code"] == "TICKET_REQUIRED"
    assert len(state["access_log"]) == 1
    assert state["access_log"][0]["outcome"] == "refused"
    assert state["access_log"][0]["ticket_id"] == "[MISSING_TICKET]"

    # Invalid ticket format -> 403 TICKET_REQUIRED & no raw free text stored in access_log
    r_bad_ticket = client.get(
        "/console/evidence?payment_intent_id=pi_123%20DROP",
        headers={**op_h, "X-Ticket-Id": "FREE TEXT TICKET-99"},
    )
    assert r_bad_ticket.status_code == 403
    assert r_bad_ticket.json()["code"] == "TICKET_REQUIRED"
    assert len(state["access_log"]) == 2
    assert state["access_log"][1]["outcome"] == "refused"
    assert state["access_log"][1]["ticket_id"] == "[INVALID_TICKET]"
    assert state["access_log"][1]["resource_id"] == "invalid_ref"

    # Zero or two lookup keys -> 400 VALIDATION_FAILED & access_log written with outcome='refused'
    r_two_keys = client.get(
        "/console/evidence?payment_intent_id=pi_123&rail_txn_id=MOMO1",
        headers={**op_h, "X-Ticket-Id": "CS-20261127-0001"},
    )
    assert r_two_keys.status_code == 400
    assert r_two_keys.json()["code"] == "VALIDATION_FAILED"
    assert state["access_log"][-1]["outcome"] == "refused"

    # Pasted digit string (phone/CCCD) in lookup key -> refused & NOT stored in access_log
    r_digits = client.get(
        "/console/evidence?rail_txn_id=0909888777",
        headers={**op_h, "X-Ticket-Id": "CS-20261127-0001"},
    )
    assert r_digits.status_code == 400
    assert state["access_log"][-1]["outcome"] == "refused"
    assert state["access_log"][-1]["resource_id"] == "invalid_ref"

    # propose_hard_block for indicator not on official SIMO list -> 422 NOT_ON_OFFICIAL_LIST
    r_hb = client.post(
        "/console/cases/cas_1/actions",
        headers={**op_h, "Idempotency-Key": "hb-unlisted"},
        json={
            "type": "propose_hard_block",
            "payload": {"indicator_ids": ["ind_unlisted"], "list_ref": "SIMO-2026-01"},
        },
    )
    assert r_hb.status_code == 422
    body = r_hb.json()
    assert body["code"] == "VALIDATION_FAILED"
    assert any(e["code"] == "NOT_ON_OFFICIAL_LIST" for e in body.get("errors", []))

    # Non-RL (operator) cannot approve case action -> 403 FORBIDDEN
    r_app = client.post(
        "/console/case-actions/cac_1:approve",
        headers={**op_h, "Idempotency-Key": "app-forbid"},
    )
    assert r_app.status_code == 403
