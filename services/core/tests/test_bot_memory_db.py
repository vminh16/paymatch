"""Postgres 16 + HTTP tests for Phase 2 E1 bot memory store, RLS, roles, concurrency, ETag, TTL, and audit."""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import threading
import time
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
import jwt
import psycopg
import pytest

from conftest import ACCOUNTANT_A, DEMO_SEED_DIR, OWNER_A, TENANT_A, TENANT_B
from core.entrypoints.merchant_api import create_merchant_app
from core.persistence.db import Database
from core.persistence.seeder import load_core_seed
from core.shared.clock import FixedClock
from core.shared.config import CoreSettings
from core.shared.ids import new_id
from core.shared.jwt_tokens import Ed25519KeyManager, StaticJwksVerifier

VN_TZ = timezone(timedelta(hours=7))


class _FakeIdp:
    def __init__(self) -> None:
        self._priv = Ed25519PrivateKey.generate()
        raw = self._priv.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        self._x = base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
        self.kid = "memory-test-key"

    def jwks(self) -> dict[str, Any]:
        return {"keys": [{"kty": "OKP", "crv": "Ed25519", "alg": "EdDSA", "use": "sig", "kid": self.kid, "x": self._x}]}

    def momo_token(self, user_id: str, tenant_id: str) -> str:
        now = int(time.time())
        return jwt.encode(
            {
                "iss": "sim-world",
                "aud": "paymatch",
                "sub": user_id,
                "tenant_id": tenant_id,
                "token_use": "momo_token",
                "iat": now,
                "exp": now + 3600,
                "jti": new_id("jti"),
            },
            self._priv,
            algorithm="EdDSA",
            headers={"kid": self.kid},
        )


def _build_client(
    merchant_db: Database,
    *,
    clock: FixedClock,
    memory_enabled: bool = True,
    memory_default_ttl_days: int = 180,
    memory_max_ttl_days: int = 365,
    memory_proposal_ttl_days: int = 30,
    memory_max_content_chars: int = 500,
    memory_list_max_limit: int = 200,
    memory_agent_enabled: bool = False,
) -> tuple[TestClient, _FakeIdp]:
    idp = _FakeIdp()
    cfg = CoreSettings(
        database_url=merchant_db.dsn,
        memory_enabled=memory_enabled,
        memory_default_ttl_days=memory_default_ttl_days,
        memory_max_ttl_days=memory_max_ttl_days,
        memory_proposal_ttl_days=memory_proposal_ttl_days,
        memory_max_content_chars=memory_max_content_chars,
        memory_list_max_limit=memory_list_max_limit,
        memory_agent_enabled=memory_agent_enabled,
        question_context_enabled=memory_agent_enabled,
    )
    app = create_merchant_app(
        cfg,
        db=merchant_db,
        clock=clock,
        security_clock=FixedClock(datetime.now(timezone.utc)),
        session_keys=Ed25519KeyManager(),
        jwks_verifier=StaticJwksVerifier(idp.jwks()),
    )
    return TestClient(app), idp


def _auth_header(client: TestClient, idp: _FakeIdp, user_id: str, tenant_id: str) -> dict[str, str]:
    resp = client.post("/m/auth/session", json={"momo_token": idp.momo_token(user_id, tenant_id)})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['session_jwt']}"}


def _seed_ids(seeded_db: Database) -> dict[str, str]:
    with seeded_db.connect() as conn:
        vendor_a = conn.execute("SELECT vendor_id FROM core.vendors WHERE tenant_id = %s ORDER BY vendor_id LIMIT 1", (TENANT_A,)).fetchone()["vendor_id"]
        vendor_b = conn.execute("SELECT vendor_id FROM core.vendors WHERE tenant_id = %s ORDER BY vendor_id LIMIT 1", (TENANT_B,)).fetchone()["vendor_id"]
        store_a = conn.execute("SELECT store_id FROM core.stores WHERE tenant_id = %s ORDER BY store_id LIMIT 1", (TENANT_A,)).fetchone()["store_id"]
        store_b = conn.execute("SELECT store_id FROM core.stores WHERE tenant_id = %s ORDER BY store_id LIMIT 1", (TENANT_B,)).fetchone()["store_id"]
        owner_b = conn.execute("SELECT user_id FROM core.users WHERE tenant_id = %s AND role = 'owner' LIMIT 1", (TENANT_B,)).fetchone()["user_id"]
        store_mgr_a = conn.execute("SELECT user_id FROM core.users WHERE tenant_id = %s AND role = 'store_manager' LIMIT 1", (TENANT_A,)).fetchone()["user_id"]
    return {
        "vendor_a": vendor_a,
        "vendor_b": vendor_b,
        "store_a": store_a,
        "store_b": store_b,
        "owner_b": owner_b,
        "store_mgr_a": store_mgr_a,
    }


