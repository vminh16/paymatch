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


def _make_console_client(
    console_db: Database,
    *,
    clock=None,
    simo_checker=None,
    gate_evidence_client=None,
):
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
        clock=clock or FixedClock(datetime(2026, 11, 26, 10, 0, tzinfo=VN_TZ)),
        simo_checker=simo_checker,
        gate_evidence_client=gate_evidence_client,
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


CONSOLE_EVENT_TYPES = ("kill_switch.engaged", "kill_switch.released", "hard_block.applied", "cross_alert.withdrawn")


def _assert_console_events_match_contract(conn) -> int:
    """Every event console-api wrote to core.outbox validates against its v1 schema in contracts/events."""
    import json
    import pathlib

    import jsonschema
    from referencing import Registry, Resource

    contracts = pathlib.Path(__file__).resolve().parents[3] / "contracts"
    schemas = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(contracts.glob("*/*.schema.json"))]
    registry = Registry().with_resources((s["$id"], Resource.from_contents(s)) for s in schemas)
    by_type = {s["properties"]["type"]["const"]: s for s in schemas if "const" in s.get("properties", {}).get("type", {})}
    rows = conn.execute(
        "SELECT event_id, type, schema_version, occurred_at, tenant_id, trace_id, data FROM core.outbox WHERE type = ANY(%s)",
        (list(CONSOLE_EVENT_TYPES),),
    ).fetchall()
    for row in rows:
        event = {**row, "occurred_at": row["occurred_at"].isoformat()}
        validator = jsonschema.Draft202012Validator(
            by_type[row["type"]], registry=registry, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER,
        )
        errors = [e.message for e in validator.iter_errors(event)]
        assert not errors, (row["type"], errors)
    return len(rows)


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
    with seeded_db.connect() as conn:
        assert _assert_console_events_match_contract(conn) >= 1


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


@pytest.mark.db
def test_console_c3_cases_hard_block_concurrency_gate_deny_and_worker_reeval(
    seeded_db: Database,
    console_db: Database,
    worker_db: Database,
    pg_dsn: str,
) -> None:
    """C3 Cases + Hard Block: SIMO check, maker≠checker under concurrency, Gate DENY even with approval, worker re-eval."""
    now = datetime(2026, 11, 26, 11, 0, tzinfo=VN_TZ)
    acct_num = "998877665544"
    acct_hash = hash_account_indicator("VCB", acct_num)
    ind_listed = new_id("ind")
    ind_unlisted = new_id("ind")
    alert_id = new_id("alr")
    inv_id = new_id("inv")
    doc_id = new_id("doc")
    ven_id = new_id("ven")
    vac_id = new_id("vac")
    apv_id = new_id("apv")

    with seeded_db.connect() as conn:
        store_b = conn.execute(
            "SELECT store_id FROM core.stores WHERE tenant_id = %s LIMIT 1", (TENANT_B,)
        ).fetchone()["store_id"]
        owner_b = conn.execute(
            "SELECT user_id FROM core.users WHERE tenant_id = %s AND role = 'owner' LIMIT 1", (TENANT_B,)
        ).fetchone()["user_id"]
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO core.vendors (vendor_id, tenant_id, name, tax_id, phone_on_file, status, created_at)
                VALUES (%s, %s, 'NCC HardBlock Test', '0999888777', '0900111222', 'active', %s)
                """,
                (ven_id, TENANT_B, now),
            )
            conn.execute(
                """
                INSERT INTO core.vendor_accounts (
                    vendor_account_id, vendor_id, tenant_id, kind, bank_code, bank_name,
                    account_number, account_name, status
                )
                VALUES (%s, %s, %s, 'bank_account', 'VCB', 'Vietcombank', %s, 'NCC HARDBLOCK', 'verified')
                """,
                (vac_id, ven_id, TENANT_B, acct_num),
            )
            conn.execute(
                """
                INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, received_at)
                VALUES (%s, %s, 'xml', %s, %s, %s)
                """,
                (doc_id, TENANT_B, hashlib.sha256(b"hb_inv").hexdigest(), b"<HDon/>", now),
            )
            conn.execute(
                """
                INSERT INTO core.invoices (
                    invoice_id, tenant_id, store_id, vendor_id, document_id, seller_tax_id,
                    symbol, number, number_norm, invoice_type, source, status, severity, total_vnd, due_on
                )
                VALUES (%s, %s, %s, %s, %s, '0999888777', '1C26THB', '0000301', '301', 'goods', 'email', 'scheduled', 'green', 12000000, '2026-12-03')
                """,
                (inv_id, TENANT_B, store_b, ven_id, doc_id),
            )
            conn.execute(
                """
                INSERT INTO core.approvals (
                    approval_id, tenant_id, invoice_id, status, method, amount_vnd,
                    payee_account_id, channel, intent_hash, approver_user_id, created_at
                )
                VALUES (%s, %s, %s, 'active', 'single', 12000000, %s, 'bank_transfer', %s, %s, %s)
                """,
                (apv_id, TENANT_B, inv_id, vac_id, hashlib.sha256(b"ih_hb").hexdigest(), owner_b, now),
            )
            conn.execute(
                """
                INSERT INTO risk.indicators (indicator_id, kind, value_hash, first_seen_at, flags_count)
                VALUES (%s, 'account_hash', %s, %s, 1),
                       (%s, 'account_hash', %s, %s, 1)
                """,
                (ind_listed, acct_hash, now, ind_unlisted, "b" * 64, now),
            )
            conn.execute(
                """
                INSERT INTO risk.alerts (alert_id, indicator_ids, reason_codes, source, source_refs, source_tenant_count, status, created_at)
                VALUES (%s, %s, ARRAY['OFFICIAL_FRAUD_LIST'], 'simo', ARRAY['ref_hb'], 1, 'open', %s)
                """,
                (alert_id, [ind_listed, ind_unlisted], now),
            )

    class _FakeSimo:
        def check_indicator(self, *, kind: str, value_hash: str):
            if value_hash == acct_hash:
                return {"listed": True, "list_ref": "SIMO-2026-888"}
            return {"listed": False}

    client, sign_in = _make_console_client(console_db, clock=FixedClock(now), simo_checker=_FakeSimo())
    op_h = sign_in(STAFF_OPERATOR)
    rl_h = sign_in(STAFF_CHECKER)

    # 1. Open case & add note
    r_case = client.post(
        "/console/cases",
        headers={**op_h, "Idempotency-Key": "case-hb-1"},
        json={"alert_ids": [alert_id], "summary": "Chặn cứng tài khoản trên danh sách SIMO"},
    )
    assert r_case.status_code == 201, r_case.text
    case_id = r_case.json()["case_id"]

    # Also seed a second invoice on TENANT_A paying a DIFFERENT valid account (must NOT be blocked by hard_block.applied)
    inv_safe = new_id("inv")
    doc_safe = new_id("doc")
    ven_safe = new_id("ven")
    vac_safe = new_id("vac")
    with seeded_db.connect() as conn:
        store_a = conn.execute(
            "SELECT store_id FROM core.stores WHERE tenant_id = %s LIMIT 1", (TENANT_A,)
        ).fetchone()["store_id"]
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO core.vendors (vendor_id, tenant_id, name, tax_id, phone_on_file, status, created_at)
                VALUES (%s, %s, 'NCC Safe Test', '0999111222', '0900777888', 'active', %s)
                """,
                (ven_safe, TENANT_A, now),
            )
            conn.execute(
                """
                INSERT INTO core.vendor_accounts (
                    vendor_account_id, vendor_id, tenant_id, kind, bank_code, bank_name,
                    account_number, account_name, status
                )
                VALUES (%s, %s, %s, 'bank_account', 'TCB', 'Techcombank', '1122334455', 'NCC SAFE', 'verified')
                """,
                (vac_safe, ven_safe, TENANT_A),
            )
            conn.execute(
                """
                INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, received_at)
                VALUES (%s, %s, 'xml', %s, %s, %s)
                """,
                (doc_safe, TENANT_A, hashlib.sha256(b"safe_inv").hexdigest(), b"<HDon/>", now),
            )
            conn.execute(
                """
                INSERT INTO core.invoices (
                    invoice_id, tenant_id, store_id, vendor_id, document_id, seller_tax_id,
                    symbol, number, number_norm, invoice_type, source, status, severity, total_vnd, due_on
                )
                VALUES (%s, %s, %s, %s, %s, '0999111222', '1C26TSF', '0000302', '302', 'goods', 'email', 'pending_approval', 'green', 5000000, '2026-12-03')
                """,
                (inv_safe, TENANT_A, store_a, ven_safe, doc_safe),
            )

    r_note = client.post(
        f"/console/cases/{case_id}/actions",
        headers={**op_h, "Idempotency-Key": "note-hb-1"},
        json={"type": "note", "payload": {"text": "Đã kiểm tra danh sách SIMO."}},
    )
    assert r_note.status_code == 201
    assert r_note.json()["status"] == "applied"

    # 2. Unlisted indicator -> 422 NOT_ON_OFFICIAL_LIST
    r_unlisted = client.post(
        f"/console/cases/{case_id}/actions",
        headers={**op_h, "Idempotency-Key": "hb-unlisted-1"},
        json={"type": "propose_hard_block", "payload": {"indicator_ids": [ind_unlisted], "list_ref": "SIMO-2026-888"}},
    )
    assert r_unlisted.status_code == 422
    assert any(e["code"] == "NOT_ON_OFFICIAL_LIST" for e in r_unlisted.json().get("errors", []))

    # 3. Listed indicator proposed by RL in a separate case (to test maker=checker violation!)
    r_case_self = client.post(
        "/console/cases",
        headers={**op_h, "Idempotency-Key": "case-self-1"},
        json={"alert_ids": [alert_id], "summary": "Case kiểm tra maker-checker"},
    )
    assert r_case_self.status_code == 201
    case_self_id = r_case_self.json()["case_id"]
    r_prop_self = client.post(
        f"/console/cases/{case_self_id}/actions",
        headers={**rl_h, "Idempotency-Key": "hb-self-1"},
        json={"type": "propose_hard_block", "payload": {"indicator_ids": [ind_listed], "list_ref": "SIMO-2026-888"}},
    )
    assert r_prop_self.status_code == 201
    self_action_id = r_prop_self.json()["action_id"]
    r_self_approve = client.post(
        f"/console/case-actions/{self_action_id}:approve",
        headers={**rl_h, "Idempotency-Key": "hb-self-app"},
    )
    assert r_self_approve.status_code == 409
    assert r_self_approve.json()["code"] == "MAKER_CHECKER_VIOLATION"

    # 4. Listed indicator proposed by Operator, then 2 concurrent RL checker approvals race!
    r_prop = client.post(
        f"/console/cases/{case_id}/actions",
        headers={**op_h, "Idempotency-Key": "hb-op-1"},
        json={"type": "propose_hard_block", "payload": {"indicator_ids": [ind_listed], "list_ref": "SIMO-2026-888"}},
    )
    assert r_prop.status_code == 201
    action_id = r_prop.json()["action_id"]

    # Cannot close case while a proposal is still pending
    r_close_pending = client.post(
        f"/console/cases/{case_id}:close",
        headers={**op_h, "Idempotency-Key": "close-pending-1"},
        json={"note": "Thử đóng khi còn đề xuất"},
    )
    assert r_close_pending.status_code == 409
    assert r_close_pending.json()["code"] == "INVALID_STATE"

    barrier = threading.Barrier(2)

    def _approve_race(idx: int) -> int:
        barrier.wait()
        resp = client.post(
            f"/console/case-actions/{action_id}:approve",
            headers={**rl_h, "Idempotency-Key": f"hb-race-{idx}"},
        )
        return resp.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(_approve_race, [1, 2]))
    assert statuses == [200, 409]

    # 5. Invariant "🔴 không chi": Gate's own read store + evaluate_invoice MUST DENY even with active approval!
    read_store = PostgresCoreReadStore(pg_dsn)
    policy_state = read_store.load_policy_state()
    assert policy_state.available is True
    gate_inv = read_store.get_invoice(inv_id)
    assert gate_inv is not None
    gate_vendor = read_store.get_vendor(TENANT_B, ven_id)
    gate_vac = read_store.get_vendor_account(TENANT_B, vac_id)
    gate_mandate = read_store.get_latest_mandate(TENANT_B)
    indicators = extract_indicators(seller_tax_id=gate_inv.seller_tax_id, vendor=gate_vendor, payee_account=gate_vac)
    risk_signals = read_store.check_risk_signals(indicators)
    assert len(risk_signals.hard_block_hits) >= 1

    eval_result = evaluate_invoice(
        invoice=gate_inv,
        vendor=gate_vendor,
        vendor_accounts=(gate_vac,),
        mandate=gate_mandate,
        policy=policy_state,
        risk_signals=risk_signals,
        indicators=indicators,
        daily_budget=DailyBudgetSnapshot(budget_date=now.date()),
        vendor_suspended=False,
        has_settled_ledger=False,
        held_po_escrow=None,
        now=now,
    )
    assert eval_result.decision == GateDecision.DENY
    assert any(r.code == GateReasonCode.OFFICIAL_FRAUD_LIST for r in eval_result.reasons)

    # 6. Worker processes hard_block.applied -> invoice blocked, approval superseded, intent cancelled
    cancelled: list[str] = []

    class _CancelGate:
        def list_intents(self, **_kwargs):
            return [{"payment_intent_id": "pi_hb_cancel_1"}]

        def cancel_intent(self, *, payment_intent_id: str, reason: str):
            cancelled.append(f"{payment_intent_id}:{reason}")
            return {"status": 200}

    with worker_db.connect() as conn:
        assert process_core_outbox_once(conn, gate_client=_CancelGate(), clock=FixedClock(now)) >= 1  # type: ignore[arg-type]

    assert cancelled == ["pi_hb_cancel_1:CROSS_ALERT"]
    with seeded_db.connect() as conn:
        inv_after = conn.execute(
            "SELECT status, severity, reason_codes FROM core.invoices WHERE invoice_id = %s",
            (inv_id,),
        ).fetchone()
        apv_after = conn.execute(
            "SELECT status FROM core.approvals WHERE approval_id = %s", (apv_id,)
        ).fetchone()
    assert inv_after["status"] == "blocked"
    assert inv_after["severity"] == "red"
    assert "OFFICIAL_FRAUD_LIST" in inv_after["reason_codes"]
    assert apv_after["status"] == "superseded"

    with seeded_db.connect() as conn:
        safe_after = conn.execute("SELECT status FROM core.invoices WHERE invoice_id = %s", (inv_safe,)).fetchone()
    assert safe_after["status"] == "pending_approval"

    # 7. Close case
    r_close = client.post(
        f"/console/cases/{case_id}:close",
        headers={**op_h, "Idempotency-Key": "close-hb-1"},
        json={"note": "Đã chặn cứng và đánh giá lại toàn bộ hóa đơn liên quan."},
    )
    assert r_close.status_code == 200
    assert r_close.json()["status"] == "closed"
    with seeded_db.connect() as conn:
        assert _assert_console_events_match_contract(conn) >= 1


