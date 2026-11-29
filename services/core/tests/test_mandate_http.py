"""Mandate routes through real HTTP/auth/schema code; only PostgreSQL is faked."""

import asyncio
from contextlib import contextmanager, suppress
from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from paymatch_contracts import AutoPaySuspension, Mandate, PlatformLimits

from core.entrypoints.merchant_api import create_merchant_app
from core.shared.clock import FixedClock
from core.shared.config import CoreSettings
from core.shared.hashing import action_hash, sha256_jcs
from core.shared.ids import new_id
from core.shared.jwt_tokens import Ed25519KeyManager, StaticJwksVerifier
from test_merchant_api import FakeIdentityProvider, _mandate_payload


class MemoryDatabase:
    def __init__(self):
        self.tenant = new_id("ten")
        self.vendor = new_id("ven")
        self.now = datetime.now(timezone.utc)
        self.policy = {"value": {"auto_pay_per_invoice_vnd": 30000000,
                                 "auto_pay_per_day_vnd": 50000000}, "updated_at": self.now}
        self.mandates = []
        self.suspensions = [{
            "suspension_id": new_id("sus"), "tenant_id": self.tenant, "vendor_id": self.vendor,
            "reason_codes": ["HIDDEN_INSTRUCTION"], "source_invoice_id": new_id("inv"),
            "suspended_at": self.now, "lifted_at": None, "lifted_by": None,
        }]
        self.idempotency = {}
        self.proofs = set()
        self.verification = {
            "verification_id": new_id("vvf"), "tenant_id": self.tenant, "target_status": "verified",
            "proposed_account": {"bank_code": "VCB", "account_number": "123456789", "account_name": "Supplier"},
            "callback": {"result": "confirmed"},
        }

    @contextmanager
    def connect(self, *, role, tenant_id):
        assert role == "merchant"
        self.scope = tenant_id
        snapshot = deepcopy((self.mandates, self.suspensions, self.idempotency, self.proofs))
        try:
            yield self
        except Exception:
            self.mandates, self.suspensions, self.idempotency, self.proofs = snapshot
            raise

    def execute(self, sql, params=()):
        sql = " ".join(sql.split())
        rows = []
        if sql.startswith("SELECT pg_advisory_xact_lock"):
            pass
        elif "FROM control.policies" in sql:
            rows = [self.policy] if self.policy else []
        elif "FROM core.vendor_verifications" in sql:
            assert params[0] == self.scope
            if params == (self.verification["tenant_id"], self.verification["verification_id"]):
                rows = [self.verification]
        elif sql.startswith("SELECT") and "FROM core.mandates" in sql:
            assert params == (self.scope,)
            rows = sorted((r for r in self.mandates if r["tenant_id"] == self.scope),
                          key=lambda r: r["version"], reverse=True)
            if "LIMIT 1" in sql:
                rows = rows[:1]
        elif sql.startswith("INSERT INTO core.mandates"):
            fields = ("mandate_id", "tenant_id", "version", "mode", "limits", "auto_pay_vendor_ids",
                      "channel_rules", "bulk_approvable", "auto_pay_window", "signed", "created_at")
            self.mandates.append(dict(zip(fields, (getattr(p, "obj", p) for p in params))))
        elif sql.startswith("SELECT") and "FROM core.auto_pay_suspensions" in sql:
            assert params[0] == self.scope
            rows = [r for r in self.suspensions if r["tenant_id"] == self.scope and r["lifted_at"] is None
                    and (len(params) == 1 or r["vendor_id"] == params[1])]
            rows.sort(key=lambda r: (r["suspended_at"], r["suspension_id"]), reverse=True)
        elif sql.startswith("UPDATE core.auto_pay_suspensions"):
            now, user, tenant, vendor = params
            assert tenant == self.scope
            for row in self.suspensions:
                if row["tenant_id"] == tenant and row["vendor_id"] == vendor and row["lifted_at"] is None:
                    row.update(lifted_at=now, lifted_by=user)
                    rows.append(row)
        elif sql.startswith("SELECT") and "FROM core.idempotency_keys" in sql:
            rows = [self.idempotency[params]] if params in self.idempotency else []
        elif sql.startswith("INSERT INTO core.idempotency_keys"):
            self.idempotency[params[:4]] = dict(zip(
                ("request_hash", "status_code", "response_body", "created_at"),
                (getattr(p, "obj", p) for p in params[4:]),
            ))
        elif sql.startswith("INSERT INTO core.used_auth_proofs"):
            if params[0] not in self.proofs:
                self.proofs.add(params[0])
                rows = [{"jti": params[0]}]
        else:
            raise AssertionError(f"Unexpected SQL: {sql}")
        return SimpleNamespace(fetchone=lambda: rows[0] if rows else None, fetchall=lambda: deepcopy(rows))


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def mandate_http(anyio_backend):
    db = MemoryDatabase()
    identity = FakeIdentityProvider()
    keys = Ed25519KeyManager()
    user = new_id("usr")
    app = create_merchant_app(CoreSettings(), db=db, session_keys=keys, clock=FixedClock(db.now),
                              jwks_verifier=StaticJwksVerifier(identity.jwks()))

    def headers(role="owner", tenant=None):
        token = keys.sign({"iss": "core", "aud": "merchant-api", "sub": user,
                           "tenant_id": tenant or db.tenant, "role": role,
                           "exp": int(db.now.timestamp()) + 3600})
        return {"Authorization": "Bearer " + token, "Idempotency-Key": new_id("key")}

    async def tick():
        while True:
            await asyncio.sleep(0.01)

    ticker = asyncio.create_task(tick())
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield SimpleNamespace(client=client, db=db, headers=headers,
                                  proof=lambda ah: identity.issue_auth_proof(user, ah), user=user)
    finally:
        ticker.cancel()
        with suppress(asyncio.CancelledError):
            await ticker