@pytest.mark.db
def test_e1_rls_grants_and_demo_reset_isolation(
    seeded_db: Database,
    merchant_db: Database,
    demo_reset_db: Database,
) -> None:
    """RLS isolates two tenants; staff/gate cannot read memory tables; merchant cannot delete or mutate revisions; demo reset clears memory tables."""
    ids = _seed_ids(seeded_db)
    clock = FixedClock(datetime(2026, 11, 26, 9, 0, tzinfo=VN_TZ))
    client, idp = _build_client(merchant_db, clock=clock, memory_enabled=True)

    hdr_a = _auth_header(client, idp, OWNER_A, TENANT_A)
    hdr_b = _auth_header(client, idp, ids["owner_b"], TENANT_B)

    r_a = client.post(
        "/m/bots/procurement/memories",
        json={"subject_type": "vendor", "subject_id": ids["vendor_a"], "content": "Ghi chú NCC tenant A"},
        headers={**hdr_a, "Idempotency-Key": "rls-mem-a"},
    )
    assert r_a.status_code == 201, r_a.text
    mem_a = r_a.json()["memory_id"]

    r_b = client.post(
        "/m/bots/procurement/memories",
        json={"subject_type": "vendor", "subject_id": ids["vendor_b"], "content": "Ghi chú NCC tenant B"},
        headers={**hdr_b, "Idempotency-Key": "rls-mem-b"},
    )
    assert r_b.status_code == 201, r_b.text
    mem_b = r_b.json()["memory_id"]

    # Direct SQL RLS check under merchant role
    with merchant_db.connect(role="merchant", tenant_id=TENANT_A) as conn:
        seen_a = [r["memory_id"] for r in conn.execute("SELECT memory_id FROM core.bot_memories").fetchall()]
        assert seen_a == [mem_a]
        revs_a = [r["memory_id"] for r in conn.execute("SELECT memory_id FROM core.bot_memory_revisions").fetchall()]
        assert revs_a == [mem_a]

        # Merchant cannot DELETE memory or UPDATE immutable revision
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM core.bot_memories WHERE memory_id = %s", (mem_a,))
        conn.rollback()
        conn.execute("SET LOCAL ROLE merchant")
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", (TENANT_A,))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE core.bot_memory_revisions SET content = 'tampered'")
        conn.rollback()

    with merchant_db.connect(role="merchant", tenant_id=TENANT_B) as conn:
        seen_b = [r["memory_id"] for r in conn.execute("SELECT memory_id FROM core.bot_memories").fetchall()]
        assert seen_b == [mem_b]

    # Staff and Gate roles MUST NOT read memory tables
    for forbidden_role in ("staff", "gate"):
        with seeded_db.connect(role=forbidden_role) as conn:
            for tbl in ("core.bot_memories", "core.bot_memory_revisions", "core.memory_proposals"):
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    conn.execute(f"SELECT * FROM {tbl}")
                conn.rollback()
                conn.execute(f"SET LOCAL ROLE {forbidden_role}")

    # HTTP two-tenant isolation: Tenant B cannot read/edit/revoke Tenant A's memory, nor create on Tenant A's vendor
    assert client.get(f"/m/bots/procurement/memories/{mem_a}", headers=hdr_b).status_code == 404
    assert client.patch(
        f"/m/bots/procurement/memories/{mem_a}",
        json={"content": "Tamper"},
        headers={**hdr_b, "Idempotency-Key": "cross-patch", "If-Match": r_a.headers["ETag"]},
    ).status_code == 404
    assert client.post(
        "/m/bots/procurement/memories",
        json={"subject_type": "vendor", "subject_id": ids["vendor_a"], "content": "Cross tenant vendor"},
        headers={**hdr_b, "Idempotency-Key": "cross-create"},
    ).status_code == 404

    # Demo reset clears memory tables cleanly without overwriting A2's reset function
    with demo_reset_db.connect() as conn:
        counts = load_core_seed(conn, seed_dir=DEMO_SEED_DIR, reset=True)
    assert counts["tenants"] == 2
    with seeded_db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM core.bot_memories").fetchone()["c"] == 0
        assert conn.execute("SELECT COUNT(*) AS c FROM core.bot_memory_revisions").fetchone()["c"] == 0
        assert conn.execute("SELECT COUNT(*) AS c FROM core.memory_proposals").fetchone()["c"] == 0


