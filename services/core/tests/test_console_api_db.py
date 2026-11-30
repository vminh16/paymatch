"""DB-marked Postgres 16 integration tests for console-api (role isolation, concurrency, Gate & Worker E2E)."""

from __future__ import annotations

import base64
import hashlib
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from core.entrypoints.console_api import create_console_app
from core.entrypoints.worker import process_core_outbox_once
from core.persistence.db import Database
from core.shared.clock import FixedClock
from core.shared.config import CoreSettings
from core.shared.hashing import anonymize_tenant_ref, hash_account_indicator, hash_merchant_id_indicator
from core.shared.ids import new_id
from core.shared.jwt_tokens import Ed25519KeyManager, StaticJwksVerifier
from gate.adapters.postgres.read_store import PostgresCoreReadStore
from gate.domain.hashing import extract_indicators
from gate.domain.models import (
    DailyBudgetSnapshot,
    GateDecision,
    GateReasonCode,
    InvoiceSnapshot,
    RiskSignals,
)
from gate.domain.rules import evaluate_invoice

VN_TZ = timezone(timedelta(hours=7))
TENANT_A = "ten_01M88D3C06B97Y4G0S9W8BVKNG"
TENANT_B = "ten_01M88AXX2KPMD46VQQTDDH040J"
STAFF_OPERATOR = "stf_01M88AJW8RJ1TCEHH0JBCXPD34"
STAFF_CHECKER = "stf_01M88EBE6FT3ENPT0SZY0RRS6H"


def _make_console_client(console_db: Database):
    priv = Ed25519PrivateKey.generate()
    raw_pub = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    x_b64 = base64.urlsafe_b64encode(raw_pub).rstrip(b"=").decode("ascii")
    verifier = StaticJwksVerifier({"keys": [{"kty": "OKP", "crv": "Ed25519", "kid": "k1", "x": x_b64}]})
    app = create_console_app(
        CoreSettings(database_url=console_db.dsn),
        db=console_db,
        jwks_verifier=verifier,
        session_keys=Ed25519KeyManager(),
        clock=FixedClock(datetime(2026, 11, 26, 10, 0, tzinfo=VN_TZ)),
    )
    client = TestClient(app)

    def sign_in(staff_id: str) -> dict[str, str]:
        now = int(time.time())
        sso = jwt.encode(
            {
                "iss": "sim-world",
                "aud": "paymatch-console",
                "sub": staff_id,
                "token_use": "sso_token",
                "iat": now,
                "exp": now + 3600,
            },
            priv,
            algorithm="EdDSA",
            headers={"kid": "k1"},
        )
        r = client.post("/console/auth/session", json={"sso_token": sso})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['staff_jwt']}"}

    return client, sign_in