@pytest.mark.db
def test_console_c3_cross_alert_withdrawal_reevaluates_unpaid_invoice(
    seeded_db: Database,
    console_db: Database,
    worker_db: Database,
) -> None:
    """Approving propose_cross_alert_withdrawal withdraws cross alert and worker re-queues affected invoice."""
    now = datetime(2026, 11, 26, 11, 30, tzinfo=VN_TZ)
    acct_num = "776655443322"
    acct_hash = hash_account_indicator("ACB", acct_num)
    ind_id = new_id("ind")
    inv_id = new_id("inv")
    doc_id = new_id("doc")
    ven_id = new_id("ven")
    vac_id = new_id("vac")

    with seeded_db.connect() as conn:
        store_b = conn.execute(
            "SELECT store_id FROM core.stores WHERE tenant_id = %s LIMIT 1", (TENANT_B,)
        ).fetchone()["store_id"]
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO core.vendors (vendor_id, tenant_id, name, tax_id, phone_on_file, status, created_at)
                VALUES (%s, %s, 'NCC Withdraw Test', '0999666555', '0900333444', 'active', %s)
                """,
                (ven_id, TENANT_B, now),
            )
            conn.execute(
                """
                INSERT INTO core.vendor_accounts (
                    vendor_account_id, vendor_id, tenant_id, kind, bank_code, bank_name,
                    account_number, account_name, status
                )
                VALUES (%s, %s, %s, 'bank_account', 'ACB', 'ACB', %s, 'NCC WITHDRAW', 'verified')
                """,
                (vac_id, ven_id, TENANT_B, acct_num),
            )
            conn.execute(
                """
                INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, received_at)
                VALUES (%s, %s, 'xml', %s, %s, %s)
                """,
                (doc_id, TENANT_B, hashlib.sha256(b"wd_inv").hexdigest(), b"<HDon/>", now),
            )
            conn.execute(
                """
                INSERT INTO core.invoices (
                    invoice_id, tenant_id, store_id, vendor_id, document_id, seller_tax_id,
                    symbol, number, number_norm, invoice_type, source, status, severity, total_vnd, due_on
                )
                VALUES (%s, %s, %s, %s, %s, '0999666555', '1C26TWD', '0000401', '401', 'goods', 'email', 'approved', 'green', 8000000, '2026-12-03')
                """,
                (inv_id, TENANT_B, store_b, ven_id, doc_id),
            )
            conn.execute(
                """
                INSERT INTO risk.indicators (indicator_id, kind, value_hash, first_seen_at, flags_count)
                VALUES (%s, 'account_hash', %s, %s, 1)
                """,
                (ind_id, acct_hash, now),
            )

    client, sign_in = _make_console_client(console_db, clock=FixedClock(now))
    op_h = sign_in(STAFF_OPERATOR)
    rl_h = sign_in(STAFF_CHECKER)

    # Publish cross alert -> worker moves invoice to pending_approval with CROSS_ALERT_HIT
    r_cxa = client.post(
        "/console/cross-alerts",
        headers={**op_h, "Idempotency-Key": "cxa-wd-1"},
        json={"indicator_ids": [ind_id], "reason_codes": ["PERSONAL_ACCOUNT"], "note": "Cảnh báo tạm"},
    )
    assert r_cxa.status_code == 201
    cxa_id = r_cxa.json()["cross_alert_id"]

    class _NoopGate:
        def list_intents(self, **_kwargs):
            return []

    with worker_db.connect() as conn:
        assert process_core_outbox_once(conn, gate_client=_NoopGate(), clock=FixedClock(now)) >= 1  # type: ignore[arg-type]

    with seeded_db.connect() as conn:
        mid = conn.execute(
            "SELECT status, verification_required, reason_codes FROM core.invoices WHERE invoice_id = %s",
            (inv_id,),
        ).fetchone()
    assert mid["status"] == "pending_approval"
    assert mid["verification_required"] is True
    assert "CROSS_ALERT_HIT" in mid["reason_codes"]

    # Open case, propose withdrawal, RL approves -> worker re-queues invoice for investigation
    r_case = client.post(
        "/console/cases",
        headers={**op_h, "Idempotency-Key": "case-wd-1"},
        json={"alert_ids": [], "summary": "Gỡ cảnh báo chéo do báo nhầm"},
    )
    case_id = r_case.json()["case_id"]
    r_prop = client.post(
        f"/console/cases/{case_id}/actions",
        headers={**op_h, "Idempotency-Key": "prop-wd-1"},
        json={"type": "propose_cross_alert_withdrawal", "payload": {"cross_alert_id": cxa_id}},
    )
    assert r_prop.status_code == 201
    act_id = r_prop.json()["action_id"]

    r_app = client.post(
        f"/console/case-actions/{act_id}:approve",
        headers={**rl_h, "Idempotency-Key": "app-wd-1"},
    )
    assert r_app.status_code == 200
    assert r_app.json()["status"] == "applied"

    with worker_db.connect() as conn:
        assert process_core_outbox_once(conn, gate_client=_NoopGate(), clock=FixedClock(now)) >= 1  # type: ignore[arg-type]

    with seeded_db.connect() as conn:
        after = conn.execute(
            "SELECT status, verification_required FROM core.invoices WHERE invoice_id = %s",
            (inv_id,),
        ).fetchone()
        job = conn.execute(
            "SELECT status FROM core.jobs WHERE invoice_id = %s ORDER BY created_at DESC LIMIT 1",
            (inv_id,),
        ).fetchone()
        ca_after = conn.execute(
            "SELECT status FROM risk.cross_alerts WHERE cross_alert_id = %s", (cxa_id,)
        ).fetchone()
    assert ca_after["status"] == "withdrawn"
    assert after["status"] == "investigating"
    assert after["verification_required"] is False
    assert job is not None and job["status"] == "queued"
    with seeded_db.connect() as conn:
        assert _assert_console_events_match_contract(conn) >= 1


@pytest.mark.db
def test_console_c3_evidence_lookup_ticket_masking_1h_doc_window_and_access_log(
    seeded_db: Database,
    console_db: Database,
) -> None:
    """F6 Evidence: staff still cannot SELECT core.invoices; ticket required; every call logged; PII masked; 1h doc window."""
    base_now = datetime(2026, 11, 26, 12, 0, tzinfo=VN_TZ)
    inv_id = new_id("inv")
    doc_id = new_id("doc")
    ven_id = new_id("ven")
    vac_id = new_id("vac")
    apv_id = new_id("apv")
    pi_id = new_id("pi")
    rail_txn = "MOMO202611260099"
    raw_xml = (
        b"<HDon><NBan><Ten>Cong Ty Ca Phe</Ten><MST>0999555444</MST>"
        b"<STKNHang>1903999888777</STKNHang><SDThoai>0909888777</SDThoai>"
        b"<DCTDTu>billing@caphe.vn</DCTDTu></NBan></HDon>"
    )
    doc_sha = hashlib.sha256(raw_xml).hexdigest()

    # Invariant: staff still CANNOT directly read core.invoices or risk.evidence_document_grants
    with console_db.connect(role="staff") as conn:
        for forbidden in ("core.invoices", "core.invoice_documents", "risk.evidence_document_grants"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(f"SELECT * FROM {forbidden}").fetchall()
            conn.rollback()

    with seeded_db.connect() as conn:
        store_a = conn.execute(
            "SELECT store_id FROM core.stores WHERE tenant_id = %s LIMIT 1", (TENANT_A,)
        ).fetchone()["store_id"]
        owner_a = conn.execute(
            "SELECT user_id FROM core.users WHERE tenant_id = %s AND role = 'owner' LIMIT 1", (TENANT_A,)
        ).fetchone()["user_id"]
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO core.vendors (vendor_id, tenant_id, name, tax_id, phone_on_file, status, created_at)
                VALUES (%s, %s, 'Công ty Cà Phê Mẫu', '0999555444', '0909888777', 'active', %s)
                """,
                (ven_id, TENANT_A, base_now),
            )
            conn.execute(
                """
                INSERT INTO core.vendor_accounts (
                    vendor_account_id, vendor_id, tenant_id, kind, bank_code, bank_name,
                    account_number, account_name, status
                )
                VALUES (%s, %s, %s, 'bank_account', 'TCB', 'Techcombank', '1903999888777', 'CONG TY CA PHE MAU', 'verified')
                """,
                (vac_id, ven_id, TENANT_A),
            )
            conn.execute(
                """
                INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, content_type, received_at)
                VALUES (%s, %s, 'xml', %s, %s, 'application/xml', %s)
                """,
                (doc_id, TENANT_A, doc_sha, raw_xml, base_now),
            )
            conn.execute(
                """
                INSERT INTO core.invoices (
                    invoice_id, tenant_id, store_id, vendor_id, document_id, seller_tax_id,
                    symbol, number, number_norm, invoice_type, source, status, severity, total_vnd, due_on
                )
                VALUES (%s, %s, %s, %s, %s, '0999555444', '1C26TEV', '0000501', '501', 'goods', 'email', 'paid', 'green', 15000000, '2026-12-03')
                """,
                (inv_id, TENANT_A, store_a, ven_id, doc_id),
            )
            conn.execute(
                """
                INSERT INTO core.approvals (
                    approval_id, tenant_id, invoice_id, status, method, amount_vnd,
                    payee_account_id, channel, intent_hash, approver_user_id, created_at
                )
                VALUES (%s, %s, %s, 'consumed', 'single', 15000000, %s, 'bank_transfer', %s, %s, %s)
                """,
                (apv_id, TENANT_A, inv_id, vac_id, hashlib.sha256(b"ih_ev").hexdigest(), owner_a, base_now),
            )
            conn.execute(
                """
                INSERT INTO core.payment_intent_links (
                    payment_intent_id, tenant_id, invoice_id, approval_id, rail_txn_id, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (pi_id, TENANT_A, inv_id, apv_id, rail_txn, base_now),
            )

    gate_calls: list[tuple[str, str]] = []

    class _FakeGateEvidence:
        def get_intent(self, *, payment_intent_id: str, ticket_id: str):
            gate_calls.append((payment_intent_id, ticket_id))
            return {
                "payment_intent_id": payment_intent_id,
                "status": "settled",
                "channel": "bank_transfer",
                "amount_vnd": 15000000,
                "rail": {"rail_txn_id": rail_txn, "failure_code": None},
                "transfer_memo": "0999555444 · 1C26TEV · 0000501",
                "settled_at": base_now.isoformat(),
                "created_at": base_now.isoformat(),
            }

    class _MutableClock:
        def __init__(self, dt: datetime) -> None:
            self._dt = dt

        def now(self) -> datetime:
            return self._dt

        def set(self, dt: datetime) -> None:
            self._dt = dt

    clk = _MutableClock(base_now)
    client, sign_in = _make_console_client(console_db, clock=clk, gate_evidence_client=_FakeGateEvidence())
    op_h = sign_in(STAFF_OPERATOR)  # has support_agent + platform_admin
    rl_h = sign_in(STAFF_CHECKER)   # has risk_lead

    # 1. Missing ticket -> 403 TICKET_REQUIRED & logged
    r_missing = client.get(f"/console/evidence?rail_txn_id={rail_txn}", headers=op_h)
    assert r_missing.status_code == 403
    assert r_missing.json()["code"] == "TICKET_REQUIRED"

    # 2. Valid ticket lookup by rail_txn_id -> 200 masked chain & Gate called with X-Ticket-Id
    ticket = "CS-20261126-0001"
    r_ev = client.get(
        f"/console/evidence?rail_txn_id={rail_txn}",
        headers={**op_h, "X-Ticket-Id": ticket},
    )
    assert r_ev.status_code == 200, r_ev.text
    chain = r_ev.json()
    assert chain["ticket_id"] == ticket
    assert chain["tenant_ref"].startswith("ref_")
    assert TENANT_A not in chain["tenant_ref"]
    assert chain["invoice"]["seller_tax_id"] == "0999555444"
    assert chain["invoice"]["payee_account_masked"] == "****8777"
    assert "1903999888777" not in str(chain)
    assert "0909888777" not in str(chain)
    assert chain["payment_intent"]["rail_txn_id"] == rail_txn
    assert gate_calls == [(pi_id, ticket)]

    # 3. Lookup by invoice_ref also works
    r_ref = client.get(
        "/console/evidence?invoice_ref=0999555444:1C26TEV:0000501",
        headers={**op_h, "X-Ticket-Id": ticket},
    )
    assert r_ref.status_code == 200

    # 4. Document fetch with SAME ticket within 1h -> 200 masked XML + original sha256
    r_doc = client.get(
        f"/console/evidence/documents/{doc_id}",
        headers={**op_h, "X-Ticket-Id": ticket},
    )
    assert r_doc.status_code == 200, r_doc.text
    doc_body = r_doc.json()
    assert doc_body["sha256"] == doc_sha
    assert "0999555444" in doc_body["masked_text"]
    assert "1903999888777" not in doc_body["masked_text"]
    assert "0909888777" not in doc_body["masked_text"]
    assert "billing@caphe.vn" not in doc_body["masked_text"]

    # 5. Document fetch with DIFFERENT ticket -> 403 FORBIDDEN
    r_other = client.get(
        f"/console/evidence/documents/{doc_id}",
        headers={**op_h, "X-Ticket-Id": "CS-20261126-9999"},
    )
    assert r_other.status_code == 403

    # 6. Document fetch after 1 hour -> 403 FORBIDDEN (tested via real DB now() window)
    with seeded_db.connect() as conn:
        with conn.transaction():
            conn.execute(
                "UPDATE risk.evidence_document_grants SET granted_at = now() - INTERVAL '61 minutes' WHERE ticket_id = %s AND document_id = %s",
                (ticket, doc_id),
            )
    r_expired = client.get(
        f"/console/evidence/documents/{doc_id}",
        headers={**op_h, "X-Ticket-Id": ticket},
    )
    assert r_expired.status_code == 403

    # 6b. staff role CANNOT execute SECURITY DEFINER evidence functions; console_api checks staff_id & role
    with console_db.connect(role="staff") as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "SELECT risk.lookup_evidence_chain(%s, %s, 'rail_txn_id', %s, 'salt')",
                (STAFF_OPERATOR, ticket, rail_txn),
            )
        conn.rollback()
    with console_db.connect(role="staff") as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "SELECT * FROM risk.lookup_evidence_document(%s, %s, %s)",
                (STAFF_OPERATOR, ticket, doc_id),
            )
        conn.rollback()

    with console_db.connect() as conn:
        with pytest.raises(psycopg.errors.RaiseException, match="STAFF_FORBIDDEN"):
            conn.execute(
                "SELECT risk.lookup_evidence_chain('stf_spoofed', %s, 'rail_txn_id', %s, 'salt')",
                (ticket, rail_txn),
            )
        conn.rollback()
        sql_chain = conn.execute(
            "SELECT risk.lookup_evidence_chain(%s, %s, 'rail_txn_id', %s, 'salt') AS res",
            (STAFF_OPERATOR, ticket, rail_txn),
        ).fetchone()["res"]
        assert sql_chain["found"] is True
        assert sql_chain["invoice"]["seller_phone_masked"] == "***8777"
        assert sql_chain["invoice"]["payee_account_masked"] == "****8777"
        assert all("reason_masked" not in f for f in sql_chain["findings"])
        sql_doc = conn.execute(
            "SELECT * FROM risk.lookup_evidence_document(%s, %s, %s)",
            (STAFF_OPERATOR, ticket, doc_id),
        ).fetchone()
        assert sql_doc["allowed"] is True
        assert "raw_bytes" not in sql_doc
        assert sql_doc["seller_phone_masked"] == "***8777"

    # 6c. Merchant CANNOT insert rail_txn_id into core.payment_intent_links
    with seeded_db.connect() as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SET LOCAL ROLE merchant")
            conn.execute("SELECT set_config('app.tenant_id', %s, true)", (TENANT_A,))
            conn.execute(
                """
                INSERT INTO core.payment_intent_links (payment_intent_id, tenant_id, invoice_id, approval_id, rail_txn_id, created_at)
                VALUES (%s, %s, %s, %s, 'SPOOFED_RAIL', now())
                """,
                (new_id("pi"), TENANT_A, inv_id, apv_id),
            )
        conn.rollback()

    # 7. Access log readable by RL and PA, contains ok and refused entries
    r_log_rl = client.get(f"/console/access-log?ticket_id={ticket}", headers=rl_h)
    assert r_log_rl.status_code == 200
    outcomes = [x["outcome"] for x in r_log_rl.json()["items"]]
    assert "ok" in outcomes
    assert "refused" in outcomes

    r_log_all = client.get("/console/access-log", headers=op_h)  # operator has PA
    assert r_log_all.status_code == 200
    assert len(r_log_all.json()["items"]) >= 6


@pytest.mark.db
def test_console_c3_evidence_unknown_vendor_ambiguous_ref_and_gate_error_rollback(
    seeded_db: Database,
    console_db: Database,
) -> None:
    """P1: unknown-vendor invoice does not 500; ambiguous invoice_ref returns 409; Gate error rolls back doc grant & logs error."""
    now = datetime(2026, 11, 26, 13, 0, tzinfo=VN_TZ)
    inv_unk = new_id("inv")
    doc_unk = new_id("doc")
    inv_dup1 = new_id("inv")
    doc_dup1 = new_id("doc")
    inv_dup2 = new_id("inv")
    doc_dup2 = new_id("doc")
    inv_err = new_id("inv")
    doc_err = new_id("doc")
    pi_err = new_id("pi")
    apv_err = new_id("apv")
    ven_err = new_id("ven")
    vac_err = new_id("vac")

    with seeded_db.connect() as conn:
        store_a = conn.execute("SELECT store_id FROM core.stores WHERE tenant_id = %s LIMIT 1", (TENANT_A,)).fetchone()["store_id"]
        store_b = conn.execute("SELECT store_id FROM core.stores WHERE tenant_id = %s LIMIT 1", (TENANT_B,)).fetchone()["store_id"]
        owner_a = conn.execute("SELECT user_id FROM core.users WHERE tenant_id = %s AND role = 'owner' LIMIT 1", (TENANT_A,)).fetchone()["user_id"]
        with conn.transaction():
            # Unknown vendor invoice (vendor_id IS NULL)
            conn.execute(
                "INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, received_at) VALUES (%s, %s, 'pdf', %s, %s, %s)",
                (doc_unk, TENANT_A, hashlib.sha256(b"unk_pdf").hexdigest(), b"%PDF-1.4", now),
            )
            conn.execute(
                """
                INSERT INTO core.invoices (
                    invoice_id, tenant_id, store_id, vendor_id, document_id, seller_tax_id,
                    symbol, number, number_norm, invoice_type, source, status, severity, total_vnd, due_on
                )
                VALUES (%s, %s, %s, NULL, %s, '0999000111', '1C26TUK', '0000601', '601', 'goods', 'upload', 'blocked', 'red', 3000000, '2026-12-03')
                """,
                (inv_unk, TENANT_A, store_a, doc_unk),
            )
            # Ambiguous invoice_ref across Tenant A & Tenant B
            conn.execute(
                "INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, received_at) VALUES (%s, %s, 'xml', %s, %s, %s), (%s, %s, 'xml', %s, %s, %s)",
                (doc_dup1, TENANT_A, hashlib.sha256(b"dup1").hexdigest(), b"<HDon/>", now, doc_dup2, TENANT_B, hashlib.sha256(b"dup2").hexdigest(), b"<HDon/>", now),
            )
            conn.execute(
                """
                INSERT INTO core.invoices (
                    invoice_id, tenant_id, store_id, vendor_id, document_id, seller_tax_id,
                    symbol, number, number_norm, invoice_type, source, status, severity, total_vnd, due_on
                )
                VALUES (%s, %s, %s, NULL, %s, '0999222333', '1C26TDP', '0000701', '701', 'goods', 'email', 'pending_approval', 'yellow', 4000000, '2026-12-03'),
                       (%s, %s, %s, NULL, %s, '0999222333', '1C26TDP', '0000701', '701', 'goods', 'email', 'pending_approval', 'yellow', 4000000, '2026-12-03')
                """,
                (inv_dup1, TENANT_A, store_a, doc_dup1, inv_dup2, TENANT_B, store_b, doc_dup2),
            )
            # Invoice with payment_intent_id to test Gate 503 rollback
            conn.execute(
                "INSERT INTO core.vendors (vendor_id, tenant_id, name, tax_id, phone_on_file, status, created_at) VALUES (%s, %s, 'NCC GateErr', '0999333444', '0900444555', 'active', %s)",
                (ven_err, TENANT_A, now),
            )
            conn.execute(
                "INSERT INTO core.vendor_accounts (vendor_account_id, vendor_id, tenant_id, kind, bank_code, bank_name, account_number, account_name, status) VALUES (%s, %s, %s, 'bank_account', 'VCB', 'VCB', '5566778899', 'NCC ERR', 'verified')",
                (vac_err, ven_err, TENANT_A),
            )
            conn.execute(
                "INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, received_at) VALUES (%s, %s, 'xml', %s, %s, %s)",
                (doc_err, TENANT_A, hashlib.sha256(b"err_xml").hexdigest(), b"<HDon/>", now),
            )
            conn.execute(
                """
                INSERT INTO core.invoices (
                    invoice_id, tenant_id, store_id, vendor_id, document_id, seller_tax_id,
                    symbol, number, number_norm, invoice_type, source, status, severity, total_vnd, due_on
                )
                VALUES (%s, %s, %s, %s, %s, '0999333444', '1C26TER', '0000801', '801', 'goods', 'email', 'paid', 'green', 3000000, '2026-12-03')
                """,
                (inv_err, TENANT_A, store_a, ven_err, doc_err),
            )
            conn.execute(
                "INSERT INTO core.approvals (approval_id, tenant_id, invoice_id, status, method, amount_vnd, payee_account_id, channel, intent_hash, approver_user_id, created_at) VALUES (%s, %s, %s, 'consumed', 'single', 3000000, %s, 'bank_transfer', %s, %s, %s)",
                (apv_err, TENANT_A, inv_err, vac_err, hashlib.sha256(b"ih_err").hexdigest(), owner_a, now),
            )
            conn.execute(
                "INSERT INTO core.payment_intent_links (payment_intent_id, tenant_id, invoice_id, approval_id, created_at) VALUES (%s, %s, %s, %s, %s)",
                (pi_err, TENANT_A, inv_err, apv_err, now),
            )

    from core.shared.errors import ProblemError

    class _FailGate:
        def get_intent(self, **_kwargs):
            raise ProblemError(503, "UPSTREAM_UNAVAILABLE", "Gate down", "Payment Gate tạm thời không phản hồi.")

    client, sign_in = _make_console_client(console_db, clock=FixedClock(now), gate_evidence_client=_FailGate())
    op_h = sign_in(STAFF_OPERATOR)
    rl_h = sign_in(STAFF_CHECKER)
    ticket = "CS-20261126-0099"

    # 1. Unknown-vendor invoice lookup by invoice_ref -> 200 (not 500!) & PDF document returns masked-unavailable text
    r_unk = client.get("/console/evidence?invoice_ref=0999000111:1C26TUK:0000601", headers={**op_h, "X-Ticket-Id": ticket})
    assert r_unk.status_code == 200, r_unk.text
    assert r_unk.json()["invoice"]["seller_tax_id"] == "không xác minh được"  # no vendor registry entry: MST from the XML is not trusted

    r_pdf = client.get(f"/console/evidence/documents/{doc_unk}", headers={**op_h, "X-Ticket-Id": ticket})
    assert r_pdf.status_code == 200
    assert "Bản tóm tắt hồ sơ hóa đơn hiện tại" in r_pdf.json()["masked_text"]
    assert "SHA-256 tệp gốc" in r_pdf.json()["masked_text"]

    # 2. Ambiguous invoice_ref -> 409
    r_amb = client.get("/console/evidence?invoice_ref=0999222333:1C26TDP:0000701", headers={**op_h, "X-Ticket-Id": ticket})
    assert r_amb.status_code == 409

    # 3. Gate 503 on payment_intent_id lookup -> 503, doc grant rolled back, access_log records outcome='error'
    ticket_err = "CS-20261126-0088"
    r_gate_err = client.get(f"/console/evidence?payment_intent_id={pi_err}", headers={**op_h, "X-Ticket-Id": ticket_err})
    assert r_gate_err.status_code == 503

    r_doc_denied = client.get(f"/console/evidence/documents/{doc_err}", headers={**op_h, "X-Ticket-Id": ticket_err})
    assert r_doc_denied.status_code == 403

    r_log = client.get(f"/console/access-log?ticket_id={ticket_err}", headers=rl_h)
    assert r_log.status_code == 200
    assert any(item["outcome"] == "error" for item in r_log.json()["items"])
    assert len([item for item in r_log.json()["items"] if item["ticket_id"] == ticket_err]) == 2  # 1 evidence_chain + 1 evidence_document


@pytest.mark.db
def test_console_c3_round2_withdraw_idempotency_and_worker_invariants(
    seeded_db: Database,
    console_db: Database,
) -> None:
    """Covers L (:withdraw & pending_checker_count), J/K (SIMO list_ref & idempotency), G/I (paying + gate evaluate), H (overlapping cross_alert)."""
    from core.entrypoints.worker import (
        _handle_cross_alert_withdrawn,
        _handle_hard_block_applied,
    )
    from core.tools.adapters.http_gate import GateEvaluation

    now = datetime(2026, 11, 26, 14, 0, tzinfo=VN_TZ)
    simo_calls: list[str] = []

    class _SimoStrict:
        def check_indicator(self, *, kind: str, value_hash: str) -> dict[str, Any]:
            simo_calls.append(value_hash)
            if value_hash.startswith("bad"):
                return {"listed": True, "list_ref": ""}
            return {"listed": True, "list_ref": "SIMO-OFFICIAL-999"}

    ind_ok = new_id("ind")
    ind_bad = new_id("ind")
    with seeded_db.connect() as conn:
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO risk.indicators (indicator_id, kind, value_hash, first_seen_at)
                VALUES (%s, 'account_hash', %s, %s), (%s, 'account_hash', %s, %s)
                """,
                (ind_ok, "1" * 64, now, ind_bad, "bad" + "0" * 61, now),
            )

    client, sign_in = _make_console_client(console_db, clock=FixedClock(now), simo_checker=_SimoStrict())
    op_h = sign_in(STAFF_OPERATOR)
    rl_h = sign_in(STAFF_CHECKER)

    r_case = client.post(
        "/console/cases",
        headers={**op_h, "Idempotency-Key": "r2-case"},
        json={"summary": "R2 withdraw test", "alert_ids": []},
    )
    assert r_case.status_code == 201
    case_id = r_case.json()["case_id"]

    # J: SIMO returns empty list_ref -> 422 NOT_ON_OFFICIAL_LIST
    r_empty_ref = client.post(
        f"/console/cases/{case_id}/actions",
        headers={**op_h, "Idempotency-Key": "r2-empty-ref"},
        json={"type": "propose_hard_block", "payload": {"indicator_ids": [ind_bad], "list_ref": "MANUAL-OVERRIDE"}},
    )
    assert r_empty_ref.status_code == 422
    assert any(e["code"] == "NOT_ON_OFFICIAL_LIST" for e in r_empty_ref.json().get("errors", []))

    # K: idempotency replay returns cached result BEFORE calling SIMO again
    simo_calls.clear()
    r_prop = client.post(
        f"/console/cases/{case_id}/actions",
        headers={**op_h, "Idempotency-Key": "r2-prop-1"},
        json={"type": "propose_hard_block", "payload": {"indicator_ids": [ind_ok], "list_ref": "USER-TYPED"}},
    )
    assert r_prop.status_code == 201
    assert r_prop.json()["payload"]["list_ref"] == "SIMO-OFFICIAL-999"
    assert len(simo_calls) == 1

    r_prop_replay = client.post(
        f"/console/cases/{case_id}/actions",
        headers={**op_h, "Idempotency-Key": "r2-prop-1"},
        json={"type": "propose_hard_block", "payload": {"indicator_ids": [ind_ok], "list_ref": "USER-TYPED"}},
    )
    assert r_prop_replay.status_code == 201
    assert len(simo_calls) == 1  # SIMO NOT called on replay!

    # L: pending_checker_count = 0 for maker (op_h), 1 for checker (rl_h)
    r_list_op = client.get("/console/cases", headers=op_h)
    op_case = next(c for c in r_list_op.json()["items"] if c["case_id"] == case_id)
    assert op_case["pending_action_count"] == 1
    assert op_case["pending_checker_count"] == 0

    r_list_rl = client.get("/console/cases", headers=rl_h)
    rl_case = next(c for c in r_list_rl.json()["items"] if c["case_id"] == case_id)
    assert rl_case["pending_checker_count"] == 1

    # L: maker withdraws own proposal -> status='withdrawn' -> case can be closed
    act_id = r_prop.json()["action_id"]
    r_wd = client.post(
        f"/console/case-actions/{act_id}:withdraw",
        headers={**op_h, "Idempotency-Key": "r2-wd-1"},
        json={"note": "Tự rút đề xuất nhầm"},
    )
    assert r_wd.status_code == 200
    assert r_wd.json()["status"] == "withdrawn"

    r_close = client.post(
        f"/console/cases/{case_id}:close",
        headers={**op_h, "Idempotency-Key": "r2-close"},
        json={"note": "Đóng sau khi rút đề xuất"},
    )
    assert r_close.status_code == 200
    assert r_close.json()["status"] == "closed"

    # G & I: hard_block.applied asks Gate evaluate_invoice and cancels authorized intent on paying invoice (never executing)
    ven_g = new_id("ven")
    vac_g = new_id("vac")
    doc_g = new_id("doc")
    inv_paying = new_id("inv")
    hb_g = new_id("hbk")
    from core.shared.hashing import hash_account_indicator, hash_tax_id_indicator

    acct_hash = hash_account_indicator("VCB", "9988776655")
    with seeded_db.connect() as conn:
        store_a = conn.execute("SELECT store_id FROM core.stores WHERE tenant_id = %s LIMIT 1", (TENANT_A,)).fetchone()["store_id"]
        with conn.transaction():
            conn.execute(
                "INSERT INTO core.vendors (vendor_id, tenant_id, name, tax_id, status, created_at) VALUES (%s, %s, 'NCC Paying', '0999777888', 'active', %s)",
                (ven_g, TENANT_A, now),
            )
            conn.execute(
                "INSERT INTO core.vendor_accounts (vendor_account_id, vendor_id, tenant_id, kind, bank_code, bank_name, account_number, account_name, status) VALUES (%s, %s, %s, 'bank_account', 'VCB', 'VCB', '9988776655', 'NCC PAYING', 'verified')",
                (vac_g, ven_g, TENANT_A),
            )
            conn.execute(
                "INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, received_at) VALUES (%s, %s, 'xml', %s, %s, %s)",
                (doc_g, TENANT_A, hashlib.sha256(b"paying").hexdigest(), b"<HDon/>", now),
            )
            conn.execute(
                """
                INSERT INTO core.invoices (
                    invoice_id, tenant_id, store_id, vendor_id, document_id, seller_tax_id,
                    symbol, number, number_norm, invoice_type, source, status, severity, total_vnd, due_on
                )
                VALUES (%s, %s, %s, %s, %s, '0999777888', '1C26TPG', '0000901', '901', 'goods', 'email', 'paying', 'green', 2000000, '2026-12-03')
                """,
                (inv_paying, TENANT_A, store_a, ven_g, doc_g),
            )

    eval_calls: list[str] = []
    cancelled_pis: list[str] = []
    executing_invoice_ids: set[str] = set()

    class _FakeGateForHb:
        def evaluate_invoice(self, *, invoice_id: str, tenant_id: str) -> GateEvaluation:
            eval_calls.append(invoice_id)
            return GateEvaluation(
                decision="allow",
                payee_account_id=vac_g if invoice_id == inv_paying or invoice_id in executing_invoice_ids else None,
                amount_vnd=2000000,
                channel="bank_transfer",
                intent_hash="ih_g",
                reasons=[],
                evaluated_at=now,
                allowed_methods=["single"],
                verification_required=False,
            )

        def list_intents(self, *, tenant_id: str, invoice_id: str, status: str | None = None) -> list[dict[str, Any]]:
            if invoice_id == inv_paying and status == "authorized":
                return [{"payment_intent_id": "pi_auth_1", "status": "authorized"}]
            if invoice_id in executing_invoice_ids:
                return [{"payment_intent_id": "pi_exec_1", "status": "executing"}] if status in (None, "executing") else []
            return []

        def cancel_intent(self, *, payment_intent_id: str, reason: str) -> dict[str, Any]:
            cancelled_pis.append(payment_intent_id)
            return {"payment_intent_id": payment_intent_id, "status": "cancelled"}

    with seeded_db.connect() as conn:
        with conn.transaction():
            _handle_hard_block_applied(
                conn,
                event={
                    "event_id": new_id("evt"),
                    "type": "hard_block.applied",
                    "data": {"hard_block_id": hb_g, "indicators": [{"kind": "account_hash", "value_hash": acct_hash}]},
                },
                gate_client=_FakeGateForHb(),  # type: ignore[arg-type]
                now=now,
            )
        inv_row = conn.execute("SELECT status FROM core.invoices WHERE invoice_id = %s", (inv_paying,)).fetchone()
        assert inv_row["status"] == "blocked"  # confirmed authorized cancel moves paying -> blocked
    assert inv_paying in eval_calls
    assert cancelled_pis == ["pi_auth_1"]

    # Item 1 (executing): paying invoice with NO authorized intent stays 'paying' (never touch executing)
    inv_exec = new_id("inv")
    doc_exec = new_id("doc")
    with seeded_db.connect() as conn:
        store_a = conn.execute("SELECT store_id FROM core.stores WHERE tenant_id = %s LIMIT 1", (TENANT_A,)).fetchone()["store_id"]
        with conn.transaction():
            conn.execute(
                "INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, received_at) VALUES (%s, %s, 'xml', %s, %s, %s)",
                (doc_exec, TENANT_A, hashlib.sha256(b"exec").hexdigest(), b"<HDon/>", now),
            )
            conn.execute(
                """
                INSERT INTO core.invoices (
                    invoice_id, tenant_id, store_id, vendor_id, document_id, seller_tax_id,
                    symbol, number, number_norm, invoice_type, source, status, severity, total_vnd, due_on
                )
                VALUES (%s, %s, %s, %s, %s, '0999777888', '1C26TEX', '0000903', '903', 'goods', 'email', 'paying', 'green', 2000000, '2026-12-03')
                """,
                (inv_exec, TENANT_A, store_a, ven_g, doc_exec),
            )
    executing_invoice_ids.add(inv_exec)
    cancels_before_exec = len(cancelled_pis)
    with seeded_db.connect() as conn:
        with conn.transaction():
            _handle_hard_block_applied(
                conn,
                event={
                    "event_id": new_id("evt"),
                    "type": "hard_block.applied",
                    "data": {"hard_block_id": hb_g, "indicators": [{"kind": "account_hash", "value_hash": acct_hash}]},
                },
                gate_client=_FakeGateForHb(),  # type: ignore[arg-type]
                now=now,
            )
        exec_row = conn.execute("SELECT status FROM core.invoices WHERE invoice_id = %s", (inv_exec,)).fetchone()
        assert exec_row["status"] == "paying"
    assert inv_exec in eval_calls  # it matched the hard block, so the executing branch really ran
    assert len(cancelled_pis) == cancels_before_exec  # executing intents are never cancelled

    # Item 2: transient failure on create_case_action does NOT strand idempotency key in 409
    simo_flaky_fail = True

    class _FlakySimo:
        def check_indicator(self, *, kind: str, value_hash: str) -> dict[str, Any]:
            if simo_flaky_fail:
                return {"listed": False, "list_ref": ""}
            return {"listed": True, "list_ref": "SIMO-RECOVERED-1"}

    flaky_client, flaky_sign_in = _make_console_client(console_db, clock=FixedClock(now), simo_checker=_FlakySimo())
    flaky_op = flaky_sign_in(STAFF_OPERATOR)
    r_flaky_case = flaky_client.post(
        "/console/cases",
        headers={**flaky_op, "Idempotency-Key": "flaky-case"},
        json={"summary": "Flaky SIMO case", "alert_ids": []},
    )
    assert r_flaky_case.status_code == 201
    fcase_id = r_flaky_case.json()["case_id"]
    r_fail = flaky_client.post(
        f"/console/cases/{fcase_id}/actions",
        headers={**flaky_op, "Idempotency-Key": "flaky-retry-key"},
        json={"type": "propose_hard_block", "payload": {"indicator_ids": [ind_ok], "list_ref": "X"}},
    )
    assert r_fail.status_code == 422
    simo_flaky_fail = False
    r_retry_ok = flaky_client.post(
        f"/console/cases/{fcase_id}/actions",
        headers={**flaky_op, "Idempotency-Key": "flaky-retry-key"},
        json={"type": "propose_hard_block", "payload": {"indicator_ids": [ind_ok], "list_ref": "X"}},
    )
    assert r_retry_ok.status_code == 201  # NOT 409!

    # Item 3: bound active approval uses its payee WITHOUT calling evaluate_invoice; unbound 5xx leaves outbox unacked
    from psycopg.types.json import Jsonb
    from core.tools.ports import UpstreamToolError

    eval_bound_calls: list[str] = []

    class _FailEvalGate:
        def evaluate_invoice(self, *, invoice_id: str, tenant_id: str) -> GateEvaluation:
            eval_bound_calls.append(invoice_id)
            raise UpstreamToolError("UPSTREAM_UNAVAILABLE", "Gate down")

        def list_intents(self, *, tenant_id: str, invoice_id: str, status: str | None = None) -> list[dict[str, Any]]:
            return []

        def cancel_intent(self, *, payment_intent_id: str, reason: str) -> dict[str, Any]:
            return {}

    evt_unacked = new_id("evt")
    with seeded_db.connect() as conn:
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO core.outbox (event_id, type, schema_version, occurred_at, tenant_id, trace_id, data)
                VALUES (%s, 'hard_block.applied', 1, %s, NULL, NULL, %s)
                """,
                (evt_unacked, now, Jsonb({"hard_block_id": hb_g, "indicators": [{"kind": "account_hash", "value_hash": acct_hash}]})),
            )
        process_core_outbox_once(conn, gate_client=_FailEvalGate(), clock=FixedClock(now))  # type: ignore[arg-type]
        rec = conn.execute("SELECT 1 FROM core.outbox_receipts WHERE event_id = %s", (evt_unacked,)).fetchone()
        assert rec is None  # left unacked for retry!
        assert inv_exec in eval_bound_calls

    # Item 4: invalid MST/symbol/number in DB returns 'không xác minh được'
    inv_badfmt = new_id("inv")
    doc_badfmt = new_id("doc")
    with seeded_db.connect() as conn:
        store_a = conn.execute("SELECT store_id FROM core.stores WHERE tenant_id = %s LIMIT 1", (TENANT_A,)).fetchone()["store_id"]
        with conn.transaction():
            conn.execute(
                "INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, received_at) VALUES (%s, %s, 'xml', %s, %s, %s)",
                (doc_badfmt, TENANT_A, hashlib.sha256(b"badfmt").hexdigest(), b"<HDon/>", now),
            )
            conn.execute(
                """
                INSERT INTO core.invoices (
                    invoice_id, tenant_id, store_id, vendor_id, document_id, seller_tax_id,
                    symbol, number, number_norm, invoice_type, source, status, severity, total_vnd, due_on
                )
                VALUES (%s, %s, %s, NULL, %s, 'BAD_MST', '<script>', 'ABC', 'ABC', 'goods', 'email', 'blocked', 'red', 100000, '2026-12-03')
                """,
                (inv_badfmt, TENANT_A, store_a, doc_badfmt),
            )
            conn.execute(
                "INSERT INTO risk.evidence_document_grants (ticket_id, document_id, invoice_id, granted_at) VALUES ('CS-20261126-7777', %s, %s, now()) ON CONFLICT DO NOTHING",
                (doc_badfmt, inv_badfmt),
            )
    with console_db.connect() as conn:
        with conn.transaction():
            bad_doc = conn.execute(
                "SELECT * FROM risk.lookup_evidence_document(%s, 'CS-20261126-7777', %s)",
                (STAFF_OPERATOR, doc_badfmt),
            ).fetchone()
            assert bad_doc["seller_tax_id"] == "không xác minh được"
            assert bad_doc["symbol"] == "không xác minh được"
            assert bad_doc["invoice_number"] == "không xác minh được"

    # Item 7: multi-indicator hard_block stores per-indicator list_ref
    ind_a = new_id("ind")
    ind_b = new_id("ind")
    with seeded_db.connect() as conn:
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO risk.indicators (indicator_id, kind, value_hash, first_seen_at)
                VALUES (%s, 'account_hash', %s, %s), (%s, 'account_hash', %s, %s)
                """,
                (ind_a, "a1" * 32, now, ind_b, "b2" * 32, now),
            )

    class _MultiListSimo:
        def check_indicator(self, *, kind: str, value_hash: str) -> dict[str, Any]:
            if value_hash.startswith("a1"):
                return {"listed": True, "list_ref": "SIMO-LIST-A"}
            return {"listed": True, "list_ref": "SIMO-LIST-B"}

    m_client, m_sign_in = _make_console_client(console_db, clock=FixedClock(now), simo_checker=_MultiListSimo())
    m_op = m_sign_in(STAFF_OPERATOR)
    m_rl = m_sign_in(STAFF_CHECKER)
    r_mc = m_client.post("/console/cases", headers={**m_op, "Idempotency-Key": "mc-1"}, json={"summary": "Multi list", "alert_ids": []})
    mc_id = r_mc.json()["case_id"]
    r_ma = m_client.post(
        f"/console/cases/{mc_id}/actions",
        headers={**m_op, "Idempotency-Key": "ma-1"},
        json={"type": "propose_hard_block", "payload": {"indicator_ids": [ind_a, ind_b], "list_ref": "X"}},
    )
    assert r_ma.status_code == 201
    ma_id = r_ma.json()["action_id"]
    r_map = m_client.post(f"/console/case-actions/{ma_id}:approve", headers={**m_rl, "Idempotency-Key": "map-1"})
    assert r_map.status_code == 200
    with seeded_db.connect() as conn:
        hb_row = conn.execute("SELECT list_ref, indicator_list_refs FROM risk.hard_blocks WHERE case_action_id = %s", (ma_id,)).fetchone()
        assert hb_row["indicator_list_refs"] == {ind_a: "SIMO-LIST-A", ind_b: "SIMO-LIST-B"}
        assert "SIMO-LIST-A" in hb_row["list_ref"] and "SIMO-LIST-B" in hb_row["list_ref"]

    # H: overlapping cross_alert.withdrawn invalidates finding from withdrawn alert even when another alert still matches
    ca_1 = new_id("cal")
    ca_2 = new_id("cal")
    inv_ov = new_id("inv")
    doc_ov = new_id("doc")
    fnd_1 = new_id("fnd")
    fnd_2 = new_id("fnd")
    tax_ov = "0999666555"
    tax_hash_ov = hash_tax_id_indicator(tax_ov)
    with seeded_db.connect() as conn:
        store_a = conn.execute("SELECT store_id FROM core.stores WHERE tenant_id = %s LIMIT 1", (TENANT_A,)).fetchone()["store_id"]
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO risk.cross_alerts (cross_alert_id, indicator_kind, value_hash, published_by, status, published_at)
                VALUES (%s, 'tax_id', %s, %s, 'published', %s),
                       (%s, 'tax_id', %s, %s, 'published', %s)
                """,
                (ca_1, tax_hash_ov, STAFF_OPERATOR, now, ca_2, tax_hash_ov, STAFF_OPERATOR, now),
            )
            conn.execute(
                "INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, received_at) VALUES (%s, %s, 'xml', %s, %s, %s)",
                (doc_ov, TENANT_A, hashlib.sha256(b"ov").hexdigest(), b"<HDon/>", now),
            )
            conn.execute(
                """
                INSERT INTO core.invoices (
                    invoice_id, tenant_id, store_id, vendor_id, document_id, seller_tax_id,
                    symbol, number, number_norm, invoice_type, source, status, severity, reason_codes, total_vnd, due_on
                )
                VALUES (%s, %s, %s, NULL, %s, %s, '1C26TOV', '0000902', '902', 'goods', 'email', 'pending_approval', 'yellow', ARRAY['CROSS_ALERT_HIT'], 1000000, '2026-12-03')
                """,
                (inv_ov, TENANT_A, store_a, doc_ov, tax_ov),
            )
            conn.execute(
                """
                INSERT INTO core.findings (
                    finding_id, tenant_id, job_id, invoice_id, attempt, bot_id,
                    bot_version, skill_version, prompt_hash, severity, severity_reported,
                    reason_codes, reason, evidence, provenance, created_at
                )
                VALUES (%s, %s, NULL, %s, 0, 'system', 1, 1, %s, 'yellow', 'yellow', ARRAY['CROSS_ALERT_HIT'], '{"text":"ca1"}'::jsonb, '[]'::jsonb, 'trusted', %s),
                       (%s, %s, NULL, %s, 0, 'system', 1, 1, %s, 'yellow', 'yellow', ARRAY['CROSS_ALERT_HIT'], '{"text":"ca2"}'::jsonb, '[]'::jsonb, 'trusted', %s)
                """,
                (fnd_1, TENANT_A, inv_ov, f"cross-alert:{ca_1}", now, fnd_2, TENANT_A, inv_ov, f"cross-alert:{ca_2}", now),
            )
            conn.execute("UPDATE risk.cross_alerts SET status = 'withdrawn', withdrawn_at = %s WHERE cross_alert_id = %s", (now, ca_1))
            _handle_cross_alert_withdrawn(
                conn,
                event={"event_id": new_id("evt"), "type": "cross_alert.withdrawn", "data": {"cross_alert_id": ca_1}},
                now=now,
            )
        f1 = conn.execute("SELECT superseded FROM core.findings WHERE finding_id = %s", (fnd_1,)).fetchone()
        f2 = conn.execute("SELECT superseded FROM core.findings WHERE finding_id = %s", (fnd_2,)).fetchone()
        inv_ov_row = conn.execute("SELECT status FROM core.invoices WHERE invoice_id = %s", (inv_ov,)).fetchone()
        assert f1["superseded"] is True
        assert f2["superseded"] is False
        assert inv_ov_row["status"] == "pending_approval"  # still covered by ca_2


def _seed_hard_block_vendor(conn, *, now: datetime, bank_account: str) -> tuple[str, str, str]:
    store = conn.execute("SELECT store_id FROM core.stores WHERE tenant_id = %s LIMIT 1", (TENANT_A,)).fetchone()["store_id"]
    ven, vac = new_id("ven"), new_id("vac")
    conn.execute(
        "INSERT INTO core.vendors (vendor_id, tenant_id, name, tax_id, status, created_at) VALUES (%s, %s, 'NCC HB', %s, 'active', %s)",
        (ven, TENANT_A, "03" + bank_account[-8:], now),
    )
    conn.execute(
        "INSERT INTO core.vendor_accounts (vendor_account_id, vendor_id, tenant_id, kind, bank_code, bank_name, account_number, account_name, status) VALUES (%s, %s, %s, 'bank_account', 'VCB', 'VCB', %s, 'NCC HB', 'verified')",
        (vac, ven, TENANT_A, bank_account),
    )
    return store, ven, vac


def _seed_hb_invoice(conn, *, invoice_id: str, store: str, vendor: str, status: str, now: datetime) -> None:
    doc = new_id("doc")
    conn.execute(
        "INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, received_at) VALUES (%s, %s, 'xml', %s, %s, %s)",
        (doc, TENANT_A, hashlib.sha256(invoice_id.encode()).hexdigest(), b"<HDon/>", now),
    )
    conn.execute(
        """
        INSERT INTO core.invoices (
            invoice_id, tenant_id, store_id, vendor_id, document_id,
            symbol, number, number_norm, invoice_type, source, status, severity, total_vnd, due_on
        )
        VALUES (%s, %s, %s, %s, %s, '1C26THB', %s, %s, 'goods', 'email', %s, 'green', 1000000, '2026-12-03')
        """,
        (invoice_id, TENANT_A, store, vendor, doc, invoice_id[-7:], invoice_id[-7:], status),
    )


@pytest.mark.db
def test_hard_block_converges_when_a_later_invoice_fails_and_on_redelivery(seeded_db: Database, worker_db: Database) -> None:
    """Finding 1: each invoice commits on its own; a cancel already durable in Gate still blocks on redelivery."""
    from psycopg.types.json import Jsonb

    from core.tools.adapters.http_gate import GateEvaluation
    from core.tools.ports import UpstreamToolError

    now = datetime(2026, 11, 26, 15, 0, tzinfo=VN_TZ)
    acct = "7700" + new_id("x")[-6:]
    inv_1, inv_2, inv_3 = (f"inv_hbconv{suffix}{new_id('x')[-6:]}" for suffix in ("A", "B", "C"))
    with seeded_db.connect() as conn:
        with conn.transaction():
            store, ven, vac = _seed_hard_block_vendor(conn, now=now, bank_account=acct)
            for inv in (inv_1, inv_2, inv_3):
                _seed_hb_invoice(conn, invoice_id=inv, store=store, vendor=ven, status="paying", now=now)
            evt = new_id("evt")
            conn.execute(
                "INSERT INTO core.outbox (event_id, type, schema_version, occurred_at, tenant_id, trace_id, data) VALUES (%s, 'hard_block.applied', 1, %s, NULL, NULL, %s)",
                (evt, now, Jsonb({"hard_block_id": new_id("hbk"), "indicators": [{"kind": "account_hash", "value_hash": hash_account_indicator("VCB", acct)}]})),
            )

    gate_intents = {inv: {"payment_intent_id": f"pi_{inv}", "status": "authorized"} for inv in (inv_1, inv_2, inv_3)}
    fail_once = {"readback": {inv_1}, "cancel": {inv_2}}

    class _Gate:
        def evaluate_invoice(self, *, invoice_id: str, tenant_id: str) -> GateEvaluation:
            return GateEvaluation(
                decision="allow", payee_account_id=vac, amount_vnd=1000000, channel="bank_transfer",
                intent_hash="ih", reasons=[], evaluated_at=now, allowed_methods=["single"], verification_required=False,
            )

        def list_intents(self, *, tenant_id: str, invoice_id: str, status: str | None = None) -> list[dict]:
            intent = gate_intents.get(invoice_id)
            if intent is None:
                return []
            if status is None and invoice_id in fail_once["readback"]:
                fail_once["readback"].discard(invoice_id)  # cancel is durable in Gate, Core must roll back
                raise UpstreamToolError("UPSTREAM_UNAVAILABLE", "readback down")
            return [dict(intent)] if status in (None, intent["status"]) else []

        def cancel_intent(self, *, payment_intent_id: str, reason: str) -> dict:
            inv = payment_intent_id.removeprefix("pi_")
            if inv in fail_once["cancel"]:
                fail_once["cancel"].discard(inv)
                raise UpstreamToolError("UPSTREAM_UNAVAILABLE", "cancel down")
            if gate_intents[inv]["status"] != "authorized":
                return {"status": 409, "code": "INVALID_STATE"}
            gate_intents[inv]["status"] = "expired"
            return {"payment_intent_id": payment_intent_id, "status": "expired"}

    def statuses(conn) -> dict[str, str]:
        rows = conn.execute(
            "SELECT invoice_id, status FROM core.invoices WHERE invoice_id = ANY(%s)", ([inv_1, inv_2, inv_3],)
        ).fetchall()
        return {r["invoice_id"]: r["status"] for r in rows}

    def acked(conn) -> bool:
        return conn.execute("SELECT 1 FROM core.outbox_receipts WHERE event_id = %s", (evt,)).fetchone() is not None

    with worker_db.connect() as conn:
        process_core_outbox_once(conn, _Gate(), clock=FixedClock(now))  # type: ignore[arg-type]
    with worker_db.connect() as conn:
        # inv_1 cancelled in Gate but rolled back in Core; inv_2 cancel failed; inv_3 independent and committed
        assert statuses(conn) == {inv_1: "paying", inv_2: "paying", inv_3: "blocked"}
        assert gate_intents[inv_1]["status"] == "expired"
        assert not acked(conn)
        process_core_outbox_once(conn, _Gate(), clock=FixedClock(now))  # type: ignore[arg-type]
    with worker_db.connect() as conn:
        assert statuses(conn) == {inv_1: "blocked", inv_2: "blocked", inv_3: "blocked"}
        assert acked(conn)


@pytest.mark.db
def test_hard_block_payee_ignores_links_of_superseded_approvals(seeded_db: Database) -> None:
    """Finding 2: an invoice back in pending_approval is matched on Gate's current payee, not an old intent link."""
    from core.entrypoints.worker import _handle_hard_block_applied
    from core.tools.adapters.http_gate import GateEvaluation

    now = datetime(2026, 11, 26, 15, 30, tzinfo=VN_TZ)
    old_acct = "6600" + new_id("x")[-6:]
    inv = new_id("inv")
    with seeded_db.connect() as conn:
        with conn.transaction():
            store, ven, vac_old = _seed_hard_block_vendor(conn, now=now, bank_account=old_acct)
            vac_new = new_id("vac")
            conn.execute(
                "INSERT INTO core.vendor_accounts (vendor_account_id, vendor_id, tenant_id, kind, bank_code, bank_name, account_number, account_name, status) VALUES (%s, %s, %s, 'bank_account', 'VCB', 'VCB', %s, 'NCC HB', 'verified')",
                (vac_new, ven, TENANT_A, old_acct[::-1]),
            )
            _seed_hb_invoice(conn, invoice_id=inv, store=store, vendor=ven, status="pending_approval", now=now)
            owner = conn.execute(
                "SELECT user_id FROM core.users WHERE tenant_id = %s AND role = 'owner' LIMIT 1", (TENANT_A,)
            ).fetchone()["user_id"]
            apv = new_id("apv")
            conn.execute(
                """
                INSERT INTO core.approvals (
                    approval_id, tenant_id, invoice_id, status, method, amount_vnd,
                    payee_account_id, channel, intent_hash, approver_user_id, created_at
                )
                VALUES (%s, %s, %s, 'superseded', 'single', 1000000, %s, 'bank_transfer', %s, %s, %s)
                """,
                (apv, TENANT_A, inv, vac_old, hashlib.sha256(apv.encode()).hexdigest(), owner, now),
            )
            conn.execute(
                "INSERT INTO core.payment_intent_links (payment_intent_id, tenant_id, invoice_id, approval_id) VALUES (%s, %s, %s, %s)",
                (new_id("pi"), TENANT_A, inv, apv),
            )

    evaluated: list[str] = []

    class _Gate:
        def evaluate_invoice(self, *, invoice_id: str, tenant_id: str) -> GateEvaluation:
            evaluated.append(invoice_id)
            return GateEvaluation(
                decision="allow", payee_account_id=vac_new, amount_vnd=1000000, channel="bank_transfer",
                intent_hash="ih", reasons=[], evaluated_at=now, allowed_methods=["single"], verification_required=False,
            )

        def list_intents(self, **_kwargs) -> list[dict]:
            return []

        def cancel_intent(self, **_kwargs) -> dict:
            return {}

    with seeded_db.connect() as conn:
        with conn.transaction():
            _handle_hard_block_applied(
                conn,
                event={
                    "event_id": new_id("evt"),
                    "type": "hard_block.applied",
                    "data": {"hard_block_id": new_id("hbk"), "indicators": [{"kind": "account_hash", "value_hash": hash_account_indicator("VCB", old_acct)}]},
                },
                gate_client=_Gate(),  # type: ignore[arg-type]
                now=now,
            )
        assert conn.execute("SELECT status FROM core.invoices WHERE invoice_id = %s", (inv,)).fetchone()["status"] == "pending_approval"
    assert inv in evaluated