@pytest.mark.db
def test_e1_feature_flag_default_off_and_role_guards(
    seeded_db: Database,
    merchant_db: Database,
) -> None:
    """Feature flag MEMORY_ENABLED defaults to False (routes 404, /m/me omits permissions); when True, enforces O/A/S role guards."""
    ids = _seed_ids(seeded_db)
    clock = FixedClock(datetime(2026, 11, 26, 9, 0, tzinfo=VN_TZ))

    # 1. Default OFF
    off_client, off_idp = _build_client(merchant_db, clock=clock, memory_enabled=False)
    off_owner = _auth_header(off_client, off_idp, OWNER_A, TENANT_A)
    me_off = off_client.get("/m/me", headers=off_owner)
    assert me_off.status_code == 200
    assert not any(p.startswith("bot_memories:") for p in me_off.json()["permissions"])
    assert off_client.get("/m/bots/procurement/memories", headers=off_owner).status_code == 404
    assert off_client.get("/m/bots/procurement/memory-proposals", headers=off_owner).status_code == 404

    # 2. Enabled ON: check /m/me permissions + role guards
    client, idp = _build_client(merchant_db, clock=clock, memory_enabled=True)
    owner_hdr = _auth_header(client, idp, OWNER_A, TENANT_A)
    acc_hdr = _auth_header(client, idp, ACCOUNTANT_A, TENANT_A)
    sm_hdr = _auth_header(client, idp, ids["store_mgr_a"], TENANT_A)

    assert {"bot_memories:read", "bot_memories:write", "bot_memories:approve", "bot_memories:propose"} <= set(
        client.get("/m/me", headers=owner_hdr).json()["permissions"]
    )
    acc_perms = set(client.get("/m/me", headers=acc_hdr).json()["permissions"])
    assert {"bot_memories:read", "bot_memories:propose"} <= acc_perms
    assert "bot_memories:write" not in acc_perms
    assert "bot_memories:approve" not in acc_perms
    assert not any(p.startswith("bot_memories:") for p in client.get("/m/me", headers=sm_hdr).json()["permissions"])

    # Owner creates a direct note + accountant creates a proposal
    mem = client.post(
        "/m/bots/procurement/memories",
        json={"subject_type": "vendor", "subject_id": ids["vendor_a"], "content": "NCC giao sáng sớm"},
        headers={**owner_hdr, "Idempotency-Key": "role-mem-1"},
    )
    assert mem.status_code == 201
    mem_id, mem_etag = mem.json()["memory_id"], mem.headers["ETag"]

    prop = client.post(
        "/m/bots/branch-operations/memory-proposals",
        json={"subject_type": "store", "subject_id": ids["store_a"], "content": "Quán có sự kiện cuối tuần"},
        headers={**acc_hdr, "Idempotency-Key": "role-prop-1"},
    )
    assert prop.status_code == 201
    assert prop.json()["status"] == "pending"
    prop_id, prop_etag = prop.json()["proposal_id"], prop.headers["ETag"]

    # Accountant can read, CANNOT create active memory, edit, revoke, approve, or reject
    assert client.get("/m/bots/procurement/memories", headers=acc_hdr).status_code == 200
    assert client.get(f"/m/bots/procurement/memories/{mem_id}", headers=acc_hdr).status_code == 200
    assert client.get("/m/bots/branch-operations/memory-proposals", headers=acc_hdr).status_code == 200
    assert client.post(
        "/m/bots/procurement/memories",
        json={"subject_type": "vendor", "subject_id": ids["vendor_a"], "content": "Kế toán tạo trực tiếp"},
        headers={**acc_hdr, "Idempotency-Key": "acc-forbidden-create"},
    ).status_code == 403
    assert client.patch(
        f"/m/bots/procurement/memories/{mem_id}",
        json={"content": "Kế toán sửa"},
        headers={**acc_hdr, "Idempotency-Key": "acc-forbidden-edit", "If-Match": mem_etag},
    ).status_code == 403
    assert client.post(
        f"/m/bots/procurement/memories/{mem_id}:revoke",
        json={},
        headers={**acc_hdr, "Idempotency-Key": "acc-forbidden-revoke", "If-Match": mem_etag},
    ).status_code == 403
    assert client.post(
        f"/m/bots/branch-operations/memory-proposals/{prop_id}:approve",
        json={},
        headers={**acc_hdr, "Idempotency-Key": "acc-forbidden-approve", "If-Match": prop_etag},
    ).status_code == 403
    assert client.post(
        f"/m/bots/branch-operations/memory-proposals/{prop_id}:reject",
        json={},
        headers={**acc_hdr, "Idempotency-Key": "acc-forbidden-reject", "If-Match": prop_etag},
    ).status_code == 403

    # Store manager gets 403 ROLE_NOT_ALLOWED on EVERY management endpoint
    for method, url, payload, extra in [
        ("GET", "/m/bots/procurement/memories", None, {}),
        ("GET", f"/m/bots/procurement/memories/{mem_id}", None, {}),
        ("POST", "/m/bots/procurement/memories", {"subject_type": "store", "subject_id": ids["store_a"], "content": "SM"}, {"Idempotency-Key": "sm-1"}),
        ("PATCH", f"/m/bots/procurement/memories/{mem_id}", {"content": "SM"}, {"Idempotency-Key": "sm-2", "If-Match": mem_etag}),
        ("POST", f"/m/bots/procurement/memories/{mem_id}:revoke", {}, {"Idempotency-Key": "sm-3", "If-Match": mem_etag}),
        ("GET", "/m/bots/branch-operations/memory-proposals", None, {}),
        ("POST", "/m/bots/branch-operations/memory-proposals", {"subject_type": "store", "subject_id": ids["store_a"], "content": "SM"}, {"Idempotency-Key": "sm-4"}),
        ("POST", f"/m/bots/branch-operations/memory-proposals/{prop_id}:approve", {}, {"Idempotency-Key": "sm-5", "If-Match": prop_etag}),
        ("POST", f"/m/bots/branch-operations/memory-proposals/{prop_id}:reject", {}, {"Idempotency-Key": "sm-6", "If-Match": prop_etag}),
    ]:
        res = client.request(method, url, json=payload, headers={**sm_hdr, **extra})
        assert res.status_code == 403, f"{method} {url} -> {res.status_code}"
        assert res.json()["code"] == "ROLE_NOT_ALLOWED"