async def preview(h, action, resource, payload):
    response = await h.client.post("/m/step-up-previews", headers=h.headers(), json={
        "action": action, "resource_id": resource, "payload": payload,
    })
    assert response.status_code == 200, response.text
    assert response.json()["action_hash"] == action_hash(action, resource, sha256_jcs(payload))
    return h.proof(response.json()["action_hash"])


@pytest.mark.anyio
async def test_mandate_success_reads_versions_replay_and_idempotency(mandate_http):
    h = mandate_http
    limits = await h.client.get("/m/platform-limits", headers=h.headers("accountant"))
    assert limits.status_code == 200
    PlatformLimits.model_validate(limits.json())
    payload = _mandate_payload()
    payload["auto_pay_vendor_ids"] = [h.db.vendor]
    for version in (1, 2):
        proof = await preview(h, "sign_mandate", h.db.tenant, payload)
        body = {**payload, "auth_proof": proof}
        headers = h.headers()
        response = await h.client.post("/m/mandates", headers=headers, json=body)
        assert response.status_code == 201, response.text
        model = Mandate.model_validate(response.json())
        assert model.version == version
        assert model.signed.by_user_id == h.user
        assert (await h.client.post("/m/mandates", headers=headers, json=body)).json() == response.json()
        reused = await h.client.post("/m/mandates", headers=headers, json={**body, "mode": "ask_first"})
        assert (reused.status_code, reused.json()["code"]) == (409, "IDEMPOTENCY_KEY_REUSED")
        replay = await h.client.post("/m/mandates", headers=h.headers(), json=body)
        assert (replay.status_code, replay.json()["code"]) == (403, "STEP_UP_INVALID")
        current = await h.client.get("/m/mandate", headers=h.headers("accountant"))
        assert current.json() == response.json()
    history = await h.client.get("/m/mandates", headers=h.headers())
    assert [row["version"] for row in history.json()] == [2, 1]


@pytest.mark.anyio
async def test_suspension_success_reads_lift_and_idempotency(mandate_http):
    h = mandate_http
    # Multiple active QT-03 rows are all lifted; extra DB fields never leak.
    h.db.suspensions.append({**h.db.suspensions[0], "suspension_id": new_id("sus")})
    listed = await h.client.get("/m/auto-pay-suspensions", headers=h.headers("accountant"))
    assert listed.status_code == 200, listed.text
    assert len(listed.json()) == 2
    for row in listed.json():
        AutoPaySuspension.model_validate(row)
    proof = await preview(h, "lift_auto_pay_suspension", h.db.vendor, {})
    path = f"/m/auto-pay-suspensions/{h.db.vendor}:lift"
    headers = h.headers()
    response = await h.client.post(path, headers=headers, json={"auth_proof": proof})
    assert response.status_code == 200, response.text
    lifted = AutoPaySuspension.model_validate(response.json())
    assert lifted.lifted_by == h.user and lifted.lifted_at == h.db.now
    assert (await h.client.post(path, headers=headers, json={"auth_proof": proof})).json() == response.json()
    conflict = await h.client.post(path, headers=headers, json={"auth_proof": "changed"})
    assert (conflict.status_code, conflict.json()["code"]) == (409, "IDEMPOTENCY_KEY_REUSED")
    assert (await h.client.get("/m/auto-pay-suspensions", headers=h.headers())).json() == []
    assert (await h.client.post(path, headers=h.headers(), json={"auth_proof": proof})).status_code == 404