@pytest.mark.db
def test_evidence_document_shows_only_registry_matched_tax_id_and_no_payee(
    seeded_db: Database, console_db: Database,
) -> None:
    """Findings 3 & 4: an XML MST field holding a phone is never echoed; the shared grant carries no payee."""
    now = datetime(2026, 11, 26, 16, 0, tzinfo=VN_TZ)
    ticket = "CS-20261126-4242"
    docs: dict[str, str] = {}
    with seeded_db.connect() as conn:
        with conn.transaction():
            store, ven, _vac = _seed_hard_block_vendor(conn, now=now, bank_account="5500" + new_id("x")[-6:])
            registry_mst = conn.execute("SELECT tax_id FROM core.vendors WHERE vendor_id = %s", (ven,)).fetchone()["tax_id"]
            for label, mst in (("phone", "0912345678"), ("registry", registry_mst)):
                inv = new_id("inv")
                _seed_hb_invoice(conn, invoice_id=inv, store=store, vendor=ven, status="paid", now=now)
                conn.execute("UPDATE core.invoices SET seller_tax_id = %s WHERE invoice_id = %s", (mst, inv))
                docs[label] = conn.execute("SELECT document_id FROM core.invoices WHERE invoice_id = %s", (inv,)).fetchone()["document_id"]
                conn.execute(
                    "INSERT INTO risk.evidence_document_grants (ticket_id, document_id, invoice_id, granted_at) VALUES (%s, %s, %s, now())",
                    (ticket, docs[label], inv),
                )
    with console_db.connect() as conn:
        with conn.transaction():
            phone_doc = conn.execute(
                "SELECT * FROM risk.lookup_evidence_document(%s, %s, %s)", (STAFF_OPERATOR, ticket, docs["phone"]),
            ).fetchone()
            registry_doc = conn.execute(
                "SELECT * FROM risk.lookup_evidence_document(%s, %s, %s)", (STAFF_OPERATOR, ticket, docs["registry"]),
            ).fetchone()
    assert phone_doc["seller_tax_id"] == "không xác minh được"
    assert "0912345678" not in str(dict(phone_doc))
    assert registry_doc["seller_tax_id"] == registry_mst
    assert "payee_account_masked" not in phone_doc