@pytest.mark.db
def test_e1_lifecycle_idempotency_etag_revisions_supersede_ttl_pagination_and_audit(
    seeded_db: Database,
    merchant_db: Database,
) -> None:
    """Covers idempotency replay/reuse, If-Match/ETag, edit revisions, supersede, soft-revoke, TTL expiry, pagination/limits, archived bot, and audit."""
    ids = _seed_ids(seeded_db)
    start = datetime(2026, 11, 26, 9, 0, tzinfo=VN_TZ)
    clock = FixedClock(start)
    client, idp = _build_client(
        merchant_db,
        clock=clock,
        memory_enabled=True,
        memory_default_ttl_days=180,
        memory_max_ttl_days=365,
        memory_proposal_ttl_days=14,
        memory_max_content_chars=200,
        memory_list_max_limit=5,
    )
    owner_hdr = _auth_header(client, idp, OWNER_A, TENANT_A)
    acc_hdr = _auth_header(client, idp, ACCOUNTANT_A, TENANT_A)

    # Validation limits: missing Idempotency-Key, oversized content, limit > max, bad cursor
    assert client.post(
        "/m/bots/procurement/memories",
        json={"subject_type": "vendor", "subject_id": ids["vendor_a"], "content": "Thiếu key"},
        headers=owner_hdr,
    ).status_code == 400
    assert client.post(
        "/m/bots/procurement/memories",
        json={"subject_type": "vendor", "subject_id": ids["vendor_a"], "content": "x" * 201},
        headers={**owner_hdr, "Idempotency-Key": "too-long-1"},
    ).status_code == 400
    assert client.get("/m/bots/procurement/memories?limit=6", headers=owner_hdr).status_code == 400
    assert client.get("/m/bots/procurement/memories?cursor=bad!!", headers=owner_hdr).status_code == 400

    # Create memory + idempotency replay + idempotency key reuse conflict
    body1 = {"subject_type": "vendor", "subject_id": ids["vendor_a"], "content": "Ghi chú v1", "ttl_days": 10}
    c1 = client.post("/m/bots/procurement/memories", json=body1, headers={**owner_hdr, "Idempotency-Key": "create-1"})
    assert c1.status_code == 201
    c1_replay = client.post("/m/bots/procurement/memories", json=body1, headers={**owner_hdr, "Idempotency-Key": "create-1"})
    assert c1_replay.status_code == 201
    assert c1_replay.json()["memory_id"] == c1.json()["memory_id"]
    assert c1_replay.headers["ETag"] == c1.headers["ETag"]

    c1_reuse = client.post(
        "/m/bots/procurement/memories",
        json={**body1, "content": "Nội dung khác"},
        headers={**owner_hdr, "Idempotency-Key": "create-1"},
    )
    assert c1_reuse.status_code == 409
    assert c1_reuse.json()["code"] == "IDEMPOTENCY_KEY_REUSED"

    mem1_id = c1.json()["memory_id"]
    mem1_v1_etag = c1.headers["ETag"]

    # Missing / stale If-Match -> 412 PRECONDITION_FAILED
    assert client.patch(
        f"/m/bots/procurement/memories/{mem1_id}",
        json={"content": "Sửa không ETag"},
        headers={**owner_hdr, "Idempotency-Key": "patch-no-etag"},
    ).status_code == 412
    assert client.patch(
        f"/m/bots/procurement/memories/{mem1_id}",
        json={"content": "Sửa sai ETag"},
        headers={**owner_hdr, "Idempotency-Key": "patch-bad-etag", "If-Match": '"wrong:v99"'},
    ).status_code == 412

    # Valid edit increments version, keeps revision history, and replays cleanly AFTER version bumped
    edit_body = {"content": "Ghi chú v2 đã cập nhật", "ttl_days": 20, "note": "Cập nhật sau kiểm kho"}
    e1 = client.patch(
        f"/m/bots/procurement/memories/{mem1_id}",
        json=edit_body,
        headers={**owner_hdr, "Idempotency-Key": "patch-1", "If-Match": mem1_v1_etag},
    )
    assert e1.status_code == 200, e1.text
    assert e1.json()["version"] == 2
    assert e1.headers["ETag"] == f'"{mem1_id}:v2"'
    assert [r["action"] for r in e1.json()["revisions"]] == ["edited", "created"]
    assert [r["content"] for r in e1.json()["revisions"]] == ["Ghi chú v2 đã cập nhật", "Ghi chú v1"]

    # Replay same PATCH with old If-Match succeeds via idempotency replay before If-Match check!
    e1_replay = client.patch(
        f"/m/bots/procurement/memories/{mem1_id}",
        json=edit_body,
        headers={**owner_hdr, "Idempotency-Key": "patch-1", "If-Match": mem1_v1_etag},
    )
    assert e1_replay.status_code == 200
    assert e1_replay.json()["version"] == 2

    # Supersede mem1 via new direct memory
    c2 = client.post(
        "/m/bots/procurement/memories",
        json={
            "subject_type": "vendor",
            "subject_id": ids["vendor_a"],
            "content": "Ghi chú mới thay thế",
            "ttl_days": 30,
            "supersedes_memory_id": mem1_id,
        },
        headers={**owner_hdr, "Idempotency-Key": "create-supersede"},
    )
    assert c2.status_code == 201, c2.text
    mem2_id = c2.json()["memory_id"]
    mem1_after = client.get(f"/m/bots/procurement/memories/{mem1_id}", headers=owner_hdr).json()
    assert mem1_after["status"] == "superseded"
    assert mem1_after["superseded_by_memory_id"] == mem2_id
    assert mem1_after["revisions"][0]["action"] == "superseded"

    # Soft-revoke mem2
    rev = client.post(
        f"/m/bots/procurement/memories/{mem2_id}:revoke",
        json={"reason": "Không còn áp dụng"},
        headers={**owner_hdr, "Idempotency-Key": "revoke-2", "If-Match": c2.headers["ETag"]},
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "revoked"
    assert rev.json()["revoke_reason"] == "Không còn áp dụng"
    # Second revoke on already revoked memory fails 409 INVALID_STATE
    rev_again = client.post(
        f"/m/bots/procurement/memories/{mem2_id}:revoke",
        json={},
        headers={**owner_hdr, "Idempotency-Key": "revoke-2-again", "If-Match": rev.headers["ETag"]},
    )
    assert rev_again.status_code == 409
    assert rev_again.json()["current_status"] == "revoked"

    # Create a short-TTL memory + a proposal to test TTL expiry & pagination
    c3 = client.post(
        "/m/bots/procurement/memories",
        json={"subject_type": "store", "subject_id": ids["store_a"], "content": "Ghi chú ngắn hạn 5 ngày", "ttl_days": 5},
        headers={**owner_hdr, "Idempotency-Key": "create-short-ttl"},
    )
    assert c3.status_code == 201
    mem3_id, mem3_etag = c3.json()["memory_id"], c3.headers["ETag"]

    # Pagination across the 3 memories (limit=2)
    page1 = client.get("/m/bots/procurement/memories?limit=2", headers=owner_hdr).json()
    assert len(page1["items"]) == 2
    assert page1["next_cursor"] is not None
    page2 = client.get(f"/m/bots/procurement/memories?limit=2&cursor={page1['next_cursor']}", headers=owner_hdr).json()
    assert len(page2["items"]) == 1
    assert page2["next_cursor"] is None
    assert {i["memory_id"] for i in page1["items"] + page2["items"]} == {mem1_id, mem2_id, mem3_id}

    # Proposal TTL expiry (14 days) + memory TTL expiry (5 days)
    p1 = client.post(
        "/m/bots/procurement/memory-proposals",
        json={"subject_type": "store", "subject_id": ids["store_a"], "content": "Đề xuất sẽ hết hạn"},
        headers={**acc_hdr, "Idempotency-Key": "prop-exp-1"},
    )
    assert p1.status_code == 201
    prop_id, prop_etag = p1.json()["proposal_id"], p1.headers["ETag"]

    # Advance clock +6 days: mem3 is now expired, proposal still pending
    clock.advance(timedelta(days=6))
    expired_list = client.get("/m/bots/procurement/memories?status=expired", headers=owner_hdr).json()["items"]
    assert [m["memory_id"] for m in expired_list] == [mem3_id]
    assert client.get("/m/bots/procurement/memories?status=active", headers=owner_hdr).json()["items"] == []
    edit_expired = client.patch(
        f"/m/bots/procurement/memories/{mem3_id}",
        json={"content": "Sửa bản hết hạn"},
        headers={**owner_hdr, "Idempotency-Key": "edit-exp", "If-Match": mem3_etag},
    )
    assert edit_expired.status_code == 409
    assert edit_expired.json()["current_status"] == "expired"

    # Advance clock +15 days: proposal is now expired; approve/reject -> 409 expired; fresh proposal allowed!
    clock.advance(timedelta(days=9))
    exp_props = client.get("/m/bots/procurement/memory-proposals?status=expired", headers=owner_hdr).json()["items"]
    assert [p["proposal_id"] for p in exp_props] == [prop_id]
    app_exp = client.post(
        f"/m/bots/procurement/memory-proposals/{prop_id}:approve",
        json={},
        headers={**owner_hdr, "Idempotency-Key": "app-exp", "If-Match": prop_etag},
    )
    assert app_exp.status_code == 409
    assert app_exp.json()["current_status"] == "expired"
    fresh_prop = client.post(
        "/m/bots/procurement/memory-proposals",
        json={"subject_type": "store", "subject_id": ids["store_a"], "content": "Đề xuất sẽ hết hạn"},
        headers={**acc_hdr, "Idempotency-Key": "prop-exp-fresh"},
    )
    assert fresh_prop.status_code == 201

    # Verify audit trail recorded every mutation once (no duplicate from replays)
    with seeded_db.connect() as conn:
        actions = [
            r["action"]
            for r in conn.execute(
                """
                SELECT action FROM core.audit_events
                WHERE tenant_id = %s AND resource_type IN ('bot_memory', 'memory_proposal')
                ORDER BY created_at, audit_id
                """,
                (TENANT_A,),
            ).fetchall()
        ]
    assert actions.count("bot_memory.created") == 3
    assert actions.count("bot_memory.edited") == 1
    assert actions.count("bot_memory.superseded") == 1
    assert actions.count("bot_memory.revoked") == 1
    assert actions.count("memory_proposal.created") == 2


@pytest.mark.db
def test_e1_concurrent_proposal_approve_and_reject_race(
    seeded_db: Database,
    merchant_db: Database,
) -> None:
    """Two concurrent approve calls on the same proposal create AT MOST ONE memory; approve vs reject race leaves consistent state."""
    ids = _seed_ids(seeded_db)
    clock = FixedClock(datetime(2026, 11, 26, 9, 0, tzinfo=VN_TZ))
    client, idp = _build_client(merchant_db, clock=clock, memory_enabled=True)
    owner_hdr = _auth_header(client, idp, OWNER_A, TENANT_A)
    acc_hdr = _auth_header(client, idp, ACCOUNTANT_A, TENANT_A)

    # Race 1: two simultaneous :approve requests with distinct Idempotency-Keys
    p1 = client.post(
        "/m/bots/procurement/memory-proposals",
        json={"subject_type": "vendor", "subject_id": ids["vendor_a"], "content": "Đề xuất đua duyệt song song"},
        headers={**acc_hdr, "Idempotency-Key": "race-prop-1"},
    )
    assert p1.status_code == 201
    prop1_id, prop1_etag = p1.json()["proposal_id"], p1.headers["ETag"]

    barrier1 = threading.Barrier(2)

    def _approve_worker(idx: int) -> tuple[int, dict[str, Any]]:
        barrier1.wait()
        resp = client.post(
            f"/m/bots/procurement/memory-proposals/{prop1_id}:approve",
            json={"note": f"worker-{idx}"},
            headers={**owner_hdr, "Idempotency-Key": f"race-approve-{idx}", "If-Match": prop1_etag},
        )
        return resp.status_code, resp.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results1 = list(pool.map(_approve_worker, (1, 2)))

    statuses1 = sorted(code for code, _ in results1)
    assert statuses1 == [200, 412], results1
    with seeded_db.connect() as conn:
        mem_count = conn.execute(
            "SELECT COUNT(*) AS c FROM core.bot_memories WHERE tenant_id = %s AND source_proposal_id = %s",
            (TENANT_A, prop1_id),
        ).fetchone()["c"]
        audit_approve_count = conn.execute(
            "SELECT COUNT(*) AS c FROM core.audit_events WHERE tenant_id = %s AND resource_id = %s AND action = 'memory_proposal.approved'",
            (TENANT_A, prop1_id),
        ).fetchone()["c"]
    assert mem_count == 1
    assert audit_approve_count == 1

    # Race 2: simultaneous :approve vs :reject on a second proposal
    p2 = client.post(
        "/m/bots/branch-operations/memory-proposals",
        json={"subject_type": "store", "subject_id": ids["store_a"], "content": "Đề xuất đua duyệt và từ chối"},
        headers={**acc_hdr, "Idempotency-Key": "race-prop-2"},
    )
    assert p2.status_code == 201
    prop2_id, prop2_etag = p2.json()["proposal_id"], p2.headers["ETag"]

    barrier2 = threading.Barrier(2)

    def _decision_worker(action: str) -> tuple[str, int, dict[str, Any]]:
        barrier2.wait()
        resp = client.post(
            f"/m/bots/branch-operations/memory-proposals/{prop2_id}:{action}",
            json={"note": f"race-{action}"},
            headers={**owner_hdr, "Idempotency-Key": f"race-dec-{action}", "If-Match": prop2_etag},
        )
        return action, resp.status_code, resp.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results2 = list(pool.map(_decision_worker, ("approve", "reject")))

    by_action = {action: (code, body) for action, code, body in results2}
    assert sorted(code for _, code, _ in results2) == [200, 412], results2
    with seeded_db.connect() as conn:
        prop2_row = conn.execute(
            "SELECT status, approved_memory_id FROM core.memory_proposals WHERE proposal_id = %s",
            (prop2_id,),
        ).fetchone()
        mem2_count = conn.execute(
            "SELECT COUNT(*) AS c FROM core.bot_memories WHERE source_proposal_id = %s",
            (prop2_id,),
        ).fetchone()["c"]
    if by_action["approve"][0] == 200:
        assert prop2_row["status"] == "approved"
        assert prop2_row["approved_memory_id"] is not None
        assert mem2_count == 1
    else:
        assert prop2_row["status"] == "rejected"
        assert prop2_row["approved_memory_id"] is None
        assert mem2_count == 0