@pytest.mark.anyio
@pytest.mark.parametrize("case,expected", [
    ("invoice_ceiling", (422, "MANDATE_ABOVE_PLATFORM_CEILING")),
    ("day_ceiling", (422, "MANDATE_ABOVE_PLATFORM_CEILING")),
    ("red_code", (422, "VALIDATION_FAILED")),
    ("changed_payload", (403, "STEP_UP_INVALID")),
    ("bad_proof", (403, "STEP_UP_INVALID")),
    ("missing_policy", (503, "UPSTREAM_UNAVAILABLE")),
    ("missing_key", (400, "VALIDATION_FAILED")),
    ("bad_body", (400, "VALIDATION_FAILED")),
])
async def test_sign_errors(mandate_http, case, expected):
    h = mandate_http
    payload = _mandate_payload()
    proof = await preview(h, "sign_mandate", h.db.tenant, payload)
    headers = h.headers()
    if case == "invoice_ceiling":
        payload["limits"]["per_invoice_vnd"] = 30000001
    elif case == "day_ceiling":
        payload["limits"]["per_day_vnd"] = 50000001
    elif case == "red_code":
        payload["bulk_approvable"] = [{"reason_codes": ["HIDDEN_INSTRUCTION"], "max_amount_vnd": 1}]
    elif case == "changed_payload":
        payload["mode"] = "ask_first"
    elif case == "bad_proof":
        proof = "invalid"
    elif case == "missing_policy":
        h.db.policy = None
    elif case == "missing_key":
        headers.pop("Idempotency-Key")
    elif case == "bad_body":
        payload["auto_pay_vendor_ids"] = ["invalid"]
    response = await h.client.post("/m/mandates", headers=headers, json={**payload, "auth_proof": proof})
    assert (response.status_code, response.json()["code"]) == expected
    assert h.db.mandates == [] and h.db.proofs == set()


@pytest.mark.anyio
@pytest.mark.parametrize("action,payload", [
    ("sign_mandate", {}),
    ("sign_mandate", {**_mandate_payload(), "limits": {"per_invoice_vnd": 30000001, "per_day_vnd": 1}}),
    ("sign_mandate", {**_mandate_payload(), "bulk_approvable": [{"reason_codes": ["HIDDEN_INSTRUCTION"], "max_amount_vnd": 1}]}),
    ("sign_mandate", {**_mandate_payload(), "unexpected": True}),
    ("lift_auto_pay_suspension", {"evidence_note": "unexpected"}),
    ("lift_auto_pay_suspension", _mandate_payload()),
    ("approve_vendor_verification", _mandate_payload()),
])
async def test_preview_rejects_wrong_union_payload(mandate_http, action, payload):
    h = mandate_http
    response = await h.client.post("/m/step-up-previews", headers=h.headers(), json={
        "action": action, "resource_id": h.db.tenant if action == "sign_mandate" else h.db.vendor,
        "payload": payload,
    })
    assert (response.status_code, response.json()["code"]) == (400, "VALIDATION_FAILED")
    assert not h.db.proofs and not h.db.mandates


@pytest.mark.anyio
async def test_missing_resources_policy_and_lift_validation(mandate_http):
    h = mandate_http
    current = await h.client.get("/m/mandate", headers=h.headers())
    assert (current.status_code, current.json()["code"]) == (404, "NOT_FOUND")
    assert (await h.client.get("/m/mandates", headers=h.headers())).json() == []
    for action, resource in (("sign_mandate", new_id("ten")), ("lift_auto_pay_suspension", new_id("ven"))):
        response = await h.client.post("/m/step-up-previews", headers=h.headers(), json={
            "action": action, "resource_id": resource, "payload": _mandate_payload() if action == "sign_mandate" else {},
        })
        assert (response.status_code, response.json()["code"]) == (404, "NOT_FOUND")
    for vendor, body, key, expected in (
        (new_id("ven"), {"auth_proof": "invalid"}, True, (404, "NOT_FOUND")),
        (h.db.vendor, {"auth_proof": "invalid"}, True, (403, "STEP_UP_INVALID")),
        ("invalid", {"auth_proof": "invalid"}, True, (400, "VALIDATION_FAILED")),
        (h.db.vendor, {}, True, (400, "VALIDATION_FAILED")),
        (h.db.vendor, {"auth_proof": "invalid", "extra": True}, True, (400, "VALIDATION_FAILED")),
        (h.db.vendor, {"auth_proof": "invalid"}, False, (400, "VALIDATION_FAILED")),
    ):
        headers = h.headers()
        if not key:
            headers.pop("Idempotency-Key")
        response = await h.client.post(f"/m/auto-pay-suspensions/{vendor}:lift", headers=headers, json=body)
        assert (response.status_code, response.json()["code"]) == expected
    h.db.policy = None
    response = await h.client.get("/m/platform-limits", headers=h.headers())
    assert (response.status_code, response.json()["code"]) == (503, "UPSTREAM_UNAVAILABLE")
    response = await h.client.post("/m/step-up-previews", headers=h.headers(), json={
        "action": "sign_mandate", "resource_id": h.db.tenant, "payload": _mandate_payload(),
    })
    assert (response.status_code, response.json()["code"]) == (503, "UPSTREAM_UNAVAILABLE")