@pytest.mark.db
def test_console_api_role_isolation_and_merchant_cannot_read_staff_notes(
    console_db: Database,
    merchant_db: Database,
) -> None:
    """Invariants: staff cannot read core.invoices/tenants or broad control tables; merchant cannot read risk.cross_alert_metadata."""
    with console_db.connect(role="staff") as conn:
        for forbidden_table in (
            "core.invoices",
            "core.tenants",
            "control.tool_grants",
            "control.bot_definitions",
            "control.bot_versions",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(f"SELECT * FROM {forbidden_table}").fetchall()
            conn.rollback()

    with console_db.connect(role="staff") as conn:
        users = conn.execute("SELECT staff_id, name FROM control.staff_users ORDER BY staff_id").fetchall()
        roles = conn.execute("SELECT staff_id, role FROM control.staff_roles ORDER BY staff_id, role").fetchall()

    assert {u["staff_id"] for u in users} == {STAFF_OPERATOR, STAFF_CHECKER}
    by_staff: dict[str, set[str]] = {}
    for r in roles:
        by_staff.setdefault(r["staff_id"], set()).add(r["role"])
    assert by_staff[STAFF_OPERATOR] == {"risk_analyst", "support_agent", "platform_admin"}
    assert by_staff[STAFF_CHECKER] == {"risk_lead"}

    # Merchant role MUST NOT be able to read console-only cross-alert notes
    with merchant_db.connect(role="merchant", tenant_id=TENANT_A) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT * FROM risk.cross_alert_metadata").fetchall()
        conn.rollback()
        cols = conn.execute(
            """
            SELECT column_name FROM information_schema.columns
            WHERE table_schema = 'risk' AND table_name = 'cross_alerts'
            """
        ).fetchall()
        assert "note" not in {c["column_name"] for c in cols}


@pytest.mark.db
def test_c1_alerts_stable_tenant_ref_assign_dismiss_and_cross_alert_e2e_worker_merchant_id(
    seeded_db: Database,
    console_db: Database,
    worker_db: Database,
) -> None:
    """End-to-end C1: two invoices from same tenant share tenant_ref (count=1); cross-alert on merchant_id re-evaluates Tenant B's unpaid invoice."""
    now = datetime(2026, 11, 26, 9, 30, tzinfo=VN_TZ)
    shared_merchant_id = "mch_fraud_pos_999"
    shared_merchant_hash = hash_merchant_id_indicator(shared_merchant_id)

    # Create a card_merchant vendor + unpaid approved invoice in Tenant B
    ven_b = new_id("ven")
    vac_b = new_id("vac")
    doc_b = new_id("doc")
    inv_b = new_id("inv")
    apv_b = new_id("apv")
    with seeded_db.connect() as conn:
        with conn.transaction():
            store_b = conn.execute(
                "SELECT store_id FROM core.stores WHERE tenant_id = %s LIMIT 1", (TENANT_B,)
            ).fetchone()["store_id"]
            owner_b = conn.execute(
                "SELECT user_id FROM core.users WHERE tenant_id = %s AND role = 'owner' LIMIT 1", (TENANT_B,)
            ).fetchone()["user_id"]
            conn.execute(
                """
                INSERT INTO core.vendors (vendor_id, tenant_id, name, tax_id, phone_on_file, status, created_at)
                VALUES (%s, %s, 'NCC Bình Phong POS', '0999888777', '0280999888', 'active', %s)
                """,
                (ven_b, TENANT_B, now),
            )
            conn.execute(
                """
                INSERT INTO core.vendor_accounts (
                    vendor_account_id, tenant_id, vendor_id, kind, merchant_id, account_name, status, verified_at
                )
                VALUES (%s, %s, %s, 'card_merchant', %s, 'NCC BINH PHONG POS', 'verified', %s)
                """,
                (vac_b, TENANT_B, ven_b, shared_merchant_id, now),
            )
            conn.execute(
                """
                INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, received_at)
                VALUES (%s, %s, 'xml', %s, %s, %s)
                """,
                (doc_b, TENANT_B, hashlib.sha256(b"inv_b_xml").hexdigest(), b"<HDon/>", now),
            )
            conn.execute(
                """
                INSERT INTO core.invoices (
                    invoice_id, tenant_id, store_id, vendor_id, document_id, seller_tax_id,
                    symbol, number, number_norm, invoice_type, source, status, severity, total_vnd, due_on
                )
                VALUES (%s, %s, %s, %s, %s, '0999888777', '1C26TBP', '0000101', '101', 'software', 'email', 'approved', 'green', 12000000, '2026-12-03')
                """,
                (inv_b, TENANT_B, store_b, ven_b, doc_b),
            )
            conn.execute(
                """
                INSERT INTO core.approvals (
                    approval_id, tenant_id, invoice_id, status, method, amount_vnd,
                    payee_account_id, channel, intent_hash, approver_user_id, created_at
                )
                VALUES (%s, %s, %s, 'active', 'single', 12000000, %s, 'virtual_card', %s, %s, %s)
                """,
                (apv_b, TENANT_B, inv_b, vac_b, hashlib.sha256(b"ih_b").hexdigest(), owner_b, now),
            )

    # Emit two indicator.flagged events from Tenant A with keyed HMAC tenant_ref -> must count as 1 tenant, 2 occurrences
    stable_tref = anonymize_tenant_ref(TENANT_A, "dev-tenant-ref-hmac-secret")
    assert stable_tref != "tref_" + hashlib.sha256(TENANT_A.encode("utf-8")).hexdigest()[:16]
    with worker_db.connect() as conn:
        with conn.transaction():
            for _ in range(2):
                conn.execute(
                    """
                    INSERT INTO core.outbox (event_id, type, schema_version, occurred_at, tenant_id, data)
                    VALUES (%s, 'indicator.flagged', 1, %s, NULL, %s::jsonb)
                    """,
                    (
                        new_id("evt"),
                        now,
                        (
                            '{"indicators":[{"kind":"merchant_id","value_hash":"'
                            + shared_merchant_hash
                            + '"}],"reason_codes":["PERSONAL_ACCOUNT"],'
                            f'"source":"finding","source_ref":"{stable_tref}"}}'
                        ),
                    ),
                )

    class _NoopGate:
        def list_intents(self, **_kwargs):
            return []

    with worker_db.connect() as conn:
        assert process_core_outbox_once(conn, gate_client=_NoopGate(), clock=FixedClock(now)) >= 2  # type: ignore[arg-type]

    client, sign_in = _make_console_client(console_db)
    op_h = sign_in(STAFF_OPERATOR)

    items = client.get("/console/alerts", headers=op_h).json()["items"]
    assert len(items) == 1
    assert items[0]["source_tenant_count"] == 1
    alert_id = items[0]["alert_id"]

    det = client.get(f"/console/alerts/{alert_id}", headers=op_h).json()
    assert len(det["occurrences"]) == 2
    assert {o["tenant_ref"] for o in det["occurrences"]} == {stable_tref}
    ind_id = det["indicators"][0]["indicator_id"]

    # Assign + idempotency replay + conflict
    r_asg = client.post(
        f"/console/alerts/{alert_id}:assign",
        headers={**op_h, "Idempotency-Key": "asg-1"},
        json={"assignee_staff_id": STAFF_OPERATOR},
    )
    assert r_asg.status_code == 200
    assert (
        client.post(
            f"/console/alerts/{alert_id}:assign",
            headers={**op_h, "Idempotency-Key": "asg-1"},
            json={"assignee_staff_id": STAFF_OPERATOR},
        ).json()
        == r_asg.json()
    )
    assert (
        client.post(
            f"/console/alerts/{alert_id}:assign",
            headers={**op_h, "Idempotency-Key": "asg-1"},
            json={"assignee_staff_id": STAFF_CHECKER},
        ).status_code
        == 409
    )

    # Publish cross-alert via Console -> Worker re-evaluates Tenant B's invoice to yellow + verification_required
    r_cxa = client.post(
        "/console/cross-alerts",
        headers={**op_h, "Idempotency-Key": "cxa-1"},
        json={
            "alert_id": alert_id,
            "indicator_ids": [ind_id],
            "reason_codes": ["PERSONAL_ACCOUNT", "HIDDEN_INSTRUCTION"],
            "note": "Merchant gian lận POS",
        },
    )
    assert r_cxa.status_code == 201, r_cxa.text
    cxa_id = r_cxa.json()["cross_alert_id"]

    with worker_db.connect() as conn:
        assert process_core_outbox_once(conn, gate_client=_NoopGate(), clock=FixedClock(now)) >= 1  # type: ignore[arg-type]

    # Verify Tenant B's invoice was pulled back to pending_approval + yellow + verification_required, approval superseded
    with seeded_db.connect() as conn:
        inv_after = conn.execute(
            "SELECT status, severity, verification_required FROM core.invoices WHERE invoice_id = %s",
            (inv_b,),
        ).fetchone()
        apv_after = conn.execute(
            "SELECT status FROM core.approvals WHERE approval_id = %s", (apv_b,)
        ).fetchone()
        fnd = conn.execute(
            "SELECT reason_codes FROM core.findings WHERE invoice_id = %s AND bot_id = 'system'",
            (inv_b,),
        ).fetchone()
    assert inv_after["status"] == "pending_approval"
    assert inv_after["severity"] == "yellow"
    assert inv_after["verification_required"] is True
    assert apv_after["status"] == "superseded"
    assert fnd is not None and "CROSS_ALERT_HIT" in fnd["reason_codes"]

    # Console GET /console/cross-alerts/{id} now reflects affected_invoice_count == 1
    cxa_after = client.get(f"/console/cross-alerts/{cxa_id}", headers=op_h).json()
    assert cxa_after["affected_invoice_count"] == 1
    assert cxa_after["note"] == "Merchant gian lận POS"


@pytest.mark.db
def test_c2_kill_switch_targets_validation_and_gate_end_to_end_block_and_release(
    seeded_db: Database,
    console_db: Database,
) -> None:
    """End-to-end C2: unsupported card_id rejected; engaged indicator kill switch blocks Gate evaluate_invoice; maker-checker release unblocks."""
    # Pick a real seeded vendor + verified bank account from Tenant A
    with seeded_db.connect() as conn:
        va = conn.execute(
            """
            SELECT va.vendor_account_id, va.vendor_id, va.bank_code, va.account_number, v.tax_id
            FROM core.vendor_accounts va
            JOIN core.vendors v ON v.vendor_id = va.vendor_id AND v.tenant_id = va.tenant_id
            WHERE va.tenant_id = %s AND va.kind = 'bank_account' AND va.status = 'verified'
            LIMIT 1
            """,
            (TENANT_A,),
        ).fetchone()
        acc_hash = hash_account_indicator(va["bank_code"], va["account_number"])
        ind_acc_id = new_id("ind")
        ind_card_id = new_id("ind")
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO risk.indicators (indicator_id, kind, value_hash, first_seen_at, flags_count)
                VALUES (%s, 'account_hash', %s, now(), 1),
                       (%s, 'card_id', %s, now(), 1)
                """,
                (ind_acc_id, acc_hash, ind_card_id, hashlib.sha256(b"card_only").hexdigest()),
            )

    client, sign_in = _make_console_client(console_db)
    op_h = sign_in(STAFF_OPERATOR)
    lead_h = sign_in(STAFF_CHECKER)

    # Unsupported card_id indicator rejected (422); unknown bot/tool/tenant rejected (404)
    assert (
        client.post(
            "/console/kill-switches",
            headers={**op_h, "Idempotency-Key": "ks-card"},
            json={"scope": "indicator", "target_id": ind_card_id, "reason": "thử card_id"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/console/kill-switches",
            headers={**op_h, "Idempotency-Key": "ks-bad-bot"},
            json={"scope": "bot", "target_id": "nonexistent-bot", "reason": "thử"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/console/kill-switches",
            headers={**op_h, "Idempotency-Key": "ks-bad-tool"},
            json={"scope": "tool", "target_id": "nonexistent-tool", "reason": "thử"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/console/kill-switches",
            headers={**op_h, "Idempotency-Key": "ks-bad-ten"},
            json={"scope": "tenant", "target_id": "ten_nonexistent", "reason": "thử"},
        ).status_code
        == 404
    )

    # Targets endpoint returns only enforced indicator kinds (no card_id), and tenant target labels differ from HMAC occurrence refs
    targets = client.get("/console/kill-switches/targets", headers=op_h).json()
    assert ind_acc_id in {i["target_id"] for i in targets["indicators"]}
    assert ind_card_id not in {i["target_id"] for i in targets["indicators"]}
    assert len(targets["bots"]) >= 1
    assert len(targets["tools"]) >= 1
    assert len(targets["tenants"]) >= 2
    hmac_ref_a = anonymize_tenant_ref(TENANT_A, "dev-tenant-ref-hmac-secret")
    assert all(hmac_ref_a not in t["label"] for t in targets["tenants"])
    assert all(TENANT_A not in t["label"] for t in targets["tenants"])

    # Tenant with a mandate but NO tool_grants must still be selectable for tenant kill switch
    with seeded_db.connect() as conn:
        with conn.transaction():
            conn.execute("DELETE FROM control.tool_grants WHERE tenant_id = %s", (TENANT_B,))
    targets_no_grants = client.get("/console/kill-switches/targets", headers=op_h).json()
    assert TENANT_B in {t["target_id"] for t in targets_no_grants["tenants"]}
    r_ten_ks = client.post(
        "/console/kill-switches",
        headers={**op_h, "Idempotency-Key": "ks-ten-no-grants"},
        json={"scope": "tenant", "target_id": TENANT_B, "reason": "Ngắt chuỗi không có tool grant"},
    )
    assert r_ten_ks.status_code == 201, r_ten_ks.text

    # Engage indicator kill switch via Console
    r_eng = client.post(
        "/console/kill-switches",
        headers={**op_h, "Idempotency-Key": "ks-gate-e2e"},
        json={"scope": "indicator", "target_id": ind_acc_id, "reason": "Chặn tài khoản gian lận"},
    )
    assert r_eng.status_code == 201, r_eng.text
    ks_id = r_eng.json()["kill_switch_id"]

    # Gate's own read_store + evaluate_invoice MUST DENY a matching invoice with KILL_SWITCH
    gate_read = PostgresCoreReadStore(seeded_db.dsn)
    vendor_snap = gate_read.get_vendor(TENANT_A, va["vendor_id"])
    va_snaps = gate_read.list_vendor_accounts(TENANT_A, va["vendor_id"])
    mandate_snap = gate_read.get_latest_mandate(TENANT_A)
    now = datetime(2026, 11, 26, 10, 0, tzinfo=VN_TZ)
    inv_snap = InvoiceSnapshot(
        invoice_id="inv_gate_ks_test",
        tenant_id=TENANT_A,
        vendor_id=va["vendor_id"],
        purchase_order_id=None,
        seller_tax_id=va["tax_id"],
        symbol="1C26TKS",
        number="0000001",
        invoice_type="goods",
        total_vnd=5_000_000,
        status="pending_approval",
        severity="green",
        reason_codes=(),
        document_sha256="a" * 64,
    )
    payee = next(a for a in va_snaps if a.vendor_account_id == va["vendor_account_id"])
    inds = extract_indicators(seller_tax_id=va["tax_id"], vendor=vendor_snap, payee_account=payee)

    policy_engaged = gate_read.load_policy_state()
    eval_denied = evaluate_invoice(
        invoice=inv_snap,
        vendor=vendor_snap,
        vendor_accounts=va_snaps,
        mandate=mandate_snap,
        policy=policy_engaged,
        risk_signals=RiskSignals(),
        indicators=inds,
        daily_budget=DailyBudgetSnapshot(budget_date=now.date()),
        vendor_suspended=False,
        has_settled_ledger=False,
        held_po_escrow=None,
        now=now,
    )
    assert eval_denied.decision == GateDecision.DENY
    assert eval_denied.kill_switch_blocked is True
    assert any(r.code == GateReasonCode.KILL_SWITCH for r in eval_denied.reasons)

    # Maker-checker release -> Gate allows again
    r_req = client.post(
        f"/console/kill-switches/{ks_id}/release-requests",
        headers={**op_h, "Idempotency-Key": "rel-e2e"},
        json={"reason": "Đã xác minh an toàn"},
    )
    assert r_req.status_code == 201
    req_id = r_req.json()["request_id"]

    r_app = client.post(
        f"/console/kill-switch-release-requests/{req_id}:approve",
        headers={**lead_h, "Idempotency-Key": "app-e2e"},
    )
    assert r_app.status_code == 200
    assert r_app.json()["status"] == "released"

    policy_released = gate_read.load_policy_state()
    eval_after = evaluate_invoice(
        invoice=inv_snap,
        vendor=vendor_snap,
        vendor_accounts=va_snaps,
        mandate=mandate_snap,
        policy=policy_released,
        risk_signals=RiskSignals(),
        indicators=inds,
        daily_budget=DailyBudgetSnapshot(budget_date=now.date()),
        vendor_suspended=False,
        has_settled_ledger=False,
        held_po_escrow=None,
        now=now,
    )
    assert eval_after.kill_switch_blocked is False
    assert not any(r.code == GateReasonCode.KILL_SWITCH for r in eval_after.reasons)
    assert eval_after.decision in {GateDecision.ALLOW, GateDecision.REQUIRE_APPROVAL}


@pytest.mark.db
def test_concurrent_idempotency_and_unique_engaged_kill_switch(
    seeded_db: Database,
    console_db: Database,
) -> None:
    """Two concurrent POSTs with same Idempotency-Key or same kill-switch target create exactly ONE row."""
    client, sign_in = _make_console_client(console_db)
    op_h = sign_in(STAFF_OPERATOR)

    # 1. Two concurrent POST /console/kill-switches with the SAME Idempotency-Key
    barrier1 = threading.Barrier(2)

    def engage_same_key() -> tuple[int, dict]:
        barrier1.wait()
        r = client.post(
            "/console/kill-switches",
            headers={**op_h, "Idempotency-Key": "conc-same-key"},
            json={"scope": "auto_pay_global", "target_id": None, "reason": "Chạy song song"},
        )
        return r.status_code, r.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(engage_same_key)
        f2 = pool.submit(engage_same_key)
        (s1, b1), (s2, b2) = f1.result(), f2.result()

    assert s1 == 201 and s2 == 201
    assert b1["kill_switch_id"] == b2["kill_switch_id"]

    with seeded_db.connect() as conn:
        cnt = conn.execute(
            "SELECT COUNT(*) AS n FROM control.policies WHERE kind = 'kill_switch' AND scope = 'auto_pay_global' AND status = 'engaged'"
        ).fetchone()["n"]
    assert cnt == 1

    # 2. Two concurrent POST /console/kill-switches with DIFFERENT keys on the SAME bot target
    barrier2 = threading.Barrier(2)

    def engage_diff_key(key: str) -> int:
        barrier2.wait()
        r = client.post(
            "/console/kill-switches",
            headers={**op_h, "Idempotency-Key": key},
            json={"scope": "bot", "target_id": "tax", "reason": "Ngắt bot thuế"},
        )
        return r.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        fa = pool.submit(engage_diff_key, "conc-bot-a")
        fb = pool.submit(engage_diff_key, "conc-bot-b")
        statuses = sorted([fa.result(), fb.result()])

    assert statuses == [201, 409]
    with seeded_db.connect() as conn:
        bot_cnt = conn.execute(
            "SELECT COUNT(*) AS n FROM control.policies WHERE kind = 'kill_switch' AND scope = 'bot' AND target_id = 'tax' AND status = 'engaged'"
        ).fetchone()["n"]
    assert bot_cnt == 1


@pytest.mark.db
def test_cross_alert_on_retired_account_does_not_supersede_valid_invoice(
    seeded_db: Database,
    console_db: Database,
    worker_db: Database,
) -> None:
    """Money safety: a cross-alert on a retired vendor account must NOT supersede an approval paying the valid account."""
    now = datetime(2026, 11, 26, 10, 0, tzinfo=VN_TZ)
    retired_merchant_id = "mch_retired_old_123"
    retired_hash = hash_merchant_id_indicator(retired_merchant_id)

    ven_b = new_id("ven")
    vac_valid = new_id("vac")
    vac_retired = new_id("vac")
    doc_b = new_id("doc")
    inv_b = new_id("inv")
    apv_b = new_id("apv")
    ind_id = new_id("ind")

    with seeded_db.connect() as conn:
        with conn.transaction():
            store_b = conn.execute(
                "SELECT store_id FROM core.stores WHERE tenant_id = %s LIMIT 1", (TENANT_B,)
            ).fetchone()["store_id"]
            owner_b = conn.execute(
                "SELECT user_id FROM core.users WHERE tenant_id = %s AND role = 'owner' LIMIT 1", (TENANT_B,)
            ).fetchone()["user_id"]
            conn.execute(
                """
                INSERT INTO core.vendors (vendor_id, tenant_id, name, tax_id, phone_on_file, status, created_at)
                VALUES (%s, %s, 'NCC Đã Đổi Tài Khoản', '0999777666', '0280777666', 'active', %s)
                """,
                (ven_b, TENANT_B, now),
            )
            conn.execute(
                """
                INSERT INTO core.vendor_accounts (
                    vendor_account_id, tenant_id, vendor_id, kind, bank_code, bank_name, account_number, account_name, status, verified_at
                )
                VALUES (%s, %s, %s, 'bank_account', 'VNMB01', 'NH Mẫu', '990099990001', 'NCC HOP LE', 'verified', %s)
                """,
                (vac_valid, TENANT_B, ven_b, now),
            )
            conn.execute(
                """
                INSERT INTO core.vendor_accounts (
                    vendor_account_id, tenant_id, vendor_id, kind, merchant_id, account_name, status, verified_at
                )
                VALUES (%s, %s, %s, 'card_merchant', %s, 'NCC CU DA NGUNG', 'retired', %s)
                """,
                (vac_retired, TENANT_B, ven_b, retired_merchant_id, now),
            )
            conn.execute(
                """
                INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, received_at)
                VALUES (%s, %s, 'xml', %s, %s, %s)
                """,
                (doc_b, TENANT_B, hashlib.sha256(b"inv_valid_acct").hexdigest(), b"<HDon/>", now),
            )
            conn.execute(
                """
                INSERT INTO core.invoices (
                    invoice_id, tenant_id, store_id, vendor_id, document_id, seller_tax_id,
                    symbol, number, number_norm, invoice_type, source, status, severity, total_vnd, due_on
                )
                VALUES (%s, %s, %s, %s, %s, '0999777666', '1C26TVL', '0000202', '202', 'goods', 'email', 'approved', 'green', 9000000, '2026-12-03')
                """,
                (inv_b, TENANT_B, store_b, ven_b, doc_b),
            )
            conn.execute(
                """
                INSERT INTO core.approvals (
                    approval_id, tenant_id, invoice_id, status, method, amount_vnd,
                    payee_account_id, channel, intent_hash, approver_user_id, created_at
                )
                VALUES (%s, %s, %s, 'active', 'single', 9000000, %s, 'bank_transfer', %s, %s, %s)
                """,
                (apv_b, TENANT_B, inv_b, vac_valid, hashlib.sha256(b"ih_valid").hexdigest(), owner_b, now),
            )
            conn.execute(
                """
                INSERT INTO risk.indicators (indicator_id, kind, value_hash, first_seen_at, flags_count)
                VALUES (%s, 'merchant_id', %s, %s, 1)
                """,
                (ind_id, retired_hash, now),
            )

    client, sign_in = _make_console_client(console_db)
    op_h = sign_in(STAFF_OPERATOR)
    r_cxa = client.post(
        "/console/cross-alerts",
        headers={**op_h, "Idempotency-Key": "cxa-retired"},
        json={
            "indicator_ids": [ind_id],
            "reason_codes": ["PERSONAL_ACCOUNT"],
            "note": "Cảnh báo chéo trên merchant_id cũ đã ngừng dùng",
        },
    )
    assert r_cxa.status_code == 201, r_cxa.text

    class _NoopGate:
        def list_intents(self, **_kwargs):
            return []

    with worker_db.connect() as conn:
        assert process_core_outbox_once(conn, gate_client=_NoopGate(), clock=FixedClock(now)) >= 1  # type: ignore[arg-type]

    with seeded_db.connect() as conn:
        inv_after = conn.execute(
            "SELECT status, severity, verification_required FROM core.invoices WHERE invoice_id = %s",
            (inv_b,),
        ).fetchone()
        apv_after = conn.execute(
            "SELECT status FROM core.approvals WHERE approval_id = %s", (apv_b,)
        ).fetchone()

    assert inv_after["status"] == "approved"
    assert inv_after["severity"] == "green"
    assert inv_after["verification_required"] is False
    assert apv_after["status"] == "active"