@pytest.mark.db
def test_evidence_audit_stores_fingerprint_for_unresolved_reference(seeded_db: Database, console_db: Database) -> None:
    """Finding 6: a well-formed but unknown reference is audited as an HMAC fingerprint, never the typed text."""
    client, sign_in = _make_console_client(console_db, clock=FixedClock(datetime(2026, 11, 26, 16, 30, tzinfo=VN_TZ)))
    ticket = "CS-20261126-5151"
    typed = "MOMOTYPEDREF0912345678"
    r = client.get(f"/console/evidence?rail_txn_id={typed}", headers={**sign_in(STAFF_OPERATOR), "X-Ticket-Id": ticket})
    assert r.status_code == 404, r.text
    with seeded_db.connect() as conn:
        rows = conn.execute("SELECT resource_id, outcome FROM risk.access_log WHERE ticket_id = %s", (ticket,)).fetchall()
    assert [row["outcome"] for row in rows] == ["not_found"]
    assert rows[0]["resource_id"].startswith("rail_txn_id:hmac_")
    assert typed not in rows[0]["resource_id"]


@pytest.mark.db
def test_evidence_audit_logs_canonical_id_for_found_chain_with_phone_in_mst(
    seeded_db: Database, console_db: Database,
) -> None:
    """A found chain looked up by an invoice_ref whose MST is a phone logs the invoice id, never the typed digits."""
    now = datetime(2026, 11, 26, 17, 0, tzinfo=VN_TZ)
    ticket = "CS-20261126-6161"
    phone = "0912345678"
    inv = new_id("inv")
    with seeded_db.connect() as conn:
        with conn.transaction():
            store, ven, _vac = _seed_hard_block_vendor(conn, now=now, bank_account="4400" + new_id("x")[-6:])
            _seed_hb_invoice(conn, invoice_id=inv, store=store, vendor=ven, status="paid", now=now)
            conn.execute("UPDATE core.invoices SET seller_tax_id = %s, number = '0006161', number_norm = '6161' WHERE invoice_id = %s", (phone, inv))
    client, sign_in = _make_console_client(console_db, clock=FixedClock(now))
    r = client.get(
        f"/console/evidence?invoice_ref={phone}:1C26THB:0006161",
        headers={**sign_in(STAFF_OPERATOR), "X-Ticket-Id": ticket},
    )
    assert r.status_code == 200, r.text
    assert r.json()["invoice"]["seller_tax_id"] == "không xác minh được"
    with seeded_db.connect() as conn:
        rows = conn.execute("SELECT resource_id FROM risk.access_log WHERE ticket_id = %s", (ticket,)).fetchall()
    assert [row["resource_id"] for row in rows] == [f"invoice_id:{inv}"]
    r_log = client.get(f"/console/access-log?ticket_id={ticket}", headers=sign_in(STAFF_CHECKER))
    assert r_log.status_code == 200, r_log.text
    assert r_log.json()["items"] and phone not in r_log.text