ROUTES = [("GET", "/m/platform-limits"), ("GET", "/m/mandate"), ("GET", "/m/mandates"),
          ("POST", "/m/mandates"), ("GET", "/m/auto-pay-suspensions"),
          ("POST", "/m/auto-pay-suspensions/{vendor}:lift"), ("POST", "/m/step-up-previews")]


@pytest.mark.anyio
@pytest.mark.parametrize("method,path", ROUTES)
async def test_routes_enforce_auth_roles_and_tenant_scope(mandate_http, method, path):
    h = mandate_http
    path = path.format(vendor=h.db.vendor)
    body = {"auth_proof": "invalid"}
    if path == "/m/mandates":
        body.update(_mandate_payload())
    elif path == "/m/step-up-previews":
        body = {"action": "lift_auto_pay_suspension", "resource_id": h.db.vendor, "payload": {}}
    kwargs = {"json": body} if method == "POST" else {}
    response = await h.client.request(method, path, **kwargs)
    assert (response.status_code, response.json()["code"]) == (401, "UNAUTHENTICATED")
    response = await h.client.request(method, path, headers=h.headers("store_manager"), **kwargs)
    assert (response.status_code, response.json()["code"]) == (403, "ROLE_NOT_ALLOWED")
    if method == "POST" or path == "/m/mandates":
        response = await h.client.request(method, path, headers=h.headers("accountant"), **kwargs)
        assert (response.status_code, response.json()["code"]) == (403, "ROLE_NOT_ALLOWED")
    # Other tenant can never read or lift this tenant's suspension/mandates.
    if (method == "GET" and path in ("/m/mandate", "/m/mandates", "/m/auto-pay-suspensions")) or (method == "POST" and path != "/m/mandates"):
        response = await h.client.request(method, path, headers=h.headers(tenant=new_id("ten")), **kwargs)
        if method == "POST" or path == "/m/mandate":
            assert (response.status_code, response.json()["code"]) == (404, "NOT_FOUND")
        else:
            assert response.json() == []


@pytest.mark.anyio
@pytest.mark.parametrize("payload", [{}, {"evidence_note": None}, {"evidence_note": "Callback evidence"}])
async def test_existing_verification_preview_union_still_hashes_db_payload(mandate_http, payload):
    h = mandate_http
    resource = h.db.verification["verification_id"]
    response = await h.client.post("/m/step-up-previews", headers=h.headers(), json={
        "action": "approve_vendor_verification", "resource_id": resource, "payload": payload,
    })
    assert response.status_code == 200, response.text
    expected_payload = {key: h.db.verification[key] for key in ("target_status", "proposed_account")}
    expected_payload.update(callback_result="confirmed", evidence_note=payload.get("evidence_note"))
    assert response.json()["action_hash"] == action_hash(
        "approve_vendor_verification", resource, sha256_jcs(expected_payload),
    )
    missing = await h.client.post("/m/step-up-previews", headers=h.headers(), json={
        "action": "approve_vendor_verification", "resource_id": new_id("vvf"), "payload": payload,
    })
    assert (missing.status_code, missing.json()["code"]) == (404, "NOT_FOUND")
    assert not h.db.proofs and not h.db.mandates and not h.db.idempotency


@pytest.mark.anyio
async def test_suspension_timestamps_are_utc_z(mandate_http):
    from datetime import timedelta
    h = mandate_http
    h.db.suspensions[0]['suspended_at'] = h.db.now.astimezone(timezone(timedelta(hours=7)))
    listed = await h.client.get('/m/auto-pay-suspensions', headers=h.headers())
    assert listed.json()[0]['suspended_at'].endswith('Z')
    proof = await preview(h, 'lift_auto_pay_suspension', h.db.vendor, {})
    lifted = await h.client.post(f'/m/auto-pay-suspensions/{h.db.vendor}:lift',
                                 headers=h.headers(), json={'auth_proof': proof})
    assert lifted.status_code == 200
    assert lifted.json()['suspended_at'].endswith('Z')
    assert lifted.json()['lifted_at'].endswith('Z')
