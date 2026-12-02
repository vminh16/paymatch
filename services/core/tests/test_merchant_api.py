"""Tests for merchant-api (/m/*) demo slice: auth, upload, detail, approval-preview, step-up :approve, :reject, queue, SSE, notifications, demo:reset."""

from __future__ import annotations

import base64
import pathlib
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from paymatch_contracts import Job
from paymatch_contracts.merchant import MerchantInvoice

from conftest import TENANT_B

from core.entrypoints.internal_api import create_internal_app
from core.entrypoints.merchant_api import create_merchant_app
from core.persistence.db import Database, dsn_for_role
from core.risk.domain.aggregation import FRAUD_INDICATOR_REASON_CODES
from core.shared.clock import FixedClock
from core.shared.config import CoreSettings
from core.shared.hashing import action_hash, intent_hash_escrow, intent_hash_invoice, payload_hash_approval
from core.shared.ids import new_id
from core.shared.jwt_tokens import Ed25519KeyManager, StaticJwksVerifier
from core.tools.ports import GateEvaluation, UpstreamToolError

VN_TZ = timezone(timedelta(hours=7))
DEMO_DATA_DIR = pathlib.Path(__file__).resolve().parents[3] / "services" / "sim-world" / "data" / "demo"
DEMO_SEED_DIR = DEMO_DATA_DIR / "core_seed"

TENANT_A = "ten_01M88D3C06B97Y4G0S9W8BVKNG"
OWNER_A = "usr_01M885AXP309SER6BAC46N5FJT"
ACCOUNTANT_A = "usr_01M88KDM92WAXYR1VPJ05VGKVV"
STORE_MGR_1 = "usr_01M88101X8W8Q8V59W68115B7R"  # we'll look up a real store_manager from DB


class FakeIdentityProvider:
    """Signs momo_token and step-up auth_proof JWTs matching sim-world /sim/identity."""

    def __init__(self) -> None:
        self._priv = Ed25519PrivateKey.generate()
        self._pub = self._priv.public_key()
        raw = self._pub.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        self._x = base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
        self.kid = "test-idp-key-1"

    def jwks(self) -> dict[str, Any]:
        return {
            "keys": [
                {
                    "kty": "OKP",
                    "crv": "Ed25519",
                    "alg": "EdDSA",
                    "use": "sig",
                    "kid": self.kid,
                    "x": self._x,
                }
            ]
        }

    def issue_momo_token(
        self,
        user_id: str,
        tenant_id: str,
        *,
        iss: str = "sim-world",
        now_ts: int | None = None,
        exp_offset: int = 3600,
    ) -> str:
        now = int(time.time()) if now_ts is None else now_ts
        return jwt.encode(
            {
                "iss": iss,
                "aud": "paymatch",
                "sub": user_id,
                "tenant_id": tenant_id,
                "token_use": "momo_token",
                "iat": now,
                "exp": now + exp_offset,
                "jti": new_id("jti"),
            },
            self._priv,
            algorithm="EdDSA",
            headers={"kid": self.kid},
        )

    def issue_auth_proof(
        self,
        user_id: str,
        ah: str,
        *,
        jti: str | None = None,
        iss: str = "sim-world",
        amr: Any = None,
        now_ts: int | None = None,
        exp_offset: int = 300,
    ) -> str:
        now = int(time.time()) if now_ts is None else now_ts
        return jwt.encode(
            {
                "iss": iss,
                "aud": "paymatch",
                "sub": user_id,
                "action_hash": ah,
                "jti": jti or new_id("jti"),
                "iat": now,
                "exp": now + exp_offset,
                "amr": ["otp"] if amr is None else amr,
                "token_use": "auth_proof",
            },
            self._priv,
            algorithm="EdDSA",
            headers={"kid": self.kid},
        )


class StubGate:
    def __init__(
        self,
        *,
        db: Database,
        decision: str = "REQUIRE_APPROVAL",
        verification_required: bool = False,
        unavailable: bool = False,
    ) -> None:
        self._db = db
        self.decision = decision
        self.verification_required = verification_required
        self.unavailable = unavailable
        self.cancelled: list[tuple[str, str]] = []
        self.escrows: dict[str, dict[str, Any]] = {}

    def evaluate_invoice(self, *, invoice_id: str, tenant_id: str) -> GateEvaluation:
        if self.unavailable:
            raise UpstreamToolError("UPSTREAM_UNAVAILABLE", "Gate down")
        with self._db.connect() as conn:
            row = conn.execute(
                """
                SELECT i.invoice_id, i.total_vnd, i.vendor_id, i.verification_required, d.sha256
                FROM core.invoices i
                JOIN core.invoice_documents d ON d.document_id = i.document_id
                WHERE i.invoice_id = %s
                """,
                (invoice_id,),
            ).fetchone()
            va = conn.execute(
                """
                SELECT vendor_account_id FROM core.vendor_accounts
                WHERE tenant_id = %s AND vendor_id = %s AND status = 'verified'
                LIMIT 1
                """,
                (tenant_id, row["vendor_id"]),
            ).fetchone()
        payee_id = va["vendor_account_id"] if va else None
        amt = int(row["total_vnd"] or 0)
        ih = intent_hash_invoice(
            invoice_id=invoice_id,
            document_sha256=row["sha256"],
            payee_account_id=payee_id,
            amount_vnd=amt,
            channel="bank_transfer",
        )
        ver_req = self.verification_required or bool(row["verification_required"])
        return GateEvaluation(
            decision=self.decision,
            allowed_methods=["single"],
            verification_required=ver_req,
            intent_hash=ih,
            payee_account_id=payee_id,
            amount_vnd=amt,
            channel="bank_transfer",
            reasons=(
                [{"code": "BLOCKED_INVOICE", "layer": "hard_rule", "detail": "Blocked"}]
                if self.decision == "DENY"
                else []
            ),
            evaluated_at="2026-11-26T09:00:00+07:00",
        )

    def get_daily_budget(self, *, tenant_id: str, date_str: str):
        return {
            "date": date_str,
            "auto_pay_used_vnd": 0,
            "auto_pay_reserved_vnd": 0,
            "auto_pay_limit_vnd": 50_000_000,
            "total_paid_vnd": 0,
        }

    def create_intent(self, *, invoice_id: str, approval_id: str):
        return {"payment_intent_id": new_id("pi"), "status": "authorized"}

    def get_intent(self, *, payment_intent_id: str) -> dict[str, Any] | None:
        raise AssertionError(f"Unexpected Gate intent lookup: {payment_intent_id}")

    def execute_intent(self, *, payment_intent_id: str):
        return {"payment_intent_id": payment_intent_id, "status": "settled"}

    def cancel_intent(self, *, payment_intent_id: str, reason: str):
        self.cancelled.append((payment_intent_id, reason))
        return {"payment_intent_id": payment_intent_id, "status": "expired"}

    def list_intents(self, *, tenant_id: str, invoice_id: str | None = None, status: str | None = None):
        return []

    def evaluate_escrow(self, *, purchase_order_id: str, vendor_account_id: str, amount_vnd: int, tenant_id: str):
        return GateEvaluation(
            decision=self.decision,
            allowed_methods=["single"],
            verification_required=False,
            intent_hash=intent_hash_escrow(purchase_order_id, vendor_account_id, amount_vnd),
            payee_account_id=vendor_account_id,
            amount_vnd=amount_vnd,
            channel="escrow",
            reasons=[],
            evaluated_at="2026-11-26T09:00:00+07:00",
        )

    def create_escrow(self, *, approval_id: str, expires_on: str, tenant_id: str):
        with self._db.connect() as conn:  # Gate reads the committed approval
            apv = conn.execute("SELECT * FROM core.approvals WHERE approval_id = %s", (approval_id,)).fetchone()
        assert apv["status"] == "active" and apv["channel"] == "escrow"
        escrow = {
            "escrow_id": new_id("esc"), "purchase_order_id": apv["purchase_order_id"],
            "vendor_account_id": apv["payee_account_id"], "amount_vnd": apv["amount_vnd"], "status": "held",
            "source_invoice_id": apv["source_invoice_id"], "release_invoice_id": None, "goods_receipt_id": None,
            "expires_on": expires_on, "created_at": "2026-11-26T09:00:00+07:00", "released_at": None, "refunded_at": None,
        }
        self.escrows[escrow["escrow_id"]] = escrow
        return escrow

    def get_escrow(self, *, escrow_id: str):
        return self.escrows.get(escrow_id)

    def reset_demo(self, *, check_only: bool = False) -> None:
        pass


class StubSim:
    def reset_scenario(self, *, dataset: str = "demo", seed: int = 42, empty_inbox: bool = False, living_demo: bool = False):
        return {"loaded_at": "2026-11-26T08:00:00+07:00", "counts": {
            "scenarios": 49, "living_documents": 18, "delivered_inbox_messages": 14, "delivered_bills": 4, "delivered_chat_messages": 2}}

    def __getattr__(self, name: str):
        raise AssertionError(f"Unexpected sim call: {name}")


def _complete_cups_job(db: Database, job_id: str, clock: FixedClock) -> None:
    """Helper: run internal-api job claim -> procurement price_check -> :complete so invoice becomes yellow pending_approval."""
    cfg = CoreSettings(database_url=db.dsn, internal_agent_service_key="k")
    iapp = create_internal_app(cfg, db=db, sim_world=StubSim(), gate_client=StubGate(db=db), clock=clock)
    ic = TestClient(iapp)
    hdr = {"X-Service-Key": "k"}

    claimed = ic.post("/internal/jobs:claim", json={"worker_id": "w1"}, headers=hdr).json()
    assert claimed["job_id"] == job_id
    sess = ic.post(
        f"/internal/jobs/{job_id}/session",
        json={"worker_id": "w1", "attempt": 1},
        headers=hdr,
    ).json()
    proc_tok = next(b["capability_token"] for b in sess["bots"] if b["bot_id"] == "procurement")
    phdr = {"Authorization": f"Bearer {proc_tok}"}

    inv_res = ic.post("/internal/tools/invoices:invoke", json={"input": {}}, headers=phdr).json()
    ic.post("/internal/tools/vendor_contracts:invoke", json={"input": {}}, headers=phdr)
    line_id = inv_res["data"]["invoices"][0]["lines"][0]["line_id"]
    pc = ic.post(
        "/internal/tools/price_check:invoke",
        json={"input": {"mappings": [{"line_id": line_id, "sku": "CUP-PP500-1000"}]}},
        headers=phdr,
    ).json()
    ic.post(
        f"/internal/jobs/{job_id}/findings",
        json={
            "bot_id": "procurement",
            "bot_version": 1,
            "skill_version": 1,
            "prompt_hash": "sha256:p",
            "severity_reported": "yellow",
            "reason_codes": ["PACK_SIZE_CHANGED", "PRICE_ABOVE_CONTRACT"],
            "reason": "800 vs 1000 cái/thùng",
            "evidence": [
                {"kind": "invoice_line", "ref_id": line_id, "tool_call_id": pc["evidence_ref"]}
            ],
            "provenance": "trusted",
        },
        headers=phdr,
    )
    ic.post(
        f"/internal/jobs/{job_id}/progress",
        json={
            "worker_id": "w1",
            "attempt": 1,
            "events": [
                {"type": "bot.finished", "bot_id": "procurement", "severity": "yellow", "at": "2026-11-26T09:00:05+07:00"}
            ],
        },
        headers=hdr,
    )
    comp = ic.post(
        f"/internal/jobs/{job_id}:complete",
        json={
            "worker_id": "w1",
            "attempt": 1,
            "result": {
                "brief": {
                    "lines": ["Cốc nhựa shrinkflation 800 vs 1000 cái."],
                    "cited_evidence": [],
                    "model": "fake",
                    "prompt_hash": "sha256:b",
                }
            },
        },
        headers=hdr,
    )
    assert comp.status_code == 200
    assert comp.json()["final_severity"] == "yellow"
    assert comp.json()["invoice_status"] == "pending_approval"


@pytest.mark.db
def test_merchant_full_demo_slice_upload_preview_approve_reject_queue_sse_and_reset(
    seeded_db: Database,
    merchant_db: Database,
    migrator_db: Database,
    fixed_clock: FixedClock,
) -> None:
    idp = FakeIdentityProvider()
    gate = StubGate(db=seeded_db)
    cfg = CoreSettings(database_url=merchant_db.dsn, demo_mode=True, seed_dir=DEMO_SEED_DIR)
    app = create_merchant_app(
        cfg,
        db=merchant_db,
        admin_db=migrator_db,
        sim_world=StubSim(),
        gate_client=gate,
        jwks_verifier=StaticJwksVerifier(idp.jwks()),
        clock=fixed_clock,
    )
    client = TestClient(app)

    # 1. Session exchange via JWKS
    owner_momo = idp.issue_momo_token(OWNER_A, TENANT_A)
    s_resp = client.post("/m/auth/session", json={"momo_token": owner_momo})
    assert s_resp.status_code == 200
    owner_jwt = s_resp.json()["session_jwt"]
    owner_hdr = {"Authorization": f"Bearer {owner_jwt}"}

    acc_momo = idp.issue_momo_token(ACCOUNTANT_A, TENANT_A)
    acc_jwt = client.post("/m/auth/session", json={"momo_token": acc_momo}).json()["session_jwt"]
    acc_hdr = {"Authorization": f"Bearer {acc_jwt}"}

    me = client.get("/m/me", headers=owner_hdr)
    assert me.status_code == 200
    assert me.json()["role"] == "owner"
    assert "invoices:approve" in me.json()["permissions"]
    assert me.json()["tenant"]["tax_id"]
    stores = client.get("/m/stores", headers=owner_hdr)
    assert stores.status_code == 200 and stores.json() and {"store_id", "name", "kind", "address"} == set(stores.json()[0])

    # 2. Upload XML (202), replay same sha256 (200 no-op), upload modified same key (409 DUPLICATE_INVOICE)
    cups_xml = (DEMO_DATA_DIR / "inbox/attachments/1C26TNX_00000744.xml").read_bytes()
    up1 = client.post(
        "/m/invoices:upload",
        files={"file": ("1C26TNX_00000744.xml", cups_xml, "application/xml")},
        headers={**owner_hdr, "Idempotency-Key": "idem-up-1"},
    )
    assert up1.status_code == 202
    inv_id = up1.json()["invoice_id"]
    job_id = up1.json()["job_id"]

    up_noop = client.post(
        "/m/invoices:upload",
        files={"file": ("1C26TNX_00000744.xml", cups_xml, "application/xml")},
        headers={**owner_hdr, "Idempotency-Key": "idem-up-2"},
    )
    assert up_noop.status_code == 200
    assert up_noop.json()["invoice_id"] == inv_id

    cups_dup_xml = cups_xml.replace(b"<SHDon>00000744</SHDon>", b"<SHDon>744</SHDon>")
    up_dup = client.post(
        "/m/invoices:upload",
        files={"file": ("dup.xml", cups_dup_xml, "application/xml")},
        headers={**owner_hdr, "Idempotency-Key": "idem-up-3"},
    )
    assert up_dup.status_code == 409
    assert up_dup.json()["code"] == "DUPLICATE_INVOICE"
    assert up_dup.json()["existing_invoice_id"] == inv_id

    # 3. Complete investigation -> yellow pending_approval
    _complete_cups_job(seeded_db, job_id, fixed_clock)

    # 4. Detail + ETag + findings + job + SSE + approval-queue
    det = client.get(f"/m/invoices/{inv_id}", headers=owner_hdr)
    assert det.status_code == 200
    assert "ETag" in det.headers
    assert det.json()["severity"] == "yellow"
    assert det.json()["status"] == "pending_approval"

    fnds = client.get(f"/m/invoices/{inv_id}/findings", headers=acc_hdr)
    assert fnds.status_code == 200
    assert any(f["bot_id"] == "procurement" for f in fnds.json())

    job_resp = client.get(f"/m/jobs/{job_id}", headers=owner_hdr)
    assert job_resp.status_code == 200
    assert job_resp.json()["status"] == "completed"

    sse_resp = client.get(f"/m/jobs/{job_id}/events", headers=owner_hdr)
    assert sse_resp.status_code == 200
    assert "event: bot.finished" in sse_resp.text
    assert "event: job.completed" in sse_resp.text

    q_vendor = client.get("/m/approval-queue?group_by=vendor", headers=owner_hdr)
    assert q_vendor.status_code == 200
    assert q_vendor.json()["groups"][0]["count"] == 1
    assert "BAO BÌ NHỰA XANH VIỆT" in q_vendor.json()["groups"][0]["label"]

    # 5. Approval preview & step-up :approve (accountant denied 403; wrong action_hash denied 403; valid owner succeeds; replay jti denied 403)
    prev = client.get(f"/m/invoices/{inv_id}/approval-preview", headers=owner_hdr)
    assert prev.status_code == 200
    prev_data = prev.json()
    assert prev_data["job_id"] == job_id

    # Accountant cannot approve
    bad_role = client.post(
        f"/m/invoices/{inv_id}:approve",
        json={
            "intent_hash": prev_data["intent_hash"],
            "job_id": job_id,
            "auth_proof": "x",
        },
        headers={**acc_hdr, "Idempotency-Key": "idem-apv-acc"},
    )
    assert bad_role.status_code == 403
    assert bad_role.json()["code"] == "ROLE_NOT_ALLOWED"

    # Owner with valid step-up auth_proof succeeds
    proof = idp.issue_auth_proof(OWNER_A, prev_data["action_hash"], jti="jti_single_use_1")
    apv = client.post(
        f"/m/invoices/{inv_id}:approve",
        json={
            "intent_hash": prev_data["intent_hash"],
            "job_id": job_id,
            "auth_proof": proof,
            "verification": None,
        },
        headers={**owner_hdr, "Idempotency-Key": "idem-apv-1"},
    )
    assert apv.status_code == 200
    assert apv.json()["invoice"]["status"] == "approved"
    assert apv.json()["approval"]["status"] == "active"

    # Same Idempotency-Key returns same 200 response; different body with same key -> 409 IDEMPOTENCY_KEY_REUSED
    apv_idem = client.post(
        f"/m/invoices/{inv_id}:approve",
        json={
            "intent_hash": prev_data["intent_hash"],
            "job_id": job_id,
            "auth_proof": proof,
            "verification": None,
        },
        headers={**owner_hdr, "Idempotency-Key": "idem-apv-1"},
    )
    assert apv_idem.status_code == 200
    assert apv_idem.json()["approval"]["approval_id"] == apv.json()["approval"]["approval_id"]

    # 6. Reject from approved -> rejected + deterministic AdjustmentRequest
    rej = client.post(
        f"/m/invoices/{inv_id}:reject",
        json={"reason_code": "PACK_SIZE_CHANGED", "note": "Giao đúng 1.000 cái/thùng"},
        headers={**owner_hdr, "Idempotency-Key": "idem-rej-1"},
    )
    assert rej.status_code == 200
    assert rej.json()["invoice"]["status"] == "rejected"
    assert rej.json()["adjustment_request"] is not None
    letter = rej.json()["adjustment_request"]["body"]
    # The letter names the goods as the invoice does (no SKU) with plain Vietnamese numbers.
    assert "CUP-PP500-1000" not in letter and "SKU" not in letter
    assert 'Mặt hàng "' in letter and ".000000" not in letter

    adj_get = client.get(f"/m/invoices/{inv_id}/adjustment-request", headers=acc_hdr)
    assert adj_get.status_code == 200
    assert adj_get.json()["adjustment_request_id"] == rej.json()["adjustment_request"]["adjustment_request_id"]

    # 7. Notifications & demo:reset
    ntf = client.get("/m/notifications", headers=owner_hdr)
    assert ntf.status_code == 200
    assert "items" in ntf.json()

    rst = client.post(
        "/m/demo:reset",
        json={},
        headers={**owner_hdr, "Idempotency-Key": "idem-rst-1"},
    )
    assert rst.status_code == 200
    assert rst.json()["counts"]["tenants"] == 2
    assert rst.json()["counts"]["scenarios"] == 49


@pytest.mark.db
def test_list_invoice_jobs(
    seeded_db: Database, merchant_db: Database, fixed_clock: FixedClock
) -> None:
    idp = FakeIdentityProvider()
    client = TestClient(
        create_merchant_app(
            CoreSettings(database_url=merchant_db.dsn),
            db=merchant_db,
            sim_world=StubSim(),
            gate_client=StubGate(db=seeded_db),
            jwks_verifier=StaticJwksVerifier(idp.jwks()),
            clock=fixed_clock,
        )
    )

    def headers_for(user_id: str) -> dict[str, str]:
        session = client.post(
            "/m/auth/session", json={"momo_token": idp.issue_momo_token(user_id, TENANT_A)}
        )
        assert session.status_code == 200
        return {"Authorization": f"Bearer {session.json()['session_jwt']}"}

    owner_headers = headers_for(OWNER_A)
    filename = "1C26TSV_00005511.xml"
    xml = (DEMO_DATA_DIR / "inbox/attachments" / filename).read_bytes()
    uploaded = client.post(
        "/m/invoices:upload",
        files={"file": (filename, xml, "application/xml")},
        headers={**owner_headers, "Idempotency-Key": "list-invoice-jobs-test"},
    )
    assert uploaded.status_code == 202
    invoice_id, job_id = uploaded.json()["invoice_id"], uploaded.json()["job_id"]

    path = f"/m/invoices/{invoice_id}/jobs"
    response = client.get(path, headers=owner_headers)
    assert response.status_code == 200
    (job,) = response.json()
    Job.model_validate(job)
    assert job["job_id"] == job_id
    assert job["subject"] == {"invoice_id": invoice_id}
    assert job["task_type"] == "investigate_invoice"
    assert job["status"] == "queued"

    with seeded_db.connect() as conn:
        manager = conn.execute(
            "SELECT user_id FROM core.users WHERE tenant_id = %s AND role = 'store_manager' LIMIT 1",
            (TENANT_A,),
        ).fetchone()
    denied = client.get(path, headers=headers_for(manager["user_id"]))
    assert denied.status_code == 403

    missing = client.get(f"/m/invoices/{new_id('inv')}/jobs", headers=owner_headers)
    assert missing.status_code == 404
    assert missing.json()["code"] == "NOT_FOUND"


@pytest.mark.db
def test_mark_notification_read(
    seeded_db: Database, merchant_db: Database, fixed_clock: FixedClock
) -> None:
    idp = FakeIdentityProvider()
    client = TestClient(
        create_merchant_app(
            CoreSettings(database_url=merchant_db.dsn),
            db=merchant_db,
            sim_world=StubSim(),
            gate_client=StubGate(db=seeded_db),
            jwks_verifier=StaticJwksVerifier(idp.jwks()),
            clock=fixed_clock,
        )
    )
    session = client.post(
        "/m/auth/session", json={"momo_token": idp.issue_momo_token(OWNER_A, TENANT_A)}
    )
    assert session.status_code == 200
    headers = {"Authorization": f"Bearer {session.json()['session_jwt']}"}

    visible_id, private_id = new_id("ntf"), new_id("ntf")
    with seeded_db.connect() as conn:
        conn.execute(
            """
            INSERT INTO core.notifications (notification_id, tenant_id, user_ids, kind, title, body)
            VALUES (%s, %s, '{}', 'daily_summary', 'Summary', 'Summary body'),
                   (%s, %s, %s, 'daily_summary', 'Private summary', 'Private body')
            """,
            (visible_id, TENANT_A, private_id, TENANT_A, [ACCOUNTANT_A]),
        )

    unread_path = "/m/notifications?unread=true"
    unread_before = client.get(unread_path, headers=headers)
    assert unread_before.status_code == 200
    assert visible_id in {n["notification_id"] for n in unread_before.json()["items"]}

    read_path = f"/m/notifications/{visible_id}:read"
    read_at = fixed_clock.now()
    marked = client.post(read_path, headers=headers)
    assert marked.status_code == 204
    assert marked.content == b""
    unread_after = client.get(unread_path, headers=headers)
    assert unread_after.status_code == 200
    assert visible_id not in {n["notification_id"] for n in unread_after.json()["items"]}

    fixed_clock.advance(timedelta(minutes=1))
    assert client.post(read_path, headers=headers).status_code == 204
    for notification_id in (new_id("ntf"), private_id):
        missing = client.post(f"/m/notifications/{notification_id}:read", headers=headers)
        assert missing.status_code == 404
        assert missing.json()["code"] == "NOT_FOUND"

    with seeded_db.connect() as conn:
        rows = conn.execute(
            "SELECT notification_id, read_at FROM core.notifications WHERE notification_id = ANY(%s)",
            ([visible_id, private_id],),
        ).fetchall()
    assert {row["notification_id"]: row["read_at"] for row in rows} == {
        visible_id: read_at,
        private_id: None,
    }


_UPSTREAM = {"down": "UPSTREAM_UNAVAILABLE", "timeout": "UPSTREAM_TIMEOUT", "busy": "INVALID_STATE"}
EMPTY_SIM_COUNTS = {"scenarios": 49, "living_documents": 18, "delivered_inbox_messages": 14, "delivered_bills": 4, "delivered_chat_messages": 2}


class _RecordingResetSim(StubSim):
    def __init__(self, log: list, fail: str | None = None, during=None) -> None:
        self.log, self.fail, self.during = log, fail, during

    def reset_scenario(self, *, dataset: str = "demo", seed: int = 42, empty_inbox: bool = False, living_demo: bool = False):
        self.log.append(("sim", empty_inbox))
        if self.during:
            self.during()
        if self.fail == "leftover":
            return {"counts": {**EMPTY_SIM_COUNTS, "delivered_bills": 5}}
        if self.fail == "garbage":
            raise ValueError("not json")
        if self.fail == "nocounts":
            return {"loaded_at": "2026-11-26T08:00:00+07:00"}
        if self.fail:
            raise UpstreamToolError(_UPSTREAM[self.fail], "x")
        return {"loaded_at": "2026-11-26T08:00:00+07:00", "counts": EMPTY_SIM_COUNTS}


class _RecordingResetGate(StubGate):
    def __init__(self, log: list, db: Database, fail: str | None = None) -> None:
        super().__init__(db=db)
        self.log, self.fail = log, fail

    def reset_demo(self, *, check_only: bool = False) -> None:
        self.log.append(("gate_check",) if check_only else ("gate",))
        if self.fail == "busy" and check_only:
            raise UpstreamToolError("INVALID_STATE", "x")
        if self.fail and self.fail != "busy" and not check_only:
            raise UpstreamToolError(_UPSTREAM[self.fail], "x")


@pytest.mark.db
def test_demo_reset_order_sim_empty_inbox_then_gate_then_core_and_partial_failure_is_503(
    seeded_db: Database, merchant_db: Database, migrator_db: Database, fixed_clock: FixedClock
) -> None:
    idp = FakeIdentityProvider()

    def run(sim_fail: str | None = None, gate_fail: str | None = None, key: str = "k", app_client=None, during=None):
        log: list = []
        cfg = CoreSettings(database_url=merchant_db.dsn, demo_mode=True, seed_dir=DEMO_SEED_DIR)
        client = app_client or TestClient(create_merchant_app(
            cfg, db=merchant_db, admin_db=migrator_db,
            sim_world=_RecordingResetSim(log, fail=sim_fail, during=during),
            gate_client=_RecordingResetGate(log, seeded_db, fail=gate_fail),
            jwks_verifier=StaticJwksVerifier(idp.jwks()), clock=fixed_clock,
        ))
        tok = client.post(
            "/m/auth/session", json={"momo_token": idp.issue_momo_token(OWNER_A, TENANT_A)}
        ).json()["session_jwt"]
        with migrator_db.connect() as conn:
            conn.execute("UPDATE core.tenants SET name = 'chua-reset' WHERE tenant_id = %s", (TENANT_A,))
        r = client.post("/m/demo:reset", json={}, headers={"Authorization": f"Bearer {tok}", "Idempotency-Key": key})
        with migrator_db.connect() as conn:
            name = conn.execute("SELECT name FROM core.tenants WHERE tenant_id = %s", (TENANT_A,)).fetchone()["name"]
        return r, log, name, client

    r, log, name, client = run()
    assert r.status_code == 200 and log == [("gate_check",), ("sim", True), ("gate",)] and name != "chua-reset"
    # Same key again: the first result comes back and nothing is wiped a second time.
    r2, _, name, _ = run(app_client=client)
    assert r2.status_code == 200 and r2.json() == r.json() and name == "chua-reset"
    assert log == [("gate_check",), ("sim", True), ("gate",)]

    r, log, name, _ = run(gate_fail="down")
    assert r.status_code == 503 and log == [("gate_check",), ("sim", True), ("gate",)] and name == "chua-reset"
    assert "cổng thanh toán" in r.json()["detail"] and "UPSTREAM" not in r.json()["detail"]

    # A payment in flight is found before anything is destroyed: sim, Gate and core stay untouched.
    r, log, name, _ = run(gate_fail="busy")
    assert r.status_code == 409 and name == "chua-reset" and log == [("gate_check",)]
    assert "chưa phần nào được đặt lại" in r.json()["detail"]

    r, _, name, _ = run(gate_fail="timeout")
    assert r.status_code == 503 and "chưa rõ" in r.json()["detail"] and name == "chua-reset"

    r, log, name, _ = run(sim_fail="down")
    assert r.status_code == 503 and log == [("gate_check",), ("sim", True)] and name == "chua-reset"
    assert "chưa phần nào" in r.json()["detail"]

    r, _, _, _ = run(sim_fail="timeout")
    assert r.status_code == 503 and "Chưa rõ" in r.json()["detail"]

    for bad in ("leftover", "garbage", "nocounts"):
        r, log, name, _ = run(sim_fail=bad)
        assert r.status_code == 503 and log == [("gate_check",), ("sim", True)] and name == "chua-reset", bad
        if bad != "leftover":
            assert "Chưa rõ đã đặt lại hộp thư" in r.json()["detail"], bad

    # A second reset while one is running is refused, not run in parallel.
    holder: dict = {}

    def second_call() -> None:
        tok = holder["client"].post(
            "/m/auth/session", json={"momo_token": idp.issue_momo_token(OWNER_A, TENANT_A)}
        ).json()["session_jwt"]
        holder["inner"] = holder["client"].post(
            "/m/demo:reset", json={}, headers={"Authorization": f"Bearer {tok}", "Idempotency-Key": "k1"}
        )

    cfg = CoreSettings(database_url=merchant_db.dsn, demo_mode=True, seed_dir=DEMO_SEED_DIR)
    holder["client"] = TestClient(create_merchant_app(
        cfg, db=merchant_db, admin_db=migrator_db, sim_world=_RecordingResetSim([], during=second_call),
        gate_client=_RecordingResetGate([], seeded_db), jwks_verifier=StaticJwksVerifier(idp.jwks()), clock=fixed_clock,
    ))
    r, _, _, _ = run(key="k1", app_client=holder["client"])
    assert r.status_code == 200
    assert holder["inner"].status_code == 409 and "Đang khôi phục" in holder["inner"].json()["detail"]


@pytest.mark.db
def test_demo_reset_core_step_waits_out_a_worker_row_lock_and_reports_root_cause(
    seeded_db: Database, merchant_db: Database, migrator_db: Database, fixed_clock: FixedClock, caplog
) -> None:
    """core-worker holding a row lock (as when agents investigate seed invoices) must not make one click fail."""
    import threading

    idp = FakeIdentityProvider()

    def reset_with(attempts: int, hold_s: float):
        cfg = CoreSettings(database_url=merchant_db.dsn, demo_mode=True, seed_dir=DEMO_SEED_DIR,
                           demo_reset_lock_timeout_ms=200, demo_reset_core_attempts=attempts)
        client = TestClient(create_merchant_app(
            cfg, db=merchant_db, admin_db=migrator_db, sim_world=_RecordingResetSim([]),
            gate_client=_RecordingResetGate([], seeded_db), jwks_verifier=StaticJwksVerifier(idp.jwks()), clock=fixed_clock,
        ))
        tok = client.post("/m/auth/session", json={"momo_token": idp.issue_momo_token(OWNER_A, TENANT_A)}).json()["session_jwt"]
        locked = threading.Event()

        def worker_tx() -> None:
            with migrator_db.connect() as conn:
                conn.execute("SELECT 1 FROM core.tenants WHERE tenant_id = %s FOR UPDATE", (TENANT_A,))
                locked.set()
                time.sleep(hold_s)

        holder = threading.Thread(target=worker_tx)
        holder.start()
        locked.wait(5)
        r = client.post("/m/demo:reset", json={}, headers={"Authorization": f"Bearer {tok}", "Idempotency-Key": f"k{attempts}"})
        holder.join()
        return r

    # The lock outlives one 200 ms wait but not the retries: the single click succeeds.
    assert reset_with(attempts=6, hold_s=0.8).status_code == 200
    # Retries exhausted: honest 503 and the root error is in the log.
    with caplog.at_level("ERROR"):
        r = reset_with(attempts=1, hold_s=1.0)
    assert r.status_code == 503 and "không đặt lại được dữ liệu PayMatch" in r.json()["detail"]
    assert any("core truncate + reseed failed" in rec.message and rec.exc_info for rec in caplog.records)


@pytest.mark.db
def test_demo_reset_not_mounted_when_demo_mode_false(
    seeded_db: Database, merchant_db: Database, fixed_clock: FixedClock
) -> None:
    idp = FakeIdentityProvider()
    cfg = CoreSettings(database_url=merchant_db.dsn, demo_mode=False)
    app = create_merchant_app(
        cfg,
        db=merchant_db,
        sim_world=StubSim(),
        gate_client=StubGate(db=seeded_db),
        jwks_verifier=StaticJwksVerifier(idp.jwks()),
        clock=fixed_clock,
    )
    client = TestClient(app)
    tok = client.post(
        "/m/auth/session", json={"momo_token": idp.issue_momo_token(OWNER_A, TENANT_A)}
    ).json()["session_jwt"]
    r = client.post("/m/demo:reset", json={}, headers={"Authorization": f"Bearer {tok}", "Idempotency-Key": "k1"})
    assert r.status_code == 404


@pytest.mark.db
def test_i9_sse_tails_live_until_job_completed_and_tenant_stream(
    seeded_db: Database,
    merchant_db: Database,
    fixed_clock: FixedClock,
) -> None:
    """I9: /m/jobs/{id}/events stays open while job is running, streams live progress events, and closes on job.completed;
    /m/events tails live tenant events arriving after connection open.
    """
    import threading
    from psycopg.types.json import Jsonb

    idp = FakeIdentityProvider()
    cfg = CoreSettings(
        database_url=merchant_db.dsn,
        demo_mode=False,
        sse_poll_interval_s=0.05,
        sse_keepalive_interval_s=0.15,
        sse_max_idle_seconds=2.0,
    )
    app = create_merchant_app(
        cfg,
        db=merchant_db,
        sim_world=StubSim(),
        gate_client=StubGate(db=seeded_db),
        jwks_verifier=StaticJwksVerifier(idp.jwks()),
        clock=fixed_clock,
    )
    client = TestClient(app)
    owner_jwt = client.post(
        "/m/auth/session", json={"momo_token": idp.issue_momo_token(OWNER_A, TENANT_A)}
    ).json()["session_jwt"]
    owner_hdr = {"Authorization": f"Bearer {owner_jwt}"}

    # Upload invoice -> job is queued/running (NOT completed yet!)
    cups_xml = (DEMO_DATA_DIR / "inbox/attachments/1C26TNX_00000744.xml").read_bytes()
    up = client.post(
        "/m/invoices:upload",
        files={"file": ("1C26TNX_00000744.xml", cups_xml, "application/xml")},
        headers={**owner_hdr, "Idempotency-Key": "idem-sse-live-1"},
    )
    assert up.status_code == 202
    job_id = up.json()["job_id"]
    inv_id = up.json()["invoice_id"]

    # Background thread emits live bot progress + completes the job 0.25s AFTER the SSE stream opens
    def _drive_job_live() -> None:
        time.sleep(0.25)
        _complete_cups_job(seeded_db, job_id, fixed_clock)

    t = threading.Thread(target=_drive_job_live, daemon=True)
    t.start()

    # Open SSE stream BEFORE job finishes -> MUST stay open, receive live bot.finished & job.completed, then close!
    sse_resp = client.get(f"/m/jobs/{job_id}/events", headers=owner_hdr)
    t.join(timeout=10)
    assert sse_resp.status_code == 200
    assert "event: bot.finished" in sse_resp.text
    assert "event: job.completed" in sse_resp.text

    # Also verify /m/events live-tails a new tenant event emitted AFTER connection opens
    def _emit_tenant_event() -> None:
        time.sleep(0.20)
        with seeded_db.connect() as conn:
            with conn.transaction():
                conn.execute(
                    """
                    INSERT INTO core.sse_events (
                        event_id, stream_type, stream_key, tenant_id, store_id, event_type, data, created_at
                    )
                    VALUES (%s, 'tenant', %s, %s, NULL, 'notification.created', %s, %s)
                    """,
                    (
                        new_id("evt"),
                        TENANT_A,
                        TENANT_A,
                        Jsonb({"notification_id": new_id("ntf"), "kind": "cross_alert_affected"}),
                        fixed_clock.now(),
                    ),
                )

    t2 = threading.Thread(target=_emit_tenant_event, daemon=True)
    t2.start()
    ten_sse = client.get("/m/events", headers=owner_hdr)
    t2.join(timeout=10)
    assert ten_sse.status_code == 200
    assert "event: notification.created" in ten_sse.text


@pytest.mark.db
def test_i7_i3_i2_i10_auth_proof_preview_expiry_escrow_concurrent_change_and_upload_limit(
    seeded_db: Database,
    merchant_db: Database,
    fixed_clock: FixedClock,
) -> None:
    """I7/I3/I2/I10: verify iss/exp/iat/amr validation, 5m preview TTL, escrow_held channel check,
    concurrent version/verification change rejection, decoupled wall vs business clock, and upload byte limit.
    """
    sec_clock = FixedClock(fixed_clock.now())
    biz_clock = FixedClock(fixed_clock.now() + timedelta(days=30))  # I2: +30 days ahead of wall clock!
    idp = FakeIdentityProvider()
    gate = StubGate(db=seeded_db)
    cfg = CoreSettings(
        database_url=merchant_db.dsn,
        demo_mode=False,
        max_invoice_bytes=200_000,
        approval_preview_ttl_seconds=300,
    )
    app = create_merchant_app(
        cfg,
        db=merchant_db,
        sim_world=StubSim(),
        gate_client=gate,
        jwks_verifier=StaticJwksVerifier(idp.jwks(), expected_issuer="sim-world", clock=sec_clock),
        clock=biz_clock,
        security_clock=sec_clock,
    )
    client = TestClient(app)

    # I2: Session exchange works even when business clock is +30 days ahead of wall/security clock
    sec_ts = int(sec_clock.now().timestamp())
    owner_momo = idp.issue_momo_token(OWNER_A, TENANT_A, now_ts=sec_ts)
    owner_jwt = client.post("/m/auth/session", json={"momo_token": owner_momo}).json()["session_jwt"]
    owner_hdr = {"Authorization": f"Bearer {owner_jwt}"}

    # I7: Wrong issuer on momo_token rejected (401)
    bad_iss_momo = idp.issue_momo_token(OWNER_A, TENANT_A, iss="evil-idp", now_ts=sec_ts)
    assert client.post("/m/auth/session", json={"momo_token": bad_iss_momo}).status_code == 401

    # I10: Oversized upload rejected with 413 PAYLOAD_TOO_LARGE
    huge = b"X" * (cfg.max_invoice_bytes + 1024)
    r_big = client.post(
        "/m/invoices:upload",
        files={"file": ("huge.pdf", huge, "application/pdf")},
        headers={**owner_hdr, "Idempotency-Key": "idem-huge-1"},
    )
    assert r_big.status_code == 413
    assert r_big.json()["code"] == "PAYLOAD_TOO_LARGE"

    # Upload normal cups invoice & complete investigation
    cups_xml = (DEMO_DATA_DIR / "inbox/attachments/1C26TNX_00000744.xml").read_bytes()
    up = client.post(
        "/m/invoices:upload",
        files={"file": ("cups.xml", cups_xml, "application/xml")},
        headers={**owner_hdr, "Idempotency-Key": "idem-cups-i7"},
    ).json()
    inv_id, job_id = up["invoice_id"], up["job_id"]
    _complete_cups_job(seeded_db, job_id, biz_clock)

    # Get preview
    prev = client.get(f"/m/invoices/{inv_id}/approval-preview", headers=owner_hdr).json()
    ah = prev["action_hash"]
    ih = prev["intent_hash"]

    # I7: Reject bad issuer, bogus amr=["none"], string amr="yes", expired auth_proof, wrong subject
    for idx, bad_proof in enumerate(
        [
            idp.issue_auth_proof(OWNER_A, ah, iss="other-idp", now_ts=sec_ts),
            idp.issue_auth_proof(OWNER_A, ah, amr=["none"], now_ts=sec_ts),
            idp.issue_auth_proof(OWNER_A, ah, amr="yes", now_ts=sec_ts),
            idp.issue_auth_proof(OWNER_A, ah, now_ts=sec_ts - 600, exp_offset=300),
            idp.issue_auth_proof(ACCOUNTANT_A, ah, now_ts=sec_ts),
            idp.issue_auth_proof(OWNER_A, "0" * 64, now_ts=sec_ts),
        ]
    ):
        r_bad = client.post(
            f"/m/invoices/{inv_id}:approve",
            json={"intent_hash": ih, "job_id": job_id, "auth_proof": bad_proof},
            headers={**owner_hdr, "Idempotency-Key": f"idem-bad-proof-{idx}"},
        )
        assert r_bad.status_code == 403, f"Case {idx} should fail 403, got {r_bad.status_code}: {r_bad.text}"
        assert r_bad.json()["code"] == "STEP_UP_INVALID"

    # I7: Expire preview (>5 minutes on security_clock) -> 409 INTENT_HASH_MISMATCH
    sec_clock.advance(timedelta(seconds=360))
    sec_ts2 = int(sec_clock.now().timestamp())
    valid_proof_late = idp.issue_auth_proof(OWNER_A, ah, now_ts=sec_ts2)
    r_exp = client.post(
        f"/m/invoices/{inv_id}:approve",
        json={"intent_hash": ih, "job_id": job_id, "auth_proof": valid_proof_late},
        headers={**owner_hdr, "Idempotency-Key": "idem-exp-prev"},
    )
    assert r_exp.status_code == 409
    assert r_exp.json()["code"] == "INTENT_HASH_MISMATCH"

    # I3: Concurrent cross-alert updates invoice version & verification_required (status stays pending_approval!)
    # -> fresh preview taken BEFORE alert is invalidated (409 INTENT_HASH_MISMATCH)!
    prev2 = client.get(f"/m/invoices/{inv_id}/approval-preview", headers=owner_hdr).json()
    with seeded_db.connect() as conn:
        with conn.transaction():
            conn.execute(
                """
                UPDATE core.invoices
                SET verification_required = TRUE, version = version + 1
                WHERE invoice_id = %s
                """,
                (inv_id,),
            )
    proof2 = idp.issue_auth_proof(OWNER_A, prev2["action_hash"], now_ts=sec_ts2)
    r_stale_ver = client.post(
        f"/m/invoices/{inv_id}:approve",
        json={"intent_hash": prev2["intent_hash"], "job_id": job_id, "auth_proof": proof2},
        headers={**owner_hdr, "Idempotency-Key": "idem-stale-ver"},
    )
    assert r_stale_ver.status_code == 409
    assert r_stale_ver.json()["code"] == "INTENT_HASH_MISMATCH"

    # I3: escrow_held invoice CANNOT be approved when Gate channel != 'escrow' -> 409 INVALID_STATE
    with seeded_db.connect() as conn:
        with conn.transaction():
            conn.execute(
                "UPDATE core.invoices SET status = 'escrow_held', verification_required = FALSE WHERE invoice_id = %s",
                (inv_id,),
            )
    prev_esc = client.get(f"/m/invoices/{inv_id}/approval-preview", headers=owner_hdr).json()
    proof_esc = idp.issue_auth_proof(OWNER_A, prev_esc["action_hash"], now_ts=sec_ts2)
    r_esc = client.post(
        f"/m/invoices/{inv_id}:approve",
        json={"intent_hash": prev_esc["intent_hash"], "job_id": job_id, "auth_proof": proof_esc},
        headers={**owner_hdr, "Idempotency-Key": "idem-esc-bad-ch"},
    )
    assert r_esc.status_code == 409
    assert r_esc.json()["code"] == "INVALID_STATE"


@pytest.mark.db
def test_i3_core_only_phone_masked_verification_bound_earlier_proof_and_post_lock_ttl(
    seeded_db: Database,
    merchant_db: Database,
    fixed_clock: FixedClock,
) -> None:
    """I3 & Nit 1: Core-only verification_required returns phone_on_file_masked; earlier proof (iat < preview.created_at)
    is rejected; post-lock preview/proof expiry is rejected; verification-bound approval succeeds and consumes preview once.
    """
    sec_clock = FixedClock(fixed_clock.now())
    idp = FakeIdentityProvider()
    advance_on_eval: dict[str, int] = {"seconds": 0}

    class AdvancingGate(StubGate):
        def evaluate_invoice(self, *, invoice_id: str, tenant_id: str) -> GateEvaluation:
            res = super().evaluate_invoice(invoice_id=invoice_id, tenant_id=tenant_id)
            if advance_on_eval["seconds"] > 0:
                sec_clock.advance(timedelta(seconds=advance_on_eval["seconds"]))
                advance_on_eval["seconds"] = 0
            return res

    gate = AdvancingGate(db=seeded_db)
    cfg = CoreSettings(
        database_url=merchant_db.dsn,
        demo_mode=False,
        approval_preview_ttl_seconds=300,
    )
    app = create_merchant_app(
        cfg,
        db=merchant_db,
        sim_world=StubSim(),
        gate_client=gate,
        jwks_verifier=StaticJwksVerifier(idp.jwks(), expected_issuer="sim-world", clock=sec_clock),
        clock=fixed_clock,
        security_clock=sec_clock,
    )
    client = TestClient(app)
    sec_ts = int(sec_clock.now().timestamp())
    owner_jwt = client.post(
        "/m/auth/session", json={"momo_token": idp.issue_momo_token(OWNER_A, TENANT_A, now_ts=sec_ts)}
    ).json()["session_jwt"]
    owner_hdr = {"Authorization": f"Bearer {owner_jwt}"}

    cups_xml = (DEMO_DATA_DIR / "inbox/attachments/1C26TNX_00000744.xml").read_bytes()
    up = client.post(
        "/m/invoices:upload",
        files={"file": ("cups_i3.xml", cups_xml, "application/xml")},
        headers={**owner_hdr, "Idempotency-Key": "idem-i3-up"},
    ).json()
    inv_id, job_id = up["invoice_id"], up["job_id"]
    _complete_cups_job(seeded_db, job_id, fixed_clock)

    # Set verification_required=True ONLY on Core invoice (StubGate returns verification_required=False!)
    with seeded_db.connect() as conn:
        with conn.transaction():
            conn.execute(
                "UPDATE core.invoices SET verification_required = TRUE WHERE invoice_id = %s",
                (inv_id,),
            )

    # 1. Preview MUST return verification_required=True AND non-null phone_on_file_masked from vendor registry!
    prev1 = client.get(f"/m/invoices/{inv_id}/approval-preview", headers=owner_hdr).json()
    assert prev1["verification_required"] is True
    assert prev1["phone_on_file_masked"] is not None and "*" in prev1["phone_on_file_masked"]
    ih = prev1["intent_hash"]

    ver_payload = {
        "called_phone_on_file": True,
        "result": "confirmed",
        "note": "Đã gọi lại kế toán trưởng NCC",
        "at": "2026-11-26T09:00:00+07:00",
    }
    bound_ah = action_hash("approve_invoice", inv_id, payload_hash_approval(ih, ver_payload))

    # 2. Mint an earlier proof at t0, then advance clock +10s and create a NEWER preview at t1 ->
    #    t0 proof MUST be rejected (403 STEP_UP_INVALID: predates preview)!
    earlier_proof = idp.issue_auth_proof(OWNER_A, bound_ah, now_ts=int(sec_clock.now().timestamp()), exp_offset=600)
    sec_clock.advance(timedelta(seconds=10))
    prev2 = client.get(f"/m/invoices/{inv_id}/approval-preview", headers=owner_hdr).json()
    assert prev2["intent_hash"] == ih

    r_early = client.post(
        f"/m/invoices/{inv_id}:approve",
        json={"intent_hash": ih, "job_id": job_id, "auth_proof": earlier_proof, "verification": ver_payload},
        headers={**owner_hdr, "Idempotency-Key": "idem-i3-early-proof"},
    )
    assert r_early.status_code == 403
    assert r_early.json()["code"] == "STEP_UP_INVALID"

    # 3. Post-lock preview expiry: preview is fresh at request start, Gate evaluation stalls +350s past preview TTL ->
    #    post-lock re-check MUST reject with 409 INTENT_HASH_MISMATCH!
    fresh_proof_slow = idp.issue_auth_proof(OWNER_A, bound_ah, now_ts=int(sec_clock.now().timestamp()), exp_offset=600)
    advance_on_eval["seconds"] = 350
    r_slow_prev = client.post(
        f"/m/invoices/{inv_id}:approve",
        json={"intent_hash": ih, "job_id": job_id, "auth_proof": fresh_proof_slow, "verification": ver_payload},
        headers={**owner_hdr, "Idempotency-Key": "idem-i3-slow-prev"},
    )
    assert r_slow_prev.status_code == 409
    assert r_slow_prev.json()["code"] == "INTENT_HASH_MISMATCH"

    # 4. Isolated post-lock proof expiry: proof is valid BEFORE lock (passes verify_auth_proof), then expires
    #    while waiting on core.invoices FOR UPDATE lock -> post-lock check rejects with 403 STEP_UP_INVALID!
    import threading
    prev3 = client.get(f"/m/invoices/{inv_id}/approval-preview", headers=owner_hdr).json()
    short_proof = idp.issue_auth_proof(OWNER_A, bound_ah, now_ts=int(sec_clock.now().timestamp()), exp_offset=30)
    # Use a verifier that is still valid before lock; hold FOR UPDATE in another connection and advance sec_clock!
    lock_held = threading.Event()
    approve_result: dict[str, Any] = {}

    def _hold_lock_and_expire() -> None:
        with seeded_db.connect() as lconn:
            with lconn.transaction():
                lconn.execute(
                    "SELECT * FROM core.invoices WHERE invoice_id = %s FOR UPDATE",
                    (inv_id,),
                ).fetchone()
                lock_held.set()
                time.sleep(0.25)
                # Advance sec_clock past short_proof's 30s expiry while approve_invoice is waiting on FOR UPDATE!
                sec_clock.advance(timedelta(seconds=60))

    t_lock = threading.Thread(target=_hold_lock_and_expire)
    t_lock.start()
    lock_held.wait(timeout=5)
    r_slow_proof = client.post(
        f"/m/invoices/{inv_id}:approve",
        json={"intent_hash": prev3["intent_hash"], "job_id": job_id, "auth_proof": short_proof, "verification": ver_payload},
        headers={**owner_hdr, "Idempotency-Key": "idem-i3-slow-proof"},
    )
    t_lock.join(timeout=10)
    assert r_slow_proof.status_code == 403
    assert r_slow_proof.json()["code"] == "STEP_UP_INVALID"
    assert "hết hạn" in r_slow_proof.json()["detail"]

    # 4b. Using preview's unverified action_hash when verification_required=True fails 403 STEP_UP_INVALID
    prev4 = client.get(f"/m/invoices/{inv_id}/approval-preview", headers=owner_hdr).json()
    unverified_ah_proof = idp.issue_auth_proof(OWNER_A, prev4["action_hash"], now_ts=int(sec_clock.now().timestamp()), exp_offset=300)
    r_unver_hash = client.post(
        f"/m/invoices/{inv_id}:approve",
        json={"intent_hash": prev4["intent_hash"], "job_id": job_id, "auth_proof": unverified_ah_proof, "verification": ver_payload},
        headers={**owner_hdr, "Idempotency-Key": "idem-i3-unver-hash"},
    )
    assert r_unver_hash.status_code == 403 and r_unver_hash.json()["code"] == "STEP_UP_INVALID"

    # 5. Successful verification-bound approval: the client gets the hash from POST approval-preview (never hashes
    #    itself) -> 200 AND preview consumed once!
    prev5 = client.post(
        f"/m/invoices/{inv_id}/approval-preview", json={"verification": ver_payload}, headers=owner_hdr
    )
    assert prev5.status_code == 200
    assert prev5.json()["action_hash"] == bound_ah != prev4["action_hash"]
    good_proof = idp.issue_auth_proof(
        OWNER_A, prev5.json()["action_hash"], now_ts=int(sec_clock.now().timestamp()), exp_offset=300
    )
    r_ok = client.post(
        f"/m/invoices/{inv_id}:approve",
        json={"intent_hash": prev4["intent_hash"], "job_id": job_id, "auth_proof": good_proof, "verification": ver_payload},
        headers={**owner_hdr, "Idempotency-Key": "idem-i3-ok"},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["invoice"]["status"] == "approved"
    assert r_ok.json()["approval"]["verification"]["result"] == "confirmed"
    with seeded_db.connect() as conn:
        leftover = conn.execute(
            "SELECT COUNT(*) AS cnt FROM core.approval_previews WHERE invoice_id = %s",
            (inv_id,),
        ).fetchone()["cnt"]
    # Replaced prior previews on refresh AND consumed prev4 on commit -> 0 rows left!
    assert leftover == 0

    # 6. End-to-end non-verification flow using returned preview["action_hash"] directly + sub-second iat precision
    coffee_xml = (DEMO_DATA_DIR / "inbox/attachments/1C26TTN_00001425.xml").read_bytes()
    up2 = client.post(
        "/m/invoices:upload",
        files={"file": ("coffee_i3.xml", coffee_xml, "application/xml")},
        headers={**owner_hdr, "Idempotency-Key": "idem-i3-up2"},
    ).json()
    inv2_id, job2_id = up2["invoice_id"], up2["job_id"]
    _complete_cups_job(seeded_db, job2_id, fixed_clock)
    with seeded_db.connect() as conn:
        with conn.transaction():
            conn.execute(
                "UPDATE core.invoices SET status = 'pending_approval', verification_required = FALSE WHERE invoice_id = %s",
                (inv2_id,),
            )
    # Preview created at sub-second .800
    sec_clock.advance(timedelta(microseconds=800_000))
    prev_nv = client.get(f"/m/invoices/{inv2_id}/approval-preview", headers=owner_hdr).json()
    assert prev_nv["verification_required"] is False
    # Proof issued directly from returned prev_nv["action_hash"] -> succeeds end-to-end!
    proof_nv = idp.issue_auth_proof(OWNER_A, prev_nv["action_hash"], now_ts=int(sec_clock.now().timestamp()), exp_offset=300)
    r_nv = client.post(
        f"/m/invoices/{inv2_id}:approve",
        json={"intent_hash": prev_nv["intent_hash"], "job_id": job2_id, "auth_proof": proof_nv},
        headers={**owner_hdr, "Idempotency-Key": "idem-i3-nv-ok"},
    )
    assert r_nv.status_code == 200
    assert r_nv.json()["invoice"]["status"] == "approved"


@pytest.mark.db
def test_i2_i6_sse_reverse_commit_store_filter_session_expiry_and_asgi_upload_limit(
    seeded_db: Database,
    merchant_db: Database,
    worker_db: Database,
    fixed_clock: FixedClock,
) -> None:
    """I2: tenant SSE delivers reverse-committed lower-seq events, filters store_manager in SQL, closes on session expiry.
    I6: pre-multipart ASGI guard rejects oversized Content-Length & chunked streams with 413; poller forwards parser config.
    """
    import asyncio
    import threading
    from psycopg.types.json import Jsonb
    from core.ingest.application.poller import InboxAttachment, InboxMessage, poll_sources_once

    sec_clock = FixedClock(fixed_clock.now())
    idp = FakeIdentityProvider()
    cfg = CoreSettings(
        database_url=merchant_db.dsn,
        demo_mode=False,
        max_invoice_bytes=200_000,
        session_ttl_seconds=60,
        sse_poll_interval_s=0.05,
        sse_keepalive_interval_s=0.2,
        sse_max_idle_seconds=5.0,
    )
    app = create_merchant_app(
        cfg,
        db=merchant_db,
        sim_world=StubSim(),
        gate_client=StubGate(db=seeded_db),
        jwks_verifier=StaticJwksVerifier(idp.jwks(), expected_issuer="sim-world", clock=sec_clock),
        clock=fixed_clock,
        security_clock=sec_clock,
    )
    client = TestClient(app)
    sec_ts = int(sec_clock.now().timestamp())
    owner_jwt = client.post(
        "/m/auth/session", json={"momo_token": idp.issue_momo_token(OWNER_A, TENANT_A, now_ts=sec_ts)}
    ).json()["session_jwt"]
    owner_hdr = {"Authorization": f"Bearer {owner_jwt}"}

    # --- N5: Default sse_max_idle_seconds is finite (300s) ---
    assert CoreSettings().sse_max_idle_seconds == 300.0

    # --- I6a & N10: Pre-multipart ASGI Content-Length guard rejects BEFORE auth/multipart AND preserves CORS headers! ---
    r_cl = client.post(
        "/m/invoices:upload",
        content=b"not-even-multipart",
        headers={
            "Origin": "http://localhost:5173",
            "Content-Length": str(cfg.max_invoice_bytes + 100_000),
            "Content-Type": "multipart/form-data; boundary=x",
        },
    )
    assert r_cl.status_code == 413
    assert r_cl.json()["code"] == "PAYLOAD_TOO_LARGE"
    assert r_cl.headers.get("access-control-allow-origin") in {"*", "http://localhost:5173"}

    # --- I6b: Pre-multipart ASGI chunked streaming guard (no Content-Length) aborts with 413 BEFORE reading later chunks ---
    async def _run_chunked_asgi() -> tuple[int, int]:
        sent_status = 0
        part_hdr = (
            b'--abc\r\nContent-Disposition: form-data; name="file"; filename="big.pdf"\r\n'
            b"Content-Type: application/pdf\r\n\r\n"
        )
        # 5 chunks (500KB total); guard must abort on chunk 3 (>264KB) leaving chunks 4-5 UNREAD!
        chunks = [
            part_hdr + b"A" * 100_000,
            b"B" * 100_000,
            b"C" * 100_000,
            b"D" * 100_000,
            b"E" * 100_000 + b"\r\n--abc--\r\n",
        ]
        idx = 0

        async def _recv():
            nonlocal idx
            if idx < len(chunks):
                b = chunks[idx]
                idx += 1
                return {"type": "http.request", "body": b, "more_body": idx < len(chunks)}
            return {"type": "http.request", "body": b"", "more_body": False}

        async def _send(msg):
            nonlocal sent_status
            if msg["type"] == "http.response.start":
                sent_status = msg["status"]

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/m/invoices:upload",
            "raw_path": b"/m/invoices:upload",
            "query_string": b"",
            "headers": [
                (b"content-type", b"multipart/form-data; boundary=abc"),
                (b"authorization", f"Bearer {owner_jwt}".encode("ascii")),
            ],
        }
        await app(scope, _recv, _send)
        return sent_status, idx

    st_chunk, chunks_read = asyncio.run(_run_chunked_asgi())
    assert st_chunk == 413
    assert chunks_read == 3, f"Expected middleware to abort on chunk 3 leaving 2 chunks unread, read {chunks_read}"

    # --- I6c: Poller propagates default_due_days and max_xml_elements into ingest_invoice ---
    xml_bytes = (DEMO_DATA_DIR / "inbox/attachments/1C26TTN_00001425.xml").read_bytes()
    with worker_db.connect() as wconn:
        mb_a = wconn.execute("SELECT mailbox FROM core.tenants WHERE tenant_id = %s", (TENANT_A,)).fetchone()["mailbox"]

    class OneMsgSource:
        def list_inbox_messages(self, mailbox: str, after: str | None = None):
            if mailbox != mb_a or after is not None:
                return [], None
            return [
                InboxMessage(
                    message_id="msg_cfg_1",
                    from_address="v@test",
                    subject="Inv",
                    body_text="Body",
                    received_at=fixed_clock.now(),
                    attachments=(
                        InboxAttachment(
                            attachment_id="att_cfg",
                            filename="1C26TTN_00001425.xml",
                            content_type="application/xml",
                            raw_bytes=xml_bytes,
                        ),
                    ),
                )
            ], None

        def list_bills(self, wallet_id: str, after: str | None = None):
            return [], None

        def fetch_bill_document(self, bill_id: str) -> bytes | None:
            return None

    # Tiny max_xml_elements=5 rejects the XML attachment cleanly (0 ingested)
    with worker_db.connect() as wconn:
        res_tiny = poll_sources_once(wconn, OneMsgSource(), clock=fixed_clock, max_xml_elements=5)
        assert res_tiny == []
    # Reset cursor via seeded_db so next poll sees the message with default_due_days=15
    with seeded_db.connect() as sconn:
        with sconn.transaction():
            sconn.execute("DELETE FROM core.poll_cursors WHERE tenant_id = %s", (TENANT_A,))
    with worker_db.connect() as wconn:
        res_ok = poll_sources_once(wconn, OneMsgSource(), clock=fixed_clock, default_due_days=15)
        assert len(res_ok) == 1
        inv_due = wconn.execute(
            "SELECT issued_on, due_on FROM core.invoices WHERE invoice_id = %s",
            (res_ok[0].invoice_id,),
        ).fetchone()
    assert inv_due["due_on"] == inv_due["issued_on"] + timedelta(days=15)

    # --- I2a: Tenant SSE delivers reversed-commit lower-seq event AND closes promptly on session expiry ---
    evt_low = new_id("evt")
    evt_high = new_id("evt")

    def _reversed_commit_and_expire() -> None:
        with seeded_db.connect() as c1, seeded_db.connect() as c2:
            # c1 allocates lower seq N (uncommitted)
            c1.execute(
                """
                INSERT INTO core.sse_events (event_id, stream_type, stream_key, tenant_id, store_id, event_type, data, created_at)
                VALUES (%s, 'tenant', %s, %s, NULL, 'notification.created', %s, %s)
                """,
                (evt_low, TENANT_A, TENANT_A, Jsonb({"tag": "low_seq"}), fixed_clock.now()),
            )
            # c2 allocates higher seq N+1 and commits FIRST
            c2.execute(
                """
                INSERT INTO core.sse_events (event_id, stream_type, stream_key, tenant_id, store_id, event_type, data, created_at)
                VALUES (%s, 'tenant', %s, %s, NULL, 'notification.created', %s, %s)
                """,
                (evt_high, TENANT_A, TENANT_A, Jsonb({"tag": "high_seq"}), fixed_clock.now()),
            )
            c2.commit()
            # Let SSE stream poll and deliver high_seq first
            time.sleep(0.20)
            # Now c1 commits lower seq N!
            c1.commit()
            time.sleep(0.20)
            # Expire session on sec_clock -> stream MUST close promptly instead of waiting 5s!
            sec_clock.advance(timedelta(seconds=120))

    t0 = time.monotonic()
    bg = threading.Thread(target=_reversed_commit_and_expire, daemon=True)
    bg.start()
    sse_resp = client.get("/m/events", headers=owner_hdr)
    bg.join(timeout=10)
    elapsed = time.monotonic() - t0
    assert sse_resp.status_code == 200
    assert evt_high in sse_resp.text
    assert evt_low in sse_resp.text, f"Lower-seq late commit {evt_low} was skipped! Body: {sse_resp.text}"
    assert elapsed < 3.0, f"SSE stream did not close promptly on session expiry (took {elapsed:.2f}s)"

    # --- I2b: Store-manager SQL filtering delivers ONLY assigned store's events ---
    with seeded_db.connect() as conn:
        sm = conn.execute(
            "SELECT user_id, store_ids FROM core.users WHERE tenant_id = %s AND role = 'store_manager' LIMIT 1",
            (TENANT_A,),
        ).fetchone()
        other_store = conn.execute(
            "SELECT store_id FROM core.stores WHERE tenant_id = %s AND NOT (store_id = ANY(%s)) LIMIT 1",
            (TENANT_A, list(sm["store_ids"])),
        ).fetchone()
        ev_mine = new_id("evt")
        ev_other = new_id("evt")
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO core.sse_events (event_id, stream_type, stream_key, tenant_id, store_id, event_type, data, created_at)
                VALUES (%s, 'tenant', %s, %s, %s, 'notification.created', %s, %s),
                       (%s, 'tenant', %s, %s, %s, 'notification.created', %s, %s)
                """,
                (
                    ev_other, TENANT_A, TENANT_A, other_store["store_id"], Jsonb({"tag": "other"}), fixed_clock.now(),
                    ev_mine, TENANT_A, TENANT_A, sm["store_ids"][0], Jsonb({"tag": "mine"}), fixed_clock.now(),
                ),
            )
    sm_ts = int(sec_clock.now().timestamp())
    sm_jwt = client.post(
        "/m/auth/session", json={"momo_token": idp.issue_momo_token(sm["user_id"], TENANT_A, now_ts=sm_ts)}
    ).json()["session_jwt"]
    sm_stores = client.get("/m/stores", headers={"Authorization": f"Bearer {sm_jwt}"}).json()
    assert {s["store_id"] for s in sm_stores} == set(sm["store_ids"])

    def _expire_sm() -> None:
        time.sleep(0.25)
        sec_clock.advance(timedelta(seconds=120))

    bg2 = threading.Thread(target=_expire_sm, daemon=True)
    bg2.start()
    sm_sse = client.get("/m/events", headers={"Authorization": f"Bearer {sm_jwt}"})
    bg2.join(timeout=10)
    assert sm_sse.status_code == 200
    assert ev_mine in sm_sse.text
    assert ev_other not in sm_sse.text


@pytest.fixture
def invoice_actions(seeded_db, merchant_db, fixed_clock, monkeypatch):
    identity = FakeIdentityProvider()
    gate = StubGate(db=seeded_db)
    client = TestClient(
        create_merchant_app(
            CoreSettings(database_url=merchant_db.dsn),
            db=merchant_db,
            sim_world=StubSim(),
            gate_client=gate,
            jwks_verifier=StaticJwksVerifier(identity.jwks()),
            clock=fixed_clock,
        )
    )
    with seeded_db.connect() as conn:
        manager = conn.execute(
            "SELECT user_id FROM core.users WHERE tenant_id = %s AND role = 'store_manager' LIMIT 1",
            (TENANT_A,),
        ).fetchone()

    headers = {}
    for role, user_id in (
        ("owner", OWNER_A),
        ("accountant", ACCOUNTANT_A),
        ("store_manager", manager["user_id"]),
    ):
        session = client.post(
            "/m/auth/session", json={"momo_token": identity.issue_momo_token(user_id, TENANT_A)}
        )
        assert session.status_code == 200
        headers[role] = {"Authorization": f"Bearer {session.json()['session_jwt']}"}

    filename = "1C26TNX_00000744.xml"
    xml = (DEMO_DATA_DIR / "inbox/attachments" / filename).read_bytes()
    upload = client.post(
        "/m/invoices:upload",
        files={"file": (filename, xml, "application/xml")},
        headers={**headers["owner"], "Idempotency-Key": "action-test-upload"},
    )
    assert upload.status_code == 202
    invoice_id = upload.json()["invoice_id"]

    def forbidden_gate_call(**kwargs):
        pytest.fail(f"Merchant invoice action called a Gate intent endpoint: {kwargs}")

    for method in ("create_intent", "execute_intent", "cancel_intent", "list_intents"):
        monkeypatch.setattr(gate, method, forbidden_gate_call)
    return client, invoice_id, headers


@pytest.mark.db
@pytest.mark.parametrize("gate_result", ["settled", "authorized", "unavailable", "missing"])
def test_invoice_detail_reads_latest_linked_payment(
    invoice_actions, seeded_db, fixed_clock, monkeypatch, caplog, gate_result,
):
    client, invoice_id, headers = invoice_actions
    intent_id, approval_id = new_id("pi"), new_id("apv")
    now = fixed_clock.now()
    settled_at = now.isoformat() if gate_result == "settled" else None
    with seeded_db.connect() as conn:
        if settled_at:
            conn.execute("UPDATE core.invoices SET status = 'paid' WHERE invoice_id = %s", (invoice_id,))
        approval = conn.execute(
            """
            INSERT INTO core.approvals (
                approval_id, tenant_id, invoice_id, status, amount_vnd, payee_account_id,
                channel, intent_hash, method, approver_user_id
            )
            SELECT %s, i.tenant_id, i.invoice_id, 'consumed', i.total_vnd, va.vendor_account_id,
                   'bank_transfer', %s, 'single', %s
            FROM core.invoices i JOIN core.vendor_accounts va
              ON va.tenant_id = i.tenant_id AND va.vendor_id = i.vendor_id
            WHERE i.invoice_id = %s AND va.status = 'verified' LIMIT 1
            RETURNING amount_vnd, payee_account_id, intent_hash
            """,
            (approval_id, "a" * 64, OWNER_A, invoice_id),
        ).fetchone()
        assert approval is not None
        conn.execute(
            """
            INSERT INTO core.payment_intent_links (
                payment_intent_id, tenant_id, invoice_id, approval_id, created_at, gate_created_at
            )
            VALUES (%s, %s, %s, %s, %s, %s),
                   (%s, %s, %s, %s, %s, %s),
                   (%s, %s, %s, %s, %s, NULL)
            """,
            (
                intent_id, TENANT_A, invoice_id, approval_id, now, now,
                new_id("pi"), TENANT_A, invoice_id, approval_id, now + timedelta(minutes=1), now - timedelta(minutes=1),
                new_id("pi"), TENANT_A, invoice_id, approval_id, now + timedelta(minutes=2),
            ),
        )

    def get_intent(*, payment_intent_id: str) -> dict[str, Any] | None:
        assert payment_intent_id == intent_id
        if gate_result == "unavailable":
            raise UpstreamToolError("UPSTREAM_UNAVAILABLE", "Gate down")
        if gate_result == "missing":
            return None
        return {
            "payment_intent_id": intent_id,
            "tenant_id": TENANT_A,
            "invoice_id": invoice_id,
            "purchase_order_id": None,
            "approval_id": approval_id,
            **approval,
            "status": gate_result,
            "channel": "bank_transfer",
            "gate_reasons": [],
            "rail": {"rail_txn_id": "rail-test" if settled_at else None, "failure_code": None},
            "transfer_memo": "Test invoice",
            "created_at": now.isoformat(),
            "authorized_at": now.isoformat(),
            "executed_at": settled_at,
            "settled_at": settled_at,
            "expires_at": None,
        }

    monkeypatch.setattr(client.app.state.gate, "get_intent", get_intent)
    result = client.get(f"/m/invoices/{invoice_id}", headers=headers["owner"])
    assert result.status_code == 200, result.text
    body = result.json()
    MerchantInvoice.model_validate(body)
    if gate_result in {"unavailable", "missing"}:
        assert body["payment"] is None
        assert any(record.levelname == "WARNING" and intent_id in record.message for record in caplog.records)
    else:
        assert body["payment"] == {
            "payment_intent_id": intent_id,
            "status": gate_result,
            "channel": "bank_transfer",
            "settled_at": settled_at,
        }


@pytest.mark.db
def test_invoice_detail_without_payment_link_skips_gate(invoice_actions):
    client, invoice_id, headers = invoice_actions
    result = client.get(f"/m/invoices/{invoice_id}", headers=headers["owner"])
    assert result.status_code == 200, result.text
    assert result.json()["payment"] is None


@pytest.mark.db
@pytest.mark.parametrize(
    ("action", "role", "before", "after", "http_status", "approval_reason"),
    [
        ("schedule", "accountant", "approved", "scheduled", 200, None),
        ("schedule", "owner", "scheduled", "scheduled", 200, None),
        ("pay-now", "owner", "scheduled", "scheduled", 202, None),
        ("pay-now", "owner", "approved", "scheduled", 202, None),
        ("cancel-payment", "owner", "scheduled", "pending_approval", 200, "OWNER_CANCELLED"),
        ("reinvestigate", "accountant", "blocked", "investigating", 202, None),
        ("reinvestigate", "owner", "scheduled", "investigating", 202, "NEW_JOB"),
        ("reject", "owner", "scheduled", "rejected", 200, "OWNER_CANCELLED"),
    ],
)
def test_invoice_action_commits_state_and_event(
    invoice_actions, seeded_db, fixed_clock, action, role, before, after, http_status, approval_reason,
):
    client, invoice_id, headers = invoice_actions
    with seeded_db.connect() as conn:
        conn.execute(
            """
            UPDATE core.invoices SET status = %s, severity = 'yellow', scheduled_for = %s
            WHERE invoice_id = %s
            """,
            (before, "2026-12-03" if before == "scheduled" else None, invoice_id),
        )
        if before in {"approved", "scheduled"}:
            approval = conn.execute(
                """
                INSERT INTO core.approvals (
                    approval_id, tenant_id, invoice_id, status, amount_vnd, payee_account_id,
                    channel, intent_hash, method, approver_user_id
                )
                SELECT %s, i.tenant_id, i.invoice_id, 'active', i.total_vnd, va.vendor_account_id,
                       'bank_transfer', %s, 'single', %s
                FROM core.invoices i JOIN core.vendor_accounts va
                  ON va.tenant_id = i.tenant_id AND va.vendor_id = i.vendor_id
                WHERE i.invoice_id = %s AND va.status = 'verified' LIMIT 1
                RETURNING approval_id
                """,
                (new_id("apv"), "a" * 64, OWNER_A, invoice_id),
            ).fetchone()
            assert approval is not None

    body = {"scheduled_for": "2026-12-04"} if action == "schedule" else {}
    if action == "reject":
        body = {"reason_code": "OTHER"}
    path = f"/m/invoices/{invoice_id}:{action}"
    request_headers = {**headers[role], "Idempotency-Key": "invoice-action"}
    result = client.post(path, json=body, headers=request_headers)
    assert result.status_code == http_status, result.text
    replay = client.post(path, json=body, headers=request_headers)
    assert (replay.status_code, replay.json()) == (http_status, result.json())

    with seeded_db.connect() as conn:
        invoice = conn.execute(
            "SELECT status, scheduled_for FROM core.invoices WHERE invoice_id = %s", (invoice_id,),
        ).fetchone()
        (event,) = conn.execute(
            """
            SELECT o.data, s.data AS sse_data FROM core.outbox o
            JOIN core.sse_events s USING (event_id)
            WHERE o.type = 'invoice.status_changed' AND o.data->>'invoice_id' = %s
            """,
            (invoice_id,),
        ).fetchall()
        assert event["data"] == event["sse_data"] == {
            "invoice_id": invoice_id, "from": before, "to": after, "severity": "yellow",
        }
        assert invoice["status"] == after
        if before in {"approved", "scheduled"}:
            approval = conn.execute(
                "SELECT status, superseded_reason FROM core.approvals WHERE invoice_id = %s", (invoice_id,),
            ).fetchone()
            assert approval == {
                "status": "superseded" if approval_reason else "active",
                "superseded_reason": approval_reason,
            }

        if action == "reinvestigate":
            new_job_id = result.json()["job_id"]
            assert result.json() == {"job_id": new_job_id}
            jobs = conn.execute(
                "SELECT job_id, status, task_type, subject FROM core.jobs WHERE invoice_id = %s",
                (invoice_id,),
            ).fetchall()
            assert len(jobs) == 2
            assert {
                "job_id": new_job_id, "status": "queued", "task_type": "investigate_invoice",
                "subject": {"invoice_id": invoice_id},
            } in jobs
        elif after == "scheduled":
            expected_date = body.get("scheduled_for", fixed_clock.today().isoformat())
            assert result.json()["status"] == after
            assert result.json()["scheduled_for"] == invoice["scheduled_for"].isoformat() == expected_date
        elif action == "cancel-payment":
            assert result.json()["status"] == after
            assert result.json()["scheduled_for"] is invoice["scheduled_for"] is None


@pytest.mark.db
@pytest.mark.parametrize(
    ("action", "role", "state", "review_only", "expected"),
    [
        ("schedule", "owner", "pending_approval", False, 409),
        ("schedule", "store_manager", "approved", False, 403),
        ("schedule", "owner", "approved", True, 409),
        ("pay-now", "accountant", "scheduled", False, 403),
        ("pay-now", "owner", "scheduled", True, 409),
        ("cancel-payment", "owner", "paying", False, 409),
        ("reinvestigate", "owner", "paid", False, 409),
        ("reinvestigate", "store_manager", "blocked", False, 403),
        ("schedule", "owner", None, False, 404),
    ],
)
def test_invoice_action_rejects_invalid_requests(invoice_actions, seeded_db, action, role, state, review_only, expected):
    client, invoice_id, headers = invoice_actions
    with seeded_db.connect() as conn:
        if state is not None:
            conn.execute("UPDATE core.invoices SET status = %s WHERE invoice_id = %s", (state, invoice_id))
        else:
            invoice_id = new_id("inv")
        if review_only:
            conn.execute("UPDATE core.mandates SET mode = 'review_only' WHERE tenant_id = %s", (TENANT_A,))

    body = {"scheduled_for": "2026-12-04"} if action == "schedule" else {}
    response = client.post(
        f"/m/invoices/{invoice_id}:{action}", json=body,
        headers={**headers[role], "Idempotency-Key": "invalid-action"},
    )
    assert response.status_code == expected, response.text
    if expected == 409:
        assert response.json()["code"] == "INVALID_STATE"
        assert response.json()["current_status"] == state
    if review_only:
        assert response.json()["errors"] == [{"field": "mandate", "code": "MANDATE_REVIEW_ONLY"}]
    if expected == 404:
        assert response.json()["code"] == "NOT_FOUND"


@pytest.mark.db
@pytest.mark.parametrize("value", ["2026-11-28T00:00:00", 1795824000])
def test_schedule_requires_local_date(invoice_actions, value):
    client, invoice_id, headers = invoice_actions
    response = client.post(
        f"/m/invoices/{invoice_id}:schedule",
        json={"scheduled_for": value},
        headers={**headers["owner"], "Idempotency-Key": "invalid-schedule-date"},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "VALIDATION_FAILED"


@pytest.fixture
def vendor_actions(seeded_db, merchant_db, fixed_clock):
    identity = FakeIdentityProvider()
    client = TestClient(
        create_merchant_app(
            CoreSettings(database_url=merchant_db.dsn),
            db=merchant_db, sim_world=StubSim(), gate_client=StubGate(db=seeded_db),
            jwks_verifier=StaticJwksVerifier(identity.jwks()), clock=fixed_clock,
        )
    )
    vendor_id = new_id("ven")
    with seeded_db.connect() as conn:
        conn.execute(
            """
            INSERT INTO core.vendors (vendor_id, tenant_id, name, tax_id, phone_on_file, created_at)
            VALUES (%s, %s, 'Công ty TNHH Đá Sạch', '0123456789', '0901234567', %s)
            """,
            (vendor_id, TENANT_A, fixed_clock.now()),
        )
        manager = conn.execute(
            "SELECT user_id FROM core.users WHERE tenant_id = %s AND role = 'store_manager' ORDER BY user_id LIMIT 1",
            (TENANT_A,),
        ).fetchone()

    headers = {}
    for role, user_id in (("owner", OWNER_A), ("accountant", ACCOUNTANT_A), ("store_manager", manager["user_id"])):
        session = client.post(
            "/m/auth/session", json={"momo_token": identity.issue_momo_token(user_id, TENANT_A)}
        )
        assert session.status_code == 200
        headers[role] = {"Authorization": f"Bearer {session.json()['session_jwt']}"}
    return client, headers, vendor_id, identity


def _vendor_post(actions, path, body, *, role="owner", key=None):
    client, headers, _, _ = actions
    return client.post(path, json=body, headers={**headers[role], "Idempotency-Key": key or new_id("req")})


@pytest.mark.parametrize("different_invoice", [False, True])
def test_register_vendor_locks_idempotency_before_reading_invoice(monkeypatch, different_invoice):
    from contextlib import nullcontext
    from types import SimpleNamespace

    from paymatch_contracts.merchant import CreateVendorRequest

    import core.entrypoints.merchant_api as merchant_api
    from core.shared.errors import ProblemError

    original = CreateVendorRequest(invoice_id=new_id("inv"), phone_on_file="0907654321")
    body = original.model_copy(update={"invoice_id": new_id("inv")}) if different_invoice else original
    statements = []
    def execute(sql, params=()):
        statements.append(sql)
        if "pg_advisory_xact_lock" in sql:
            row = None
        elif "FROM core.idempotency_keys" in sql:
            row = {"request_hash": merchant_api._hash_request(original.model_dump_json()),
                   "status_code": 201, "response_body": {"vendor_id": "cached"}}
        else:
            pytest.fail("Idempotency replay/conflict must precede invoice reads and every mutation")
        return SimpleNamespace(fetchone=lambda: row)
    conn = SimpleNamespace(execute=execute)
    db = SimpleNamespace(connect=lambda **kwargs: nullcontext(conn))
    app = create_merchant_app(CoreSettings(), db=db)
    endpoint = next(route.endpoint for route in app.routes if route.path == "/m/vendors" and "POST" in route.methods)
    args = (body, SimpleNamespace(url=SimpleNamespace(path="/m/vendors")))
    kwargs = {"idempotency_key": "same-key", "principal": SimpleNamespace(tenant_id=TENANT_A, user_id=OWNER_A, role="owner")}
    if different_invoice:
        with pytest.raises(ProblemError) as exc:
            endpoint(*args, **kwargs)
        assert (exc.value.status, exc.value.code) == (409, "IDEMPOTENCY_KEY_REUSED")
    else:
        assert endpoint(*args, **kwargs).status_code == 201
    assert "pg_advisory_xact_lock" in statements[0]
    assert "FROM core.idempotency_keys" in statements[1]


@pytest.mark.db
def test_register_vendor_links_reinvestigates_without_creating_payee(invoice_actions, seeded_db):
    from paymatch_contracts.merchant import Vendor

    client, invoice_id, headers = invoice_actions
    with seeded_db.connect() as conn:
        before = conn.execute("SELECT * FROM core.invoices WHERE invoice_id = %s", (invoice_id,)).fetchone()
        conn.execute(
            """
            INSERT INTO core.approvals (
                approval_id, tenant_id, invoice_id, status, amount_vnd, payee_account_id,
                channel, intent_hash, method, approver_user_id
            )
            SELECT %s, i.tenant_id, i.invoice_id, 'active', i.total_vnd, va.vendor_account_id,
                   'bank_transfer', %s, 'single', %s
            FROM core.invoices i JOIN core.vendor_accounts va
              ON va.tenant_id = i.tenant_id AND va.vendor_id = i.vendor_id
            WHERE i.invoice_id = %s AND va.status = 'verified' LIMIT 1
            """,
            (new_id("apv"), "a" * 64, OWNER_A, invoice_id),
        )
        conn.execute(
            "UPDATE core.invoices SET status = 'scheduled', scheduled_for = '2026-12-03', "
            "vendor_id = NULL, seller_tax_id = '0999999999' WHERE invoice_id = %s", (invoice_id,),
        )
        conn.execute(
            "INSERT INTO core.vendors (vendor_id, tenant_id, name, tax_id, phone_on_file, created_at) "
            "VALUES (%s, %s, 'Other tenant supplier', '0999999999', '0901111222', now())",
            (new_id("ven"), TENANT_B),
        )
        unrelated = conn.execute("SELECT * FROM core.vendors WHERE vendor_id = %s", (before["vendor_id"],)).fetchone()
    body = {"invoice_id": invoice_id, "phone_on_file": "0907654321", "email": "supplier@example.test"}
    request_headers = {**headers["owner"], "Idempotency-Key": "register-vendor"}
    result = client.post("/m/vendors", json=body, headers=request_headers)
    assert result.status_code == 201, result.text
    vendor = Vendor.model_validate(result.json())
    assert vendor.name == before["untrusted"]["seller_name"]["text"]
    assert vendor.tax_id == "0999999999"
    assert vendor.phone_on_file_masked == "0907***321"
    replay = client.post("/m/vendors", json=body, headers=request_headers)
    assert (replay.status_code, replay.json()) == (201, result.json())
    with seeded_db.connect() as conn:
        invoice = conn.execute("SELECT * FROM core.invoices WHERE invoice_id = %s", (invoice_id,)).fetchone()
        assert invoice["vendor_id"] == vendor.vendor_id
        assert invoice["status"] == "investigating"
        assert invoice["scheduled_for"] is None
        assert invoice["version"] == before["version"] + 1
        assert conn.execute("SELECT * FROM core.vendors WHERE vendor_id = %s", (before["vendor_id"],)).fetchone() == unrelated
        assert conn.execute("SELECT count(*) AS n FROM core.vendor_accounts WHERE vendor_id = %s", (vendor.vendor_id,)).fetchone()["n"] == 0
        assert conn.execute("SELECT count(*) AS n FROM core.jobs WHERE invoice_id = %s", (invoice_id,)).fetchone()["n"] == 2
        assert conn.execute("SELECT status, superseded_reason FROM core.approvals WHERE invoice_id = %s", (invoice_id,)).fetchone() == {
            "status": "superseded", "superseded_reason": "NEW_JOB",
        }
        audit = conn.execute(
            "SELECT action FROM core.audit_events WHERE data->>'invoice_id' = %s ORDER BY action", (invoice_id,),
        ).fetchall()
        assert [row["action"] for row in audit] == ["invoice.vendor_linked", "vendor.created"]
        assert conn.execute(
            "SELECT count(*) AS n FROM core.outbox WHERE type = 'invoice.status_changed' AND data->>'invoice_id' = %s",
            (invoice_id,),
        ).fetchone()["n"] == 1


@pytest.mark.db
def test_register_vendor_reuses_tax_id_without_overwriting_contacts(invoice_actions, seeded_db):
    client, invoice_id, headers = invoice_actions
    with seeded_db.connect() as conn:
        conn.execute("UPDATE core.invoices SET status = 'pending_approval' WHERE invoice_id = %s", (invoice_id,))
        vendor_before = conn.execute(
            "SELECT v.* FROM core.vendors v JOIN core.invoices i USING (vendor_id) WHERE i.invoice_id = %s", (invoice_id,),
        ).fetchone()
    result = client.post(
        "/m/vendors", json={"invoice_id": invoice_id, "phone_on_file": "0907654321", "email": "new@example.test"},
        headers={**headers["owner"], "Idempotency-Key": "reuse-vendor"},
    )
    assert result.status_code == 200, result.text
    assert result.json()["vendor_id"] == vendor_before["vendor_id"]
    with seeded_db.connect() as conn:
        assert conn.execute("SELECT * FROM core.vendors WHERE vendor_id = %s", (vendor_before["vendor_id"],)).fetchone() == vendor_before
        assert conn.execute("SELECT count(*) AS n FROM core.jobs WHERE invoice_id = %s", (invoice_id,)).fetchone()["n"] == 2


@pytest.mark.db
@pytest.mark.parametrize("role", ["accountant", "store_manager"])
def test_register_vendor_requires_owner(invoice_actions, role):
    client, invoice_id, headers = invoice_actions
    result = client.post(
        "/m/vendors", json={"invoice_id": invoice_id, "phone_on_file": "0907654321"},
        headers={**headers[role], "Idempotency-Key": "forbidden-vendor"},
    )
    assert result.status_code == 403


@pytest.mark.db
@pytest.mark.parametrize("missing", ["tax_id", "name"])
def test_register_vendor_requires_parsed_seller_identity(invoice_actions, seeded_db, missing):
    client, invoice_id, headers = invoice_actions
    with seeded_db.connect() as conn:
        conn.execute("UPDATE core.invoices SET status = 'pending_approval' WHERE invoice_id = %s", (invoice_id,))
        if missing == "tax_id":
            conn.execute("UPDATE core.invoices SET seller_tax_id = '' WHERE invoice_id = %s", (invoice_id,))
        else:
            conn.execute("UPDATE core.invoices SET untrusted = '{}'::jsonb WHERE invoice_id = %s", (invoice_id,))
    result = client.post(
        "/m/vendors", json={"invoice_id": invoice_id, "phone_on_file": "0907654321"},
        headers={**headers["owner"], "Idempotency-Key": "missing-vendor-identity"},
    )
    assert result.status_code == 400
    assert result.json()["code"] == "VALIDATION_FAILED"
    assert {"field": missing, "code": "required"} in result.json()["errors"]


@pytest.mark.db
def test_register_vendor_cannot_read_cross_tenant_invoice(invoice_actions, seeded_db):
    client, _, headers = invoice_actions
    foreign_invoice, foreign_doc = new_id("inv"), new_id("doc")
    with seeded_db.connect() as conn:
        conn.execute(
            "INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, received_at) "
            "VALUES (%s, %s, 'xml', %s, %s, now())", (foreign_doc, TENANT_B, "b" * 64, b"<foreign/>"),
        )
        conn.execute(
            "INSERT INTO core.invoices (invoice_id, tenant_id, document_id, invoice_type, source, status) "
            "VALUES (%s, %s, %s, 'goods', 'upload', 'pending_approval')", (foreign_invoice, TENANT_B, foreign_doc),
        )
    result = client.post(
        "/m/vendors", json={"invoice_id": foreign_invoice, "phone_on_file": "0907654321"},
        headers={**headers["owner"], "Idempotency-Key": "foreign-vendor"},
    )
    assert result.status_code == 404


@pytest.mark.db
@pytest.mark.parametrize("status", ["investigating", "paid", "paying", "rejected", "escrow_held"])
def test_register_vendor_respects_reinvestigation_states(invoice_actions, seeded_db, status):
    client, invoice_id, headers = invoice_actions
    with seeded_db.connect() as conn:
        conn.execute("UPDATE core.invoices SET status = %s WHERE invoice_id = %s", (status, invoice_id))
    result = client.post(
        "/m/vendors", json={"invoice_id": invoice_id, "phone_on_file": "0907654321"},
        headers={**headers["owner"], "Idempotency-Key": "invalid-vendor-state"},
    )
    assert result.status_code == 409
    assert result.json()["current_status"] == status


def _account_change_path(actions):
    return f"/m/vendors/{actions[2]}/account-changes"


def _account_change_body(target="verified"):
    return {
        "target_status": target,
        "proposed_account": {"bank_code": "VCB", "account_number": "990123456", "account_name": "CTY TNHH DA SACH"},
        "origin": {"kind": "manual", "ref_id": None},
    }


def _create_verification(actions, target="verified"):
    response = _vendor_post(actions, _account_change_path(actions), _account_change_body(target), role="accountant")
    assert response.status_code == 201, response.text
    return response.json()["verification_id"]


def _preview_proof(actions, verification_id, payload=None, *, jti=None):
    client, headers, _, identity = actions
    response = client.post(
        "/m/step-up-previews",
        json={"action": "approve_vendor_verification", "resource_id": verification_id, "payload": payload or {}},
        headers=headers["owner"],
    )
    assert response.status_code == 200, response.text
    return identity.issue_auth_proof(OWNER_A, response.json()["action_hash"], jti=jti)


@pytest.mark.db
def test_vendor_reads_and_account_change(vendor_actions, seeded_db, fixed_clock):
    from paymatch_contracts.merchant import VendorDetail, VendorPage, VendorVerification, VendorVerificationPage

    client, headers, vendor_id, _ = vendor_actions
    contract_id, item_id = new_id("ctr"), new_id("itm")
    with seeded_db.connect() as conn:
        conn.execute(
            "INSERT INTO core.vendor_contracts (contract_id, vendor_id, tenant_id, status, valid_from) "
            "VALUES (%s, %s, %s, 'draft', %s)",
            (contract_id, vendor_id, TENANT_A, fixed_clock.now().date()),
        )
        conn.execute(
            "INSERT INTO core.contract_items (item_id, contract_id, tenant_id, sku, name, base_unit, "
            "pack_spec, pack_qty, unit_price, vat_rate) VALUES (%s, %s, %s, 'ICE', 'Đá', 'kg', 'bao', '2', '5000', '10')",
            (item_id, contract_id, TENANT_A),
        )
    page = client.get("/m/vendors", params={"status": "active", "q": "0123456789"}, headers=headers["accountant"])
    assert page.status_code == 200
    assert [vendor.vendor_id for vendor in VendorPage.model_validate(page.json()).items] == [vendor_id]
    assert page.json()["items"][0]["account_status"] is None
    with seeded_db.connect() as conn:
        for status in ("escrow_only", "retired"):
            conn.execute(
                "INSERT INTO core.vendor_accounts (vendor_account_id, vendor_id, tenant_id, kind, account_name, status) "
                "VALUES (%s, %s, %s, 'bank_account', 'DA SACH', %s)",
                (new_id("vac"), vendor_id, TENANT_A, status),
            )
    escrow_page = client.get("/m/vendors", params={"q": "0123456789"}, headers=headers["owner"]).json()
    assert escrow_page["items"][0]["account_status"] == "escrow_only"
    first = client.get("/m/vendors", params={"limit": 1}, headers=headers["owner"]).json()
    second = client.get("/m/vendors", params={"limit": 1, "cursor": first["next_cursor"]}, headers=headers["owner"]).json()
    assert first["next_cursor"] == "1"
    assert first["items"][0]["vendor_id"] != second["items"][0]["vendor_id"]
    detail = client.get(f"/m/vendors/{vendor_id}", headers=headers["accountant"])
    assert detail.status_code == 200
    vendor = VendorDetail.model_validate(detail.json())
    assert vendor.phone_on_file_masked == "0901***567"
    assert vendor.contracts[0].items[0].item_id == item_id
    assert vendor.contracts[0].items[0].unit_price == "5000"
    assert "phone_on_file" not in detail.json()

    body = _account_change_body()
    response = _vendor_post(vendor_actions, _account_change_path(vendor_actions), body, role="accountant", key="same")
    assert response.status_code == 201, response.text
    verification = VendorVerification.model_validate(response.json())
    assert verification.status == "pending"
    assert verification.proposed_account.model_dump() == body["proposed_account"]
    replay = _vendor_post(vendor_actions, _account_change_path(vendor_actions), body, role="accountant", key="same")
    assert replay.json() == response.json()

    details_path = f"/m/vendor-verifications/{verification.verification_id}"
    fetched = client.get(details_path, headers=headers["accountant"])
    assert fetched.json() == response.json()
    listed = client.get(
        "/m/vendor-verifications", params={"status": "pending", "vendor_id": vendor_id}, headers=headers["accountant"],
    )
    assert listed.status_code == 200
    assert VendorVerificationPage.model_validate(listed.json()).items == [verification]


@pytest.mark.db
def test_vendor_account_change_blocks_personal_accounts_and_store_managers(vendor_actions):
    body = _account_change_body()
    body["proposed_account"]["account_name"] = "Nguyễn Thị Lan"
    path = _account_change_path(vendor_actions)
    personal = _vendor_post(vendor_actions, path, body)
    assert personal.status_code == 422
    assert personal.json()["code"] == "VALIDATION_FAILED"
    assert personal.json()["errors"] == [{"field": "proposed_account", "code": "PERSONAL_ACCOUNT_NOT_ALLOWED"}]
    forbidden = _vendor_post(vendor_actions, path, _account_change_body(), role="store_manager")
    assert forbidden.status_code == 403


def _add_vendor_accounts(db, vendor_id, now):
    accounts = [new_id("vac") for _ in range(3)]
    with db.connect() as conn:
        for account_id, kind, verified_at in zip(
            accounts, ("bank_account", "bank_account", "card_merchant"), (now - timedelta(days=1), now, now),
        ):
            conn.execute(
                "INSERT INTO core.vendor_accounts (vendor_account_id, vendor_id, tenant_id, kind, account_name, status, verified_at) "
                "VALUES (%s, %s, %s, %s, 'CTY TNHH DA SACH', 'verified', %s)",
                (account_id, vendor_id, TENANT_A, kind, verified_at),
            )
    return accounts


@pytest.mark.db
def test_approve_verified_vendor_account_retires_only_old_banks(vendor_actions, seeded_db, fixed_clock):
    from paymatch_contracts.merchant import ApproveVendorVerificationResponse

    verification_id = _create_verification(vendor_actions)
    path = f"/m/vendor-verifications/{verification_id}"
    old, most_recent, card = _add_vendor_accounts(seeded_db, vendor_actions[2], fixed_clock.now())

    approve = _vendor_post(vendor_actions, path + ":approve", {"auth_proof": _preview_proof(vendor_actions, verification_id)})
    assert approve.status_code == 400
    assert approve.json()["code"] == "VALIDATION_FAILED"
    for result, note in (("not_reachable", "Lần đầu"), ("confirmed", "Lần hai")):
        callback = _vendor_post(vendor_actions, path + ":record-callback", {"result": result, "note": note}, role="accountant")
        assert callback.status_code == 200
        assert callback.json()["callback"]["note"] == note
        assert callback.json()["callback"]["called_phone_on_file"] is True
        assert callback.json()["callback"]["by_user_id"] == ACCOUNTANT_A

    proof = _preview_proof(vendor_actions, verification_id)
    forbidden = _vendor_post(vendor_actions, path + ":approve", {"auth_proof": proof}, role="accountant")
    assert forbidden.status_code == 403
    response = _vendor_post(vendor_actions, path + ":approve", {"auth_proof": proof})
    assert response.status_code == 200, response.text
    approved = ApproveVendorVerificationResponse.model_validate(response.json())
    assert approved.verification.status == "approved"
    assert approved.verification.callback.result == "confirmed"
    assert approved.account.status == "verified"
    assert approved.account.account_number_masked == "****3456"
    with seeded_db.connect() as conn:
        statuses = conn.execute(
            "SELECT vendor_account_id, status FROM core.vendor_accounts WHERE vendor_account_id = ANY(%s)",
            ([old, most_recent, card],),
        ).fetchall()
        assert {row["vendor_account_id"]: row["status"] for row in statuses} == {
            old: "retired", most_recent: "retired", card: "verified",
        }
        event = conn.execute("SELECT data FROM core.outbox WHERE type = 'vendor_account.changed'").fetchone()
    assert event["data"] == {
        "vendor_id": vendor_actions[2], "vendor_account_id": approved.account.vendor_account_id,
        "status": "verified", "retired_account_id": most_recent,
    }


@pytest.mark.db
@pytest.mark.parametrize("changed", ["evidence_note", "callback"])
def test_vendor_approval_proof_rejects_stale_payload(vendor_actions, changed):
    verification_id = _create_verification(vendor_actions)
    path = f"/m/vendor-verifications/{verification_id}"
    callback = _vendor_post(vendor_actions, path + ":record-callback", {"result": "confirmed"})
    assert callback.status_code == 200
    proof = _preview_proof(vendor_actions, verification_id, {"evidence_note": "Review A"})
    if changed == "callback":
        assert _vendor_post(vendor_actions, path + ":record-callback", {"result": "denied_by_vendor"}).status_code == 200
    response = _vendor_post(vendor_actions, path + ":approve", {
        "auth_proof": proof, "evidence_note": "Review B" if changed == "evidence_note" else "Review A",
    })
    assert response.status_code == 403
    assert response.json()["code"] == "STEP_UP_INVALID"


@pytest.mark.db
def test_reject_vendor_verification_closes_pending_request(vendor_actions):
    verification_id = _create_verification(vendor_actions)
    path = f"/m/vendor-verifications/{verification_id}"
    proof = _preview_proof(vendor_actions, verification_id)
    response = _vendor_post(vendor_actions, path + ":reject", {"note": "Sai hồ sơ"})
    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert response.json()["decision_note"] == "Sai hồ sơ"
    for action, body in (("approve", {"auth_proof": proof}), ("reject", {}), ("record-callback", {"result": "confirmed"})):
        invalid = _vendor_post(vendor_actions, path + ":" + action, body)
        assert invalid.status_code == 409
        assert invalid.json()["code"] == "INVALID_STATE"


@pytest.mark.db
def test_step_up_preview_validates_action_role_and_tenant(vendor_actions, seeded_db):
    from psycopg.types.json import Jsonb

    client, headers, _, _ = vendor_actions
    verification_id = new_id("vvf")
    with seeded_db.connect() as conn:
        other = conn.execute("SELECT vendor_id, tenant_id FROM core.vendors WHERE tenant_id <> %s LIMIT 1", (TENANT_A,)).fetchone()
        conn.execute(
            """
            INSERT INTO core.vendor_verifications (verification_id, vendor_id, tenant_id, target_status, proposed_account, origin, status)
            VALUES (%s, %s, %s, 'verified', %s, %s, 'pending')
            """,
            (verification_id, other["vendor_id"], other["tenant_id"], Jsonb(_account_change_body()["proposed_account"]),
             Jsonb({"kind": "manual", "ref_id": None})),
        )
    body = {"action": "approve_vendor_verification", "resource_id": verification_id, "payload": {}}
    for payload, role, status, code in (
        ({**body, "action": "create_vendor"}, "owner", 400, "VALIDATION_FAILED"),
        (body, "owner", 404, "NOT_FOUND"),
        (body, "accountant", 403, "ROLE_NOT_ALLOWED"),
    ):
        response = client.post("/m/step-up-previews", json=payload, headers=headers[role])
        assert response.status_code == status
        assert response.json()["code"] == code


def _insert_vendor_test_invoice(conn, vendor_id, reason, *, status="blocked", account_number=None, total_vnd=10000, store_id=None):
    from psycopg.types.json import Jsonb

    document_id, invoice_id = new_id("doc"), new_id("inv")
    conn.execute(
        "INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, received_at) "
        "VALUES (%s, %s, 'xml', %s, %s, now())",
        (document_id, TENANT_A, document_id, b"<test/>"),
    )
    conn.execute(
        """
        INSERT INTO core.invoices (invoice_id, tenant_id, document_id, vendor_id, invoice_type, source,
                                   status, severity, reason_codes, untrusted, total_vnd, store_id)
        VALUES (%s, %s, %s, %s, 'goods', 'upload', %s, 'red', %s, %s, %s, %s)
        """,
        (invoice_id, TENANT_A, document_id, vendor_id, status, [reason],
         Jsonb({"bank_accounts": [{"number": account_number}]} if account_number else {}), total_vnd, store_id),
    )
    return invoice_id


@pytest.mark.db
def test_approve_escrow_only_preserves_verified_bank_and_blocked_invoice(vendor_actions, seeded_db, worker_db, fixed_clock):
    from core.entrypoints.worker import process_core_outbox_once

    vendor_id = vendor_actions[2]
    _, bank, _ = _add_vendor_accounts(seeded_db, vendor_id, fixed_clock.now())
    with seeded_db.connect() as conn:
        invoice_id = _insert_vendor_test_invoice(conn, vendor_id, "PAYEE_CHANGE_REQUEST")

    verification_id = _create_verification(vendor_actions, "escrow_only")
    path = f"/m/vendor-verifications/{verification_id}:approve"
    missing = _vendor_post(vendor_actions, path, {"auth_proof": _preview_proof(vendor_actions, verification_id)})
    assert missing.status_code == 400
    assert missing.json()["code"] == "VALIDATION_FAILED"
    evidence = {"evidence_note": "Đối chiếu hồ sơ"}
    response = _vendor_post(vendor_actions, path, {"auth_proof": _preview_proof(vendor_actions, verification_id, evidence), **evidence})
    assert response.status_code == 200, response.text
    assert response.json()["account"]["status"] == "escrow_only"
    assert response.json()["verification"]["evidence_note"] == evidence["evidence_note"]

    with worker_db.connect() as conn:
        process_core_outbox_once(conn, StubGate(db=seeded_db), clock=fixed_clock)
    with seeded_db.connect() as conn:
        assert conn.execute("SELECT status FROM core.vendor_accounts WHERE vendor_account_id = %s", (bank,)).fetchone()["status"] == "verified"
        assert conn.execute("SELECT status FROM core.invoices WHERE invoice_id = %s", (invoice_id,)).fetchone()["status"] == "blocked"
        assert conn.execute("SELECT job_id FROM core.jobs WHERE invoice_id = %s", (invoice_id,)).fetchone() is None
        event = conn.execute("SELECT data FROM core.outbox WHERE type = 'vendor_account.changed'").fetchone()["data"]
        assert event["status"] == "escrow_only"
        assert event["retired_account_id"] is None


@pytest.mark.db
def test_worker_reinvestigates_only_matching_blocked_vendor_invoices(vendor_actions, seeded_db, worker_db, fixed_clock):
    from core.entrypoints.worker import process_core_outbox_once

    vendor_id = vendor_actions[2]
    with seeded_db.connect() as conn:
        other_vendor = conn.execute(
            "SELECT vendor_id FROM core.vendors WHERE tenant_id = %s AND vendor_id <> %s LIMIT 1",
            (TENANT_A, vendor_id),
        ).fetchone()["vendor_id"]
        matching = _insert_vendor_test_invoice(conn, vendor_id, "PAYEE_CHANGE_REQUEST")
        other = _insert_vendor_test_invoice(conn, other_vendor, "PAYEE_CHANGE_REQUEST")
        unrelated = _insert_vendor_test_invoice(conn, vendor_id, "HIDDEN_INSTRUCTION")
        investigating = _insert_vendor_test_invoice(conn, vendor_id, "PAYEE_CHANGE_REQUEST", status="investigating")

    verification_id = _create_verification(vendor_actions)
    path = f"/m/vendor-verifications/{verification_id}"
    assert _vendor_post(vendor_actions, path + ":record-callback", {"result": "confirmed"}).status_code == 200
    proof = _preview_proof(vendor_actions, verification_id)
    assert _vendor_post(vendor_actions, path + ":approve", {"auth_proof": proof}).status_code == 200

    with worker_db.connect() as conn:
        assert process_core_outbox_once(conn, StubGate(db=seeded_db), clock=fixed_clock) == 1
        process_core_outbox_once(conn, StubGate(db=seeded_db), clock=fixed_clock)
    with seeded_db.connect() as conn:
        ids = [matching, other, unrelated, investigating]
        rows = conn.execute("SELECT invoice_id, status FROM core.invoices WHERE invoice_id = ANY(%s)", (ids,)).fetchall()
        assert {row["invoice_id"]: row["status"] for row in rows} == {
            matching: "investigating", other: "blocked", unrelated: "blocked", investigating: "investigating",
        }
        jobs = conn.execute("SELECT invoice_id, status FROM core.jobs WHERE invoice_id = ANY(%s)", (ids,)).fetchall()
        assert jobs == [{"invoice_id": matching, "status": "queued"}]
        events = conn.execute("SELECT data FROM core.outbox WHERE type = 'invoice.status_changed'").fetchall()
        assert [row["data"] for row in events] == [
            {"invoice_id": matching, "from": "blocked", "to": "investigating", "severity": "red"},
        ]


@pytest.mark.db
def test_approved_escrow_only_does_not_suppress_payee_change_request(vendor_actions, seeded_db, internal_db, fixed_clock):
    from core.ingest.application.ingest_invoice import queue_invoice_investigation

    evidence = {"evidence_note": "Đối chiếu hồ sơ"}
    verification_id = _create_verification(vendor_actions, "escrow_only")
    proof = _preview_proof(vendor_actions, verification_id, evidence)
    assert _vendor_post(vendor_actions, f"/m/vendor-verifications/{verification_id}:approve", {
        "auth_proof": proof, **evidence,
    }).status_code == 200
    with seeded_db.connect() as conn:
        invoice_id = _insert_vendor_test_invoice(
            conn, vendor_actions[2], "PAYEE_CHANGE_REQUEST", status="investigating",
            account_number=_account_change_body()["proposed_account"]["account_number"],
        )
        job_id = queue_invoice_investigation(conn, tenant_id=TENANT_A, invoice_id=invoice_id, now=fixed_clock.now())

    cfg = CoreSettings(database_url=internal_db.dsn, internal_agent_service_key="k")
    client = TestClient(create_internal_app(cfg, db=internal_db, sim_world=StubSim(), gate_client=StubGate(db=seeded_db), clock=fixed_clock))
    headers = {"X-Service-Key": "k"}
    claimed = client.post("/internal/jobs:claim", json={"worker_id": "w1"}, headers=headers)
    assert claimed.status_code == 200
    assert claimed.json()["job_id"] == job_id
    completed = client.post(
        f"/internal/jobs/{job_id}:complete",
        json={"worker_id": "w1", "attempt": 1, "result": {
            "brief": {"lines": ["Kiểm tra tài khoản."], "cited_evidence": [], "model": "fake", "prompt_hash": "sha256:b"},
        }},
        headers=headers,
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["invoice_status"] == "blocked"
    with seeded_db.connect() as conn:
        row = conn.execute("SELECT reason_codes FROM core.invoices WHERE invoice_id = %s", (invoice_id,)).fetchone()
        assert "PAYEE_CHANGE_REQUEST" in row["reason_codes"]


@pytest.mark.db
def test_vendor_approval_rejects_used_proof_jti(vendor_actions):
    first, second = (_create_verification(vendor_actions) for _ in range(2))
    prefix = "/m/vendor-verifications/"
    jti = new_id("jti")
    for verification_id, expected in ((first, 200), (second, 403)):
        path = prefix + verification_id
        assert _vendor_post(vendor_actions, path + ":record-callback", {"result": "confirmed"}).status_code == 200
        proof = _preview_proof(vendor_actions, verification_id, jti=jti)
        response = _vendor_post(vendor_actions, path + ":approve", {"auth_proof": proof})
        assert response.status_code == expected, response.text
    assert response.json()["code"] == "STEP_UP_INVALID"


def _store_name(db, store_id: str) -> str:
    with db.connect() as conn:
        return conn.execute("SELECT name FROM core.stores WHERE store_id = %s", (store_id,)).fetchone()["name"]


@pytest.fixture
def purchase_orders(vendor_actions, seeded_db, fixed_clock):
    vendor_id = vendor_actions[2]
    today = fixed_clock.now().date()
    with seeded_db.connect() as conn:
        manager = conn.execute(
            "SELECT store_ids FROM core.users WHERE tenant_id = %s AND role = 'store_manager' ORDER BY user_id LIMIT 1",
            (TENANT_A,),
        ).fetchone()
        own_store = manager["store_ids"][0]
        other_store = conn.execute(
            "SELECT store_id FROM core.stores WHERE tenant_id = %s AND NOT (store_id = ANY(%s)) LIMIT 1",
            (TENANT_A, manager["store_ids"]),
        ).fetchone()["store_id"]
        for valid_from, valid_to, unit_price in (
            (today - timedelta(days=20), today - timedelta(days=1), "2100"),
            (today - timedelta(days=3), today, "2500.25"),
            (today + timedelta(days=1), None, "2900"),
        ):
            contract_id = new_id("ctr")
            conn.execute(
                "INSERT INTO core.vendor_contracts (contract_id, vendor_id, tenant_id, status, valid_from, valid_to) "
                "VALUES (%s, %s, %s, 'active', %s, %s)",
                (contract_id, vendor_id, TENANT_A, valid_from, valid_to),
            )
            conn.execute(
                "INSERT INTO core.contract_items (item_id, contract_id, tenant_id, sku, name, base_unit, "
                "pack_spec, pack_qty, unit_price, vat_rate) "
                "VALUES (%s, %s, %s, 'ICE', 'Đá', 'kg', 'bao', '2', %s, '8%%')",
                (new_id("itm"), contract_id, TENANT_A, unit_price),
            )
    return {"vendor_id": vendor_id, "store_id": own_store, "lines": [{"sku": "ICE", "quantity": "2.5"}]}, other_store


@pytest.mark.db
def test_purchase_order_prices_contract_packs_and_scopes_store_manager(vendor_actions, purchase_orders, seeded_db, fixed_clock):
    from paymatch_contracts.merchant import PurchaseOrder, PurchaseOrderPage

    client, headers, vendor_id, _ = vendor_actions
    body, other_store = purchase_orders
    path = "/m/purchase-orders"
    created = _vendor_post(vendor_actions, path, body, role="store_manager", key="own-po")
    assert created.status_code == 201, created.text
    po = PurchaseOrder.model_validate(created.json())
    assert po.lines[0].unit_price == "2500.25"
    assert po.total_vnd == 6751
    assert po.status == "open"
    assert _vendor_post(vendor_actions, path, body, role="store_manager", key="own-po").json() == created.json()

    other_body = {**body, "store_id": other_store}
    other = _vendor_post(vendor_actions, path, other_body, role="accountant", key="other-po")
    assert other.status_code == 201, other.text
    forbidden = _vendor_post(vendor_actions, path, other_body, role="store_manager", key="other-po")
    assert forbidden.status_code == 403

    # Only the active contract effective on the PO day names the item; draft, expired and future ones never do.
    with seeded_db.connect() as conn:
        conn.execute("UPDATE core.contract_items SET name = 'Đá hợp đồng cũ' WHERE sku = 'ICE' AND unit_price = '2100'")
        conn.execute("UPDATE core.contract_items SET name = 'Đá hợp đồng sau' WHERE sku = 'ICE' AND unit_price = '2900'")
        draft_id = new_id("ctr")
        conn.execute(
            "INSERT INTO core.vendor_contracts (contract_id, vendor_id, tenant_id, status, valid_from) "
            "VALUES (%s, %s, %s, 'draft', %s)",
            (draft_id, vendor_id, TENANT_A, fixed_clock.now().date()),
        )
        conn.execute(
            "INSERT INTO core.contract_items (item_id, contract_id, tenant_id, sku, name, base_unit, "
            "pack_spec, pack_qty, unit_price, vat_rate) VALUES (%s, %s, %s, 'ICE', 'Đá nháp', 'kg', 'bao', '2', '1', '8%%')",
            (new_id("itm"), draft_id, TENANT_A),
        )
        # Same SKU twice in the effective contract: the smallest item_id names it, as in pricing.
        effective = conn.execute(
            "SELECT contract_id, item_id FROM core.contract_items WHERE sku = 'ICE' AND unit_price = '2500.25'"
        ).fetchone()
        for suffix, name in (("0", "Đá bản sau"), ("Z", "Đá bản sau nữa")):
            conn.execute(
                "INSERT INTO core.contract_items (item_id, contract_id, tenant_id, sku, name, base_unit, "
                "pack_spec, pack_qty, unit_price, vat_rate) VALUES (%s, %s, %s, 'ICE', %s, 'kg', 'bao', '2', '2500.25', '8%%')",
                (effective["item_id"] + suffix, effective["contract_id"], TENANT_A, name),
            )
    page = client.get(
        path, params={"vendor_id": vendor_id, "status": "open"}, headers=headers["store_manager"],
    )
    assert page.status_code == 200, page.text
    listed = PurchaseOrderPage.model_validate(page.json()).items
    raw = page.json()["items"][0]
    base = {key: raw[key] for key in PurchaseOrder.model_fields} | {
        "lines": [{key: line[key] for key in ("sku", "quantity", "unit_price")} for line in raw["lines"]],
    }
    assert PurchaseOrder.model_validate(base) == po
    assert len(listed) == 1
    assert listed[0].vendor_name == "Công ty TNHH Đá Sạch"
    assert listed[0].store_name == _store_name(seeded_db, po.store_id)
    assert [(line.sku, line.name, line.unit_price) for line in listed[0].lines] == [("ICE", "Đá", "2500.25")]
    assert client.get(path, params={"store_id": other_store}, headers=headers["store_manager"]).json()["items"] == []
    other_detail = client.get(f"{path}/{other.json()['purchase_order_id']}", headers=headers["store_manager"])
    assert other_detail.status_code == 404

    missing_sku = {**body, "lines": [{"sku": "UNKNOWN", "quantity": "1"}]}
    missing_price = _vendor_post(vendor_actions, path, missing_sku)
    assert missing_price.status_code == 400
    assert missing_price.json()["code"] == "VALIDATION_FAILED"


@pytest.mark.db
def test_goods_receipt_scopes_store_and_reinvestigates_only_waiting_invoices(
    vendor_actions, purchase_orders, seeded_db, worker_db, fixed_clock,
):
    from core.entrypoints.worker import process_core_outbox_once
    from paymatch_contracts.merchant import GoodsReceipt, GoodsReceiptPage, PurchaseOrderDetail

    client, headers, vendor_id, _ = vendor_actions
    body, other_store = purchase_orders
    created = _vendor_post(vendor_actions, "/m/purchase-orders", body)
    assert created.status_code == 201, created.text
    po = created.json()
    other_created = _vendor_post(vendor_actions, "/m/purchase-orders", {**body, "store_id": other_store})
    assert other_created.status_code == 201, other_created.text
    other_po = other_created.json()
    po_id = po["purchase_order_id"]
    with seeded_db.connect() as conn:
        waiting = _insert_vendor_test_invoice(conn, vendor_id, "NO_GOODS_RECEIPT", status="pending_approval")
        unrelated = _insert_vendor_test_invoice(conn, vendor_id, "NO_GOODS_RECEIPT", status="pending_approval")
        other_reason = _insert_vendor_test_invoice(conn, vendor_id, "HIDDEN_INSTRUCTION", status="pending_approval")
        conn.execute(
            "UPDATE core.invoices SET purchase_order_id = %s, store_id = %s WHERE invoice_id = ANY(%s)",
            (po_id, po["store_id"], [waiting, other_reason]),
        )
        conn.execute(
            "UPDATE core.invoices SET purchase_order_id = %s, store_id = %s WHERE invoice_id = %s",
            (other_po["purchase_order_id"], other_store, unrelated),
        )
    path = "/m/goods-receipts"
    receipt = {
        "purchase_order_id": po_id, "store_id": po["store_id"], "lines": [{"sku": "ICE", "quantity_received": "2.5"}],
    }
    other_receipt = {**receipt, "purchase_order_id": other_po["purchase_order_id"], "store_id": other_store}
    assert _vendor_post(vendor_actions, path, other_receipt, role="store_manager").status_code == 403
    assert _vendor_post(vendor_actions, path, {**other_receipt, "store_id": po["store_id"]}, role="store_manager").status_code == 403
    assert _vendor_post(vendor_actions, path, receipt, role="accountant").status_code == 403
    wrong_sku = {**receipt, "lines": [{"sku": "UNKNOWN", "quantity_received": "1"}]}
    assert _vendor_post(vendor_actions, path, wrong_sku, role="store_manager").status_code == 400

    confirmed = _vendor_post(vendor_actions, path, receipt, role="store_manager", key="receipt")
    assert confirmed.status_code == 201, confirmed.text
    grn = GoodsReceipt.model_validate(confirmed.json())
    assert _vendor_post(vendor_actions, path, receipt, role="store_manager", key="receipt").json() == confirmed.json()
    detail_path = f"/m/purchase-orders/{po_id}"
    detail = client.get(detail_path, headers=headers["store_manager"])
    assert detail.status_code == 200, detail.text
    detail = PurchaseOrderDetail.model_validate(detail.json())
    assert detail.goods_receipts == [grn]
    assert detail.vendor_name == "Công ty TNHH Đá Sạch"
    assert detail.store_name == _store_name(seeded_db, po["store_id"])
    assert [line.name for line in detail.lines] == ["Đá"]
    assert {invoice.invoice_id for invoice in detail.invoices} == {waiting, other_reason}
    assert detail.status == "received"
    page = client.get(path, headers=headers["store_manager"])
    assert GoodsReceiptPage.model_validate(page.json()).items == [grn]
    assert client.get(path, params={"store_id": other_store}, headers=headers["store_manager"]).json()["items"] == []

    cancelled = _vendor_post(vendor_actions, detail_path + ":cancel", {"reason": "Đã có phiếu nhập"})
    assert cancelled.status_code == 409
    assert cancelled.json()["code"] == "INVALID_STATE"

    with seeded_db.connect() as conn:
        events = conn.execute(
            "SELECT data FROM core.outbox WHERE type = 'goods_receipt.confirmed' AND data->>'purchase_order_id' = %s",
            (po_id,),
        ).fetchall()
    assert [event["data"] for event in events] == [
        {"goods_receipt_id": grn.goods_receipt_id, "purchase_order_id": po_id},
    ]

    with worker_db.connect() as conn:
        process_core_outbox_once(conn, StubGate(db=seeded_db), clock=fixed_clock)
        process_core_outbox_once(conn, StubGate(db=seeded_db), clock=fixed_clock)
    with seeded_db.connect() as conn:
        ids = [waiting, unrelated, other_reason]
        rows = conn.execute("SELECT invoice_id, status FROM core.invoices WHERE invoice_id = ANY(%s)", (ids,)).fetchall()
        assert {row["invoice_id"]: row["status"] for row in rows} == {
            waiting: "investigating", unrelated: "pending_approval", other_reason: "pending_approval",
        }
        jobs = conn.execute("SELECT invoice_id, status FROM core.jobs WHERE invoice_id = ANY(%s)", (ids,)).fetchall()
        assert jobs == [{"invoice_id": waiting, "status": "queued"}]
        events = conn.execute(
            "SELECT data FROM core.outbox WHERE type = 'invoice.status_changed' AND data->>'invoice_id' = %s",
            (waiting,),
        ).fetchall()
        assert [event["data"] for event in events] == [
            {"invoice_id": waiting, "from": "pending_approval", "to": "investigating", "severity": "red"},
        ]

    assert _vendor_post(vendor_actions, path, other_receipt).status_code == 201
    page = client.get(path, headers=headers["store_manager"])
    assert {item["purchase_order_id"] for item in page.json()["items"]} == {po_id}
    page = client.get(path, params={"purchase_order_id": po_id}, headers=headers["owner"])
    assert GoodsReceiptPage.model_validate(page.json()).items == [grn]


def test_purchase_order_pricing_uses_vat_and_rounds_to_whole_vnd():
    from core.merchant.domain.operational_documents import price_purchase_order_lines

    lines, total = price_purchase_order_lines(
        [{"sku": "ICE", "quantity": "2.5"}, {"sku": "NO_VAT", "quantity": "1"}],
        {"ICE": {"unit_price": "2500.25", "vat_rate": "8%"}, "NO_VAT": {"unit_price": "150", "vat_rate": "KCT"}},
    )
    assert lines == [
        {"sku": "ICE", "quantity": "2.5", "unit_price": "2500.25"},
        {"sku": "NO_VAT", "quantity": "1", "unit_price": "150"},
    ]
    assert total == 6901


@pytest.mark.db
def test_purchase_order_cancel_is_owner_or_accountant_and_requires_open_order(vendor_actions, purchase_orders, seeded_db):
    body, _ = purchase_orders
    created = _vendor_post(vendor_actions, "/m/purchase-orders", body)
    assert created.status_code == 201, created.text
    po_id = created.json()["purchase_order_id"]
    path = f"/m/purchase-orders/{po_id}:cancel"
    reason = {"reason": "Đơn đặt nhầm"}
    assert _vendor_post(vendor_actions, path, reason, role="store_manager").status_code == 403
    cancelled = _vendor_post(vendor_actions, path, reason, role="accountant", key="cancel")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    assert _vendor_post(vendor_actions, path, reason, role="accountant", key="cancel").json() == cancelled.json()
    again = _vendor_post(vendor_actions, path, reason)
    assert again.status_code == 409
    assert again.json()["code"] == "INVALID_STATE"

    with seeded_db.connect() as conn:
        audit = conn.execute(
            "SELECT actor_id, data FROM core.audit_events WHERE action = 'purchase_order.cancelled' AND resource_id = %s",
            (po_id,),
        ).fetchall()
    assert audit == [{"actor_id": ACCOUNTANT_A, "data": reason}]


@pytest.fixture
def escrow_case(vendor_actions, purchase_orders, seeded_db, fixed_clock):
    client, headers, vendor_id, identity = vendor_actions
    body, _ = purchase_orders
    po = _vendor_post(vendor_actions, "/m/purchase-orders", body).json()
    good, retired, _ = _add_vendor_accounts(seeded_db, vendor_id, fixed_clock.now())
    with seeded_db.connect() as conn:
        conn.execute("UPDATE core.vendor_accounts SET status = 'retired' WHERE vendor_account_id = %s", (retired,))
        foreign = conn.execute(
            "SELECT vendor_account_id FROM core.vendor_accounts WHERE tenant_id = %s AND vendor_id <> %s AND status = 'verified' LIMIT 1",
            (TENANT_A, vendor_id),
        ).fetchone()["vendor_account_id"]
        source = _insert_vendor_test_invoice(conn, vendor_id, "UNKNOWN_VENDOR")
    return {"po": po, "good": good, "retired": retired, "foreign": foreign, "source": source}


def _escrow_preview(actions, po_id, account, amount):
    client, headers, _, _ = actions
    return client.get(
        f"/m/purchase-orders/{po_id}/escrow-preview",
        params={"vendor_account_id": account, "amount_vnd": amount}, headers=headers["owner"],
    )


def _create_escrow(actions, case, *, account=None, amount=None, proof_for_amount=None, source=True, jti=None, role="owner"):
    account = account or case["good"]
    amount = amount or case["po"]["total_vnd"]
    po_id = case["po"]["purchase_order_id"]
    preview = _escrow_preview(actions, po_id, account, proof_for_amount or amount)
    action_hash_ = preview.json()["action_hash"] if preview.status_code == 200 else "0" * 64  # invalid input has no preview
    body = {
        "purchase_order_id": po_id, "vendor_account_id": account, "amount_vnd": amount, "expires_on": "2026-12-31",
        "source_invoice_id": case["source"] if source else None,
        "auth_proof": actions[3].issue_auth_proof(OWNER_A, action_hash_, jti=jti),
    }
    return _vendor_post(actions, "/m/escrows", body, role=role)


def _count_escrow_approvals(db):
    with db.connect() as conn:
        return conn.execute("SELECT count(*) AS n FROM core.approvals WHERE channel = 'escrow'").fetchone()["n"]


@pytest.mark.db
def test_escrow_preview_create_read_and_invoice_summary(vendor_actions, escrow_case, seeded_db):
    from paymatch_contracts.merchant import Escrow, EscrowPage, EscrowPreview

    client, headers, vendor_id, _ = vendor_actions
    po_id = escrow_case["po"]["purchase_order_id"]
    preview = _escrow_preview(vendor_actions, po_id, escrow_case["good"], escrow_case["po"]["total_vnd"])
    assert EscrowPreview.model_validate(preview.json()).gate_decision == "REQUIRE_APPROVAL"

    created = _create_escrow(vendor_actions, escrow_case)
    assert created.status_code == 201, created.text
    escrow = Escrow.model_validate(created.json())
    assert (escrow.status, escrow.amount_vnd, escrow.source_invoice_id) == ("held", 6751, escrow_case["source"])
    with seeded_db.connect() as conn:
        apv = conn.execute("SELECT * FROM core.approvals WHERE channel = 'escrow'").fetchone()
        link = conn.execute("SELECT * FROM core.escrow_links WHERE escrow_id = %s", (escrow.escrow_id,)).fetchone()
        outbox = conn.execute("SELECT data FROM core.outbox WHERE type = 'approval.created'").fetchall()
    assert (apv["method"], apv["status"], apv["purchase_order_id"], apv["amount_vnd"], apv["payee_account_id"]) == (
        "single", "active", po_id, 6751, escrow_case["good"],
    )
    assert link["approval_id"] == apv["approval_id"] and link["vendor_id"] == vendor_id
    assert {"approval_id": apv["approval_id"], "invoice_id": None, "purchase_order_id": po_id, "method": "single", "reason": None} in [
        row["data"] for row in outbox
    ]

    assert Escrow.model_validate(client.get(f"/m/escrows/{escrow.escrow_id}", headers=headers["accountant"]).json()) == escrow
    page = client.get("/m/escrows", params={"status": "held", "vendor_id": vendor_id}, headers=headers["accountant"])
    assert EscrowPage.model_validate(page.json()).items == [escrow]
    assert client.get("/m/escrows", params={"status": "refunded"}, headers=headers["owner"]).json()["items"] == []
    assert client.get(f"/m/escrows/{escrow.escrow_id}", headers=headers["store_manager"]).status_code == 403

    with seeded_db.connect() as conn:
        conn.execute("UPDATE core.invoices SET purchase_order_id = %s WHERE invoice_id = %s", (po_id, escrow_case["source"]))
    detail = client.get(f"/m/invoices/{escrow_case['source']}", headers=headers["owner"])
    assert detail.status_code == 200, detail.text
    assert detail.json()["escrow"] == {"escrow_id": escrow.escrow_id, "status": "held"}
    assert detail.json()["purchase_order_id"] == po_id


@pytest.mark.db
def test_escrow_create_rejects_bad_amount_account_proof_and_role(vendor_actions, escrow_case, seeded_db):
    total = escrow_case["po"]["total_vnd"]
    for kwargs in (
        {"amount": total + 1},
        {"account": escrow_case["foreign"]},
        {"account": escrow_case["retired"]},
    ):
        response = _create_escrow(vendor_actions, escrow_case, **kwargs)
        assert response.status_code == 400, (kwargs, response.text)
        assert response.json()["code"] == "VALIDATION_FAILED"
    wrong_proof = _create_escrow(vendor_actions, escrow_case, amount=total - 1, proof_for_amount=total)
    assert (wrong_proof.status_code, wrong_proof.json()["code"]) == (403, "STEP_UP_INVALID")
    assert _create_escrow(vendor_actions, escrow_case, role="accountant").status_code == 403
    assert _count_escrow_approvals(seeded_db) == 0

    assert _create_escrow(vendor_actions, escrow_case, jti="jti_escrow_once").status_code == 201
    replay = _create_escrow(vendor_actions, escrow_case, jti="jti_escrow_once")
    assert (replay.status_code, replay.json()["code"]) == (403, "STEP_UP_INVALID")
    assert _count_escrow_approvals(seeded_db) == 1


@pytest.mark.db
def test_escrow_create_surfaces_gate_deny_without_approval(vendor_actions, escrow_case, seeded_db):
    client = vendor_actions[0]
    client.app.state.gate.decision = "DENY"
    response = _create_escrow(vendor_actions, escrow_case)
    assert (response.status_code, response.json()["code"]) == (422, "GATE_DENIED")
    assert _count_escrow_approvals(seeded_db) == 0


@pytest.mark.db
@pytest.mark.parametrize("reason_code,fraud_code", [
    ("OTHER", None),
    *[("PRICE_ABOVE_CONTRACT", code) for code in sorted(FRAUD_INDICATOR_REASON_CODES)],
    ("PRICE_ABOVE_CONTRACT", None),
])
def test_adjustment_letter_policy_survives_rejection(invoice_actions, seeded_db, reason_code, fraud_code):
    client, invoice_id, headers = invoice_actions
    with seeded_db.connect() as conn:
        conn.execute(
            "UPDATE core.invoices SET status = %s, reason_codes = %s WHERE invoice_id = %s",
            ("blocked" if fraud_code else "pending_approval", ["PRICE_ABOVE_CONTRACT", *([fraud_code] if fraud_code else [])], invoice_id),
        )
    path = f"/m/invoices/{invoice_id}"
    response = client.post(path + ":reject", json={"reason_code": reason_code}, headers={**headers["owner"], "Idempotency-Key": "letter-policy"})
    assert response.status_code == 200, response.text
    letter = response.json()["adjustment_request"]
    fetched = client.get(path + "/adjustment-request", headers=headers["accountant"])
    if reason_code == "OTHER" or fraud_code:
        assert letter is None
        assert fetched.status_code == 404, fetched.text
        assert fetched.json()["code"] == "NOT_FOUND"
    else:
        assert letter["body"]
        assert fetched.status_code == 200, fetched.text
        assert fetched.json() == letter


@pytest.mark.db
@pytest.mark.parametrize("fraud_code", sorted(FRAUD_INDICATOR_REASON_CODES))
def test_existing_fraud_adjustment_letter_is_not_served(invoice_actions, seeded_db, fraud_code):
    client, invoice_id, headers = invoice_actions
    with seeded_db.connect() as conn:
        conn.execute(
            "UPDATE core.invoices SET status = 'pending_approval', reason_codes = %s WHERE invoice_id = %s",
            (["PRICE_ABOVE_CONTRACT"], invoice_id),
        )
    path = f"/m/invoices/{invoice_id}"
    response = client.post(path + ":reject", json={"reason_code": "PRICE_ABOVE_CONTRACT"}, headers={**headers["owner"], "Idempotency-Key": "legacy-letter"})
    assert response.status_code == 200, response.text
    assert response.json()["adjustment_request"]["body"]
    with seeded_db.connect() as conn:
        conn.execute(
            "UPDATE core.invoices SET reason_codes = %s, rejection_reason_code = NULL WHERE invoice_id = %s",
            (["PRICE_ABOVE_CONTRACT", fraud_code], invoice_id),
        )
    fetched = client.get(path + "/adjustment-request", headers=headers["accountant"])
    assert fetched.status_code == 404, fetched.text
    assert fetched.json()["code"] == "NOT_FOUND"


@pytest.mark.db
@pytest.mark.parametrize('reason', [
    'PRICE_ABOVE_CONTRACT', 'PACK_SIZE_CHANGED', 'QUANTITY_ABOVE_NORM',
    'NO_GOODS_RECEIPT', 'DUPLICATE_INVOICE', 'OTHER',
])
@pytest.mark.parametrize('codes', [[], ['DUPLICATE_INVOICE'], ['PRICE_ABOVE_CONTRACT', 'PACK_SIZE_CHANGED'], *[[code] for code in sorted(FRAUD_INDICATOR_REASON_CODES)]])
@pytest.mark.parametrize('has_vendor', [False, True])
def test_adjustment_preview_reject_and_get_agree(invoice_actions, seeded_db, reason, codes, has_vendor):
    client, invoice_id, headers = invoice_actions
    with seeded_db.connect() as conn:
        conn.execute(
            "UPDATE core.invoices SET status = 'pending_approval', reason_codes = %s, vendor_id = CASE WHEN %s THEN vendor_id ELSE NULL END WHERE invoice_id = %s",
            (codes, has_vendor, invoice_id),
        )
        before = conn.execute('SELECT count(*) AS n FROM core.adjustment_requests WHERE invoice_id = %s', (invoice_id,)).fetchone()['n']
    path = f'/m/invoices/{invoice_id}'
    preview = client.get(path + '/adjustment-request', params={'reason_code': reason}, headers=headers['accountant'])
    with seeded_db.connect() as conn:
        assert conn.execute('SELECT count(*) AS n FROM core.adjustment_requests WHERE invoice_id = %s', (invoice_id,)).fetchone()['n'] == before
        invoice = conn.execute('SELECT status, rejection_reason_code FROM core.invoices WHERE invoice_id = %s', (invoice_id,)).fetchone()
        assert invoice['status'] == 'pending_approval'
        assert invoice['rejection_reason_code'] is None
    rejected = client.post(path + ':reject', json={'reason_code': reason}, headers={**headers['owner'], 'Idempotency-Key': 'preview-agreement'})
    assert rejected.status_code == 200, rejected.text
    letter = rejected.json()['adjustment_request']
    if reason == 'OTHER' or not has_vendor or FRAUD_INDICATOR_REASON_CODES.intersection(codes):
        assert preview.status_code == 404, preview.text
        assert letter is None
    else:
        assert preview.status_code == 200, preview.text
        for field in ('subject', 'body', 'cited_lines', 'to_vendor_id'):
            assert preview.json()[field] == letter[field]
    later = client.get(path + '/adjustment-request', params={'reason_code': 'OTHER' if reason != 'OTHER' else 'DUPLICATE_INVOICE'}, headers=headers['accountant'])
    assert later.status_code == (200 if letter else 404), later.text
    if letter:
        assert later.json() == letter


@pytest.mark.db
@pytest.mark.parametrize('legacy', [False, True])
def test_stored_letter_is_hidden_without_vendor_or_stored_rejection_reason(invoice_actions, seeded_db, legacy):
    client, invoice_id, headers = invoice_actions
    with seeded_db.connect() as conn:
        conn.execute("UPDATE core.invoices SET status = 'pending_approval', reason_codes = %s WHERE invoice_id = %s", (['PRICE_ABOVE_CONTRACT'], invoice_id))
    path = f'/m/invoices/{invoice_id}'
    rejected = client.post(path + ':reject', json={'reason_code': 'PRICE_ABOVE_CONTRACT'}, headers={**headers['owner'], 'Idempotency-Key': 'stored-letter'})
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()['adjustment_request']
    with seeded_db.connect() as conn:
        if legacy:
            conn.execute('UPDATE core.invoices SET rejection_reason_code = NULL WHERE invoice_id = %s', (invoice_id,))
        else:
            conn.execute('UPDATE core.invoices SET vendor_id = NULL WHERE invoice_id = %s', (invoice_id,))
    fetched = client.get(path + '/adjustment-request', params={'reason_code': 'DUPLICATE_INVOICE'}, headers=headers['accountant'])
    assert fetched.status_code == 404, fetched.text
    assert fetched.json()['code'] == 'NOT_FOUND'


@pytest.mark.parametrize("limits, expected", [
    ({"per_invoice_vnd": 700, "per_day_vnd": 900}, None),
    ({"per_invoice_vnd": 701, "per_day_vnd": 900}, "MANDATE_ABOVE_PLATFORM_CEILING"),
    ({"per_invoice_vnd": 700, "per_day_vnd": 901}, "MANDATE_ABOVE_PLATFORM_CEILING"),
])
def test_mandate_ceiling_checks_use_platform_policy(limits, expected):
    from core.merchant.domain.mandates import mandate_validation_error

    assert mandate_validation_error(
        {"limits": limits, "bulk_approvable": []},
        {"auto_pay_per_invoice_vnd": 700, "auto_pay_per_day_vnd": 900},
    ) == expected


@pytest.mark.parametrize("code, expected", [
    ("HIDDEN_INSTRUCTION", "VALIDATION_FAILED"),
    ("PAYEE_CHANGE_REQUEST", "VALIDATION_FAILED"),
    ("NON_XML_SOURCE", None),
    ("CROSS_ALERT_HIT", None),
])
def test_mandate_rejects_red_reason_codes(code, expected):
    from core.merchant.domain.mandates import mandate_validation_error

    assert mandate_validation_error(
        {"limits": {"per_invoice_vnd": 100, "per_day_vnd": 200},
         "bulk_approvable": [{"reason_codes": [code], "max_amount_vnd": 100}]},
        {"auto_pay_per_invoice_vnd": 700, "auto_pay_per_day_vnd": 900},
    ) == expected


def _mandate_payload():
    return {
        "mode": "auto_pay", "limits": {"per_invoice_vnd": 1000, "per_day_vnd": 2000},
        "auto_pay_vendor_ids": [], "channel_rules": [{"invoice_type": "goods", "channel": "bank_transfer"}],
        "bulk_approvable": [], "auto_pay_window": {"start": "08:00", "end": "18:00"},
    }


@pytest.mark.db
@pytest.mark.parametrize("path, body", [
    ("/m/mandates", {**_mandate_payload(), "auth_proof": "proof"}),
    ("/m/auto-pay-suspensions/ven_" + "1" * 26 + ":lift", {"auth_proof": "proof"}),
])
def test_mandate_and_suspension_writes_deny_accountant(vendor_actions, path, body):
    response = _vendor_post(vendor_actions, path, body, role="accountant")
    assert response.status_code == 403
    assert response.json()["code"] == "ROLE_NOT_ALLOWED"


@pytest.mark.db
def test_sign_mandate_new_version_and_reads(vendor_actions):
    from paymatch_contracts import Mandate, PlatformLimits

    client, headers, _, identity = vendor_actions
    previous = client.get("/m/mandate", headers=headers["owner"])
    assert previous.status_code == 200
    limits = client.get("/m/platform-limits", headers=headers["accountant"])
    assert limits.status_code == 200
    PlatformLimits.model_validate(limits.json())
    payload = _mandate_payload()
    preview = client.post("/m/step-up-previews", json={
        "action": "sign_mandate", "resource_id": TENANT_A, "payload": payload,
    }, headers=headers["owner"])
    assert preview.status_code == 200, preview.text
    body = {**payload, "auth_proof": identity.issue_auth_proof(OWNER_A, preview.json()["action_hash"])}
    created = _vendor_post(vendor_actions, "/m/mandates", body, key="sign-mandate")
    assert created.status_code == 201, created.text
    mandate = Mandate.model_validate(created.json())
    assert mandate.version == previous.json()["version"] + 1
    assert mandate.signed.by_user_id == OWNER_A
    assert mandate.signed.method == "otp"
    assert client.get("/m/mandate", headers=headers["accountant"]).json() == created.json()
    assert client.get("/m/mandates", headers=headers["owner"]).json()[0] == created.json()
    assert client.get("/m/mandates", headers=headers["accountant"]).status_code == 403
    assert _vendor_post(vendor_actions, "/m/mandates", body, key="sign-mandate").json() == created.json()
    replay = _vendor_post(vendor_actions, "/m/mandates", body)
    assert replay.status_code == 403
    assert replay.json()["code"] == "STEP_UP_INVALID"


@pytest.mark.db
@pytest.mark.parametrize("field", ["per_invoice_vnd", "per_day_vnd", "red_code", "other_payload"])
def test_sign_mandate_rejects_invalid_limits_rules_and_proof(vendor_actions, field):
    client, headers, _, identity = vendor_actions
    payload = _mandate_payload()
    preview = client.post("/m/step-up-previews", json={
        "action": "sign_mandate", "resource_id": TENANT_A, "payload": payload,
    }, headers=headers["owner"])
    assert preview.status_code == 200, preview.text
    proof = identity.issue_auth_proof(OWNER_A, preview.json()["action_hash"])
    if field in ("per_invoice_vnd", "per_day_vnd"):
        limits = client.get("/m/platform-limits", headers=headers["owner"]).json()
        payload["limits"][field] = limits["auto_pay_" + field] + 1
        expected = (422, "MANDATE_ABOVE_PLATFORM_CEILING")
    elif field == "red_code":
        payload["bulk_approvable"] = [{"reason_codes": ["HIDDEN_INSTRUCTION"], "max_amount_vnd": 100}]
        expected = (422, "VALIDATION_FAILED")
    else:
        payload["mode"] = "ask_first"
        expected = (403, "STEP_UP_INVALID")
    response = _vendor_post(vendor_actions, "/m/mandates", {**payload, "auth_proof": proof})
    assert (response.status_code, response.json()["code"]) == expected


@pytest.mark.db
def test_get_mandate_before_signed_is_not_found(vendor_actions, seeded_db):
    client, headers, _, _ = vendor_actions
    with seeded_db.connect() as conn:
        conn.execute("DELETE FROM core.mandates WHERE tenant_id = %s", (TENANT_A,))
    response = client.get("/m/mandate", headers=headers["accountant"])
    assert response.status_code == 404


@pytest.mark.db
def test_lift_auto_pay_suspension(vendor_actions, seeded_db, fixed_clock):
    from paymatch_contracts import AutoPaySuspension

    client, headers, vendor_id, identity = vendor_actions
    with seeded_db.connect() as conn:
        invoice_id = _insert_vendor_test_invoice(conn, vendor_id, "HIDDEN_INSTRUCTION")
        conn.execute(
            "INSERT INTO core.auto_pay_suspensions "
            "(suspension_id, tenant_id, vendor_id, reason_codes, source_invoice_id, suspended_at) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (new_id("sus"), TENANT_A, vendor_id, ["HIDDEN_INSTRUCTION"], invoice_id, fixed_clock.now()),
        )
    path = f"/m/auto-pay-suspensions/{vendor_id}:lift"
    assert any(s["vendor_id"] == vendor_id for s in client.get(
        "/m/auto-pay-suspensions", headers=headers["accountant"],
    ).json())
    preview_body = {"action": "lift_auto_pay_suspension", "resource_id": vendor_id, "payload": {}}
    preview = client.post("/m/step-up-previews", json=preview_body, headers=headers["owner"])
    assert preview.status_code == 200, preview.text
    proof = identity.issue_auth_proof(OWNER_A, preview.json()["action_hash"])
    response = _vendor_post(vendor_actions, path, {"auth_proof": proof}, key="lift")
    assert response.status_code == 200, response.text
    lifted = AutoPaySuspension.model_validate(response.json())
    assert lifted.lifted_by == OWNER_A
    assert lifted.lifted_at == fixed_clock.now()
    assert _vendor_post(vendor_actions, path, {"auth_proof": proof}, key="lift").json() == response.json()
    assert all(s["vendor_id"] != vendor_id for s in client.get(
        "/m/auto-pay-suspensions", headers=headers["owner"],
    ).json())
    assert client.post("/m/step-up-previews", json=preview_body, headers=headers["owner"]).status_code == 404
    assert _vendor_post(vendor_actions, path, {"auth_proof": proof}).status_code == 404


@pytest.mark.db
def test_lift_without_active_suspension_is_not_found(vendor_actions):
    client, headers, vendor_id, _ = vendor_actions
    path = f"/m/auto-pay-suspensions/{vendor_id}:lift"
    assert _vendor_post(vendor_actions, path, {"auth_proof": "proof"}).status_code == 404
    response = client.post("/m/step-up-previews", json={
        "action": "lift_auto_pay_suspension", "resource_id": vendor_id, "payload": {},
    }, headers=headers["owner"])
    assert response.status_code == 404


@pytest.mark.db
@pytest.mark.parametrize("action, resource, payload", [
    ("sign_mandate", TENANT_A, {}),
    ("sign_mandate", TENANT_A, {**_mandate_payload(), "limits": {"per_invoice_vnd": 9007199254740991, "per_day_vnd": 2000}}),
    ("lift_auto_pay_suspension", "ven_" + "1" * 26, {"evidence_note": "unexpected"}),
])
def test_mandate_step_up_preview_rejects_invalid_payload(vendor_actions, action, resource, payload):
    client, headers, _, _ = vendor_actions
    response = client.post("/m/step-up-previews", json={
        "action": action, "resource_id": resource, "payload": payload,
    }, headers=headers["owner"])
    assert response.status_code == 400
    assert response.json()["code"] == "VALIDATION_FAILED"


@pytest.mark.db
def test_mandate_and_suspension_reads_and_previews_are_tenant_scoped(vendor_actions, seeded_db):
    client, headers, _, _ = vendor_actions
    with seeded_db.connect() as conn:
        other = conn.execute(
            "SELECT vendor_id, tenant_id FROM core.vendors WHERE tenant_id <> %s LIMIT 1", (TENANT_A,),
        ).fetchone()
    for path in ("/m/platform-limits", "/m/mandate", "/m/mandates", "/m/auto-pay-suspensions"):
        assert client.get(path, headers=headers["store_manager"]).status_code == 403
    response = client.post("/m/step-up-previews", json={
        "action": "sign_mandate", "resource_id": other["tenant_id"], "payload": _mandate_payload(),
    }, headers=headers["owner"])
    assert response.status_code == 404
    assert _vendor_post(vendor_actions, f"/m/auto-pay-suspensions/{other['vendor_id']}:lift", {
        "auth_proof": "proof",
    }).status_code == 404
    mandate = client.get("/m/mandate", headers=headers["owner"]).json()
    assert all(item["mandate_id"] == mandate["mandate_id"] for item in client.get(
        "/m/mandates", headers=headers["owner"],
    ).json())


@pytest.mark.db
def test_missing_platform_policy_fails_closed(vendor_actions, seeded_db):
    client, headers, _, _ = vendor_actions
    with seeded_db.connect() as conn:
        conn.execute("DELETE FROM control.policies WHERE kind = 'platform_limits'")
    for response in (
        client.get("/m/platform-limits", headers=headers["accountant"]),
        _vendor_post(vendor_actions, "/m/mandates", {**_mandate_payload(), "auth_proof": "proof"}),
    ):
        assert response.status_code == 503
        assert response.json()["code"] == "UPSTREAM_UNAVAILABLE"


@pytest.mark.db
def test_original_document_and_manual_fields_are_atomic_and_tenant_scoped(invoice_actions, seeded_db, monkeypatch):
    """Reviewer runs this against merchant RLS, real BYTEA and job/approval tables."""
    from psycopg.types.json import Jsonb
    import hashlib
    client, xml_id, headers = invoice_actions
    pdf = b'%PDF-1.7\n\x00\xffstored-original\r\n'
    upload = client.post('/m/invoices:upload', files={'file': ('manual.pdf', pdf, 'application/pdf')},
                         headers={**headers['owner'], 'Idempotency-Key': 'manual-pdf'})
    assert upload.status_code == 202, upload.text
    invoice_id = upload.json()['invoice_id']
    path = f'/m/invoices/{invoice_id}'
    doc = client.get(path+'/document', headers=headers['accountant'])
    assert doc.content == pdf
    assert doc.headers['digest'] == 'sha-256='+base64.b64encode(hashlib.sha256(pdf).digest()).decode()
    assert client.get(path+'/document', headers=headers['store_manager']).status_code == 403
    fields = dict(seller_tax_id='0999010001', symbol='C26MANUAL', number='00012', issued_on='2026-11-30',
                  total_vnd=110000, vat_total_vnd=10000, lines=[])
    etag = client.get(path, headers=headers['owner']).headers['etag']
    request_headers = {**headers['accountant'], 'If-Match': etag, 'Idempotency-Key': 'manual-write'}
    # The upload job must finish first: no older worker can publish over manually entered values.
    assert client.patch(path+'/manual-fields', headers=request_headers, json=fields).status_code == 409
    with seeded_db.connect() as conn:
        conn.execute("UPDATE core.jobs SET status = 'completed' WHERE invoice_id = %s", (invoice_id,))
        vendor = conn.execute("SELECT vendor_id FROM core.invoices WHERE invoice_id = %s", (xml_id,)).fetchone()['vendor_id']
        conn.execute("UPDATE core.invoices SET vendor_id = %s, total_vnd = 100000, status = 'scheduled', scheduled_for = '2026-12-03' WHERE invoice_id = %s", (vendor, invoice_id))
        approval = conn.execute(
            "INSERT INTO core.approvals (approval_id, tenant_id, invoice_id, status, amount_vnd, payee_account_id, channel, intent_hash, method, approver_user_id) "
            "SELECT %s, i.tenant_id, i.invoice_id, 'active', i.total_vnd, va.vendor_account_id, 'bank_transfer', %s, 'single', %s "
            "FROM core.invoices i JOIN core.vendor_accounts va ON va.tenant_id=i.tenant_id AND va.vendor_id=i.vendor_id "
            "WHERE i.invoice_id=%s AND va.status='verified' LIMIT 1 RETURNING approval_id",
            (new_id('apv'), 'a'*64, OWNER_A, invoice_id),
        ).fetchone()
        assert approval
    old_line_id = new_id('lin')
    with seeded_db.connect() as conn:
        conn.execute("UPDATE core.invoices SET manual_fields = %s WHERE invoice_id = %s",
                     (Jsonb({'entered_by': OWNER_A, 'entered_at': '2026-11-29T00:00:00Z'}), invoice_id))
        conn.execute("INSERT INTO core.invoice_lines (line_id, tenant_id, invoice_id, position, kind, name, amount_vnd) "
                     "VALUES (%s, %s, %s, 1, 'goods_service', %s, 100000)",
                     (old_line_id, TENANT_A, invoice_id, Jsonb({'text': 'Previous entry', 'provenance': 'untrusted', 'source': 'ocr'})))
        before = conn.execute("SELECT to_jsonb(i) AS invoice FROM core.invoices i WHERE invoice_id = %s", (invoice_id,)).fetchone()['invoice']
    # A failure after the writes must roll back every effect, including audit.
    import core.entrypoints.merchant_api as merchant_api
    def snapshot():
        with seeded_db.connect() as conn:
            return {
                table: conn.execute(f"SELECT to_jsonb(t) AS row FROM core.{table} t WHERE tenant_id = %s ORDER BY to_jsonb(t)::text", (TENANT_A,)).fetchall()
                for table in ('invoices', 'invoice_lines', 'approvals', 'jobs', 'audit_events', 'outbox', 'sse_events', 'idempotency_keys')
            }
    before_failure = snapshot()
    def fail_store(*args, **kwargs):
        raise RuntimeError('manual-entry rollback probe')
    with monkeypatch.context() as patch:
        patch.setattr(merchant_api, '_store_idempotency', fail_store)
        with pytest.raises(RuntimeError, match='manual-entry rollback probe'):
            client.patch(path+'/manual-fields', headers=request_headers, json=fields)
    assert snapshot() == before_failure
    result = client.patch(path+'/manual-fields', headers=request_headers, json=fields)
    assert result.status_code == 200, result.text
    MerchantInvoice.model_validate(result.json())
    assert result.json()['manual_fields']['entered_by'] == ACCOUNTANT_A
    assert result.json()['total_vnd'] == 110000
    assert result.json()['scheduled_for'] is None
    assert result.json()['status'] == 'investigating'
    assert 'NON_XML_SOURCE' in result.json()['reason_codes']
    assert client.patch(path+'/manual-fields', headers=request_headers, json=fields).json() == result.json()
    jobs = client.get(path+'/jobs', headers=headers['owner']).json()
    assert len(jobs) == 2 and jobs[-1]['status'] == 'queued'
    with seeded_db.connect() as conn:
        audits = conn.execute("SELECT actor_id, data FROM core.audit_events WHERE tenant_id = %s AND resource_id = %s AND action = 'invoice.manual_fields_updated'", (TENANT_A, invoice_id)).fetchall()
        assert len(audits) == 1  # Replay must not duplicate history.
        assert audits[0]['actor_id'] == ACCOUNTANT_A
        history = audits[0]['data']
        assert history['before']['invoice'] == before
        assert history['before']['lines'][0]['line_id'] == old_line_id
        assert history['before']['lines'][0]['amount_vnd'] == 100000
        assert history['entered']['total_vnd'] == 110000
        assert history['invoice_version'] == before['version'] + 1
        assert history['entered']['lines'] == []
        assert conn.execute("SELECT count(*) AS n FROM core.invoice_lines WHERE invoice_id = %s", (invoice_id,)).fetchone()['n'] == 0
        row = conn.execute('SELECT status, superseded_reason FROM core.approvals WHERE approval_id=%s', (approval['approval_id'],)).fetchone()
        assert row == {'status':'superseded', 'superseded_reason':'NEW_JOB'}
        foreign_doc, foreign_invoice = new_id('doc'), new_id('inv')
        conn.execute("INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, received_at) VALUES (%s,%s,'pdf',%s,%s,now())", (foreign_doc,TENANT_B,hashlib.sha256(b'foreign').hexdigest(),b'foreign'))
        conn.execute("INSERT INTO core.invoices (invoice_id, tenant_id, document_id, invoice_type, source, status, reason_codes) VALUES (%s,%s,%s,'goods','upload','pending_approval',ARRAY['NON_XML_SOURCE'])", (foreign_invoice,TENANT_B,foreign_doc))
    assert client.get(f'/m/invoices/{foreign_invoice}/document', headers=headers['owner']).status_code == 404
    assert client.patch(f'/m/invoices/{foreign_invoice}/manual-fields', headers={**headers['owner'],'Idempotency-Key':'foreign','If-Match':'anything'}, json=fields).status_code == 404
    assert client.patch(path+'/manual-fields', headers={**headers['owner'],'Idempotency-Key':'stale','If-Match':etag}, json=fields).status_code == 412
    assert client.patch(path+'/manual-fields', headers={**headers['store_manager'],'Idempotency-Key':'manager','If-Match':result.headers['etag']}, json=fields).status_code == 403
    # Existing XML documents remain read-only at this route.
    xml_etag = client.get(f'/m/invoices/{xml_id}', headers=headers['owner']).headers['etag']
    assert client.patch(f'/m/invoices/{xml_id}/manual-fields', headers={**headers['owner'],'If-Match':xml_etag,'Idempotency-Key':'xml-manual'}, json=fields).status_code == 409

    # Replace, omit and clear lines on subsequent entries; retain every prior value.
    line = dict(position=1, kind='goods_service', item_code=None,
                name={'text': 'New entry', 'provenance': 'untrusted', 'source': 'ocr'},
                unit=None, quantity='2', unit_price='50000', discount_vnd=0, amount_vnd=100000, vat_rate='10%')
    previous_version = before['version'] + 1
    for key, line_fields, expected_count in (
        ('replace', {'lines': [line]}, 1), ('omit', {}, 1), ('clear', {'lines': []}, 0),
    ):
        with seeded_db.connect() as conn:
            conn.execute("UPDATE core.jobs SET status = 'completed' WHERE invoice_id = %s", (invoice_id,))
        current = client.get(path, headers=headers['owner'])
        payload = {k: v for k, v in fields.items() if k != 'lines'} | line_fields
        response = client.patch(path+'/manual-fields', headers={**headers['owner'], 'If-Match': current.headers['etag'], 'Idempotency-Key': key}, json=payload)
        assert response.status_code == 200, response.text
        with seeded_db.connect() as conn:
            assert conn.execute("SELECT count(*) AS n FROM core.invoice_lines WHERE invoice_id = %s", (invoice_id,)).fetchone()['n'] == expected_count
            audit = conn.execute("SELECT data FROM core.audit_events WHERE resource_id = %s AND (data->>'invoice_version')::int = %s", (invoice_id, previous_version + 1)).fetchone()['data']
            assert audit['before']['invoice']['version'] == previous_version
            assert audit['entered'] == payload
            if key == 'clear':
                assert audit['before']['lines'][0]['name']['text'] == 'New entry'
                assert audit['before']['lines'][0]['amount_vnd'] == 100000
        previous_version = previous_version + 1


@pytest.mark.db
def test_f7_delivery_invoice_links_to_the_escrow_held_purchase_order(vendor_actions, escrow_case, seeded_db):
    from core.ingest.application.ingest_invoice import _escrow_held_purchase_orders
    from core.ingest.domain.escrow_link import escrow_purchase_order

    _, _, vendor_id, _ = vendor_actions
    po = escrow_case["po"]
    store, escrow_vnd = po["store_id"], po["total_vnd"]
    with seeded_db.connect() as conn:
        assert _escrow_held_purchase_orders(conn, TENANT_A, vendor_id, store) == []
    assert _create_escrow(vendor_actions, escrow_case).status_code == 201
    with seeded_db.connect() as conn:
        candidates = _escrow_held_purchase_orders(conn, TENANT_A, vendor_id, store)
        other_store = conn.execute("SELECT store_id FROM core.stores WHERE tenant_id = %s AND store_id <> %s LIMIT 1", (TENANT_A, store)).fetchone()["store_id"]
        assert _escrow_held_purchase_orders(conn, TENANT_A, vendor_id, other_store) == []
        assert _escrow_held_purchase_orders(conn, TENANT_A, vendor_id, None) == []
        # An invoice that names no store is only filed under the default kitchen; that guess never feeds auto-link.
        from core.ingest.application.ingest_invoice import _default_store_id, _match_store_id
        assert _match_store_id(conn, tenant_id=TENANT_A, store_id_hint=None, parsed=None) is None
        assert _default_store_id(conn, TENANT_A) is not None
        delivery = _insert_vendor_test_invoice(conn, vendor_id, "OK", status="pending_approval", total_vnd=escrow_vnd, store_id=store)
        off_by_one = _insert_vendor_test_invoice(conn, vendor_id, "OK", status="pending_approval", total_vnd=escrow_vnd + 1, store_id=store)
        elsewhere = _insert_vendor_test_invoice(conn, vendor_id, "OK", status="pending_approval", total_vnd=escrow_vnd, store_id=other_store)
    # Ingest's rule over the real candidates: compared with the held escrow amount Gate would release.
    assert candidates == [{"purchase_order_id": po["purchase_order_id"], "escrow_vnd": escrow_vnd}]
    assert escrow_purchase_order(candidates, escrow_vnd) == po["purchase_order_id"]
    assert escrow_purchase_order(candidates, escrow_vnd + 1) is None

    body = {"purchase_order_id": po["purchase_order_id"]}
    link = lambda inv, key=None: _vendor_post(vendor_actions, f"/m/invoices/{inv}:link-purchase-order", body, key=key)  # noqa: E731
    assert _vendor_post(vendor_actions, f"/m/invoices/{delivery}:link-purchase-order", body, role="accountant").status_code == 403
    for inv, fragment in ((off_by_one, "lệch số tiền đang giữ cọc +1 đ"), (elsewhere, "quán khác")):
        refused = link(inv)
        assert (refused.status_code, refused.json()["code"]) == (400, "VALIDATION_FAILED")
        assert fragment in refused.json()["detail"]
    linked = link(delivery, "link")
    assert linked.status_code == 200, linked.text
    assert linked.json()["purchase_order_id"] == po["purchase_order_id"]
    assert link(delivery, "link").json() == linked.json()
    again = link(delivery)
    assert (again.status_code, again.json()["code"]) == (409, "INVALID_STATE")

    # Unlink before approval (audited), then link again.
    unlinked = _vendor_post(vendor_actions, f"/m/invoices/{delivery}:unlink-purchase-order", {}, key="unlink")
    assert unlinked.status_code == 200, unlinked.text
    assert unlinked.json()["purchase_order_id"] is None
    assert link(delivery, "relink").status_code == 200
    with seeded_db.connect() as conn:
        audit = conn.execute(
            "SELECT action, actor_id, data FROM core.audit_events WHERE resource_id = %s AND action LIKE 'invoice.purchase_order_%%' ORDER BY created_at, audit_id",
            (delivery,),
        ).fetchall()
        # After approval the link is fixed.
        conn.execute("UPDATE core.invoices SET status = 'approved' WHERE invoice_id = %s", (delivery,))
    assert [a["action"] for a in audit].count("invoice.purchase_order_linked") == 2
    assert {"action": "invoice.purchase_order_unlinked", "actor_id": OWNER_A, "data": body} in audit
    frozen = _vendor_post(vendor_actions, f"/m/invoices/{delivery}:unlink-purchase-order", {})
    assert (frozen.status_code, frozen.json()["code"]) == (409, "INVALID_STATE")


@pytest.mark.db
@pytest.mark.parametrize(
    ("status", "matching_source", "active_approval", "expected_status"),
    [("escrow_held", True, False, 200), ("escrow_held", False, False, 409),
     ("approved", True, False, 409), ("escrow_held", True, True, 409)],
)
def test_link_purchase_order_after_source_escrow_event(
    vendor_actions, escrow_case, seeded_db, status, matching_source, active_approval, expected_status,
):
    assert _create_escrow(vendor_actions, escrow_case).status_code == 201
    po = escrow_case["po"]
    with seeded_db.connect() as conn:
        invoice_id = escrow_case["source"] if matching_source else _insert_vendor_test_invoice(
            conn, vendor_actions[2], "OK", total_vnd=po["total_vnd"], store_id=po["store_id"],
        )
        conn.execute(
            "UPDATE core.invoices SET status = %s, total_vnd = %s, store_id = %s WHERE invoice_id = %s",
            (status, po["total_vnd"], po["store_id"], invoice_id),
        )
        if active_approval:
            conn.execute(
                "INSERT INTO core.approvals (approval_id, tenant_id, invoice_id, status, amount_vnd, "
                "payee_account_id, channel, intent_hash, method, approver_user_id) "
                "VALUES (%s, %s, %s, 'active', %s, %s, 'bank_transfer', %s, 'single', %s)",
                (new_id("apv"), TENANT_A, invoice_id, po["total_vnd"], escrow_case["good"], "a" * 64, OWNER_A),
            )
    result = _vendor_post(
        vendor_actions, f"/m/invoices/{invoice_id}:link-purchase-order",
        {"purchase_order_id": po["purchase_order_id"]}, key="link-source-after-event",
    )
    assert result.status_code == expected_status, result.text
    with seeded_db.connect() as conn:
        linked = conn.execute("SELECT purchase_order_id FROM core.invoices WHERE invoice_id = %s", (invoice_id,)).fetchone()
        assert linked["purchase_order_id"] == (po["purchase_order_id"] if expected_status == 200 else None)
    if expected_status == 200:
        assert result.json()["status"] == "escrow_held"
        refused_unlink = _vendor_post(vendor_actions, f"/m/invoices/{invoice_id}:unlink-purchase-order", {})
        assert refused_unlink.status_code == 409


@pytest.mark.parametrize(
    ("status", "matching_source", "active_approval", "allowed"),
    [("escrow_held", True, False, True), ("escrow_held", False, False, False),
     ("approved", True, False, False), ("escrow_held", True, True, False)],
)
def test_source_escrow_link_route_safety_without_database(monkeypatch, fixed_clock, status, matching_source, active_approval, allowed):
    from contextlib import nullcontext
    from types import SimpleNamespace

    from paymatch_contracts.merchant import LinkInvoicePurchaseOrderRequest

    import core.entrypoints.merchant_api as merchant_api
    from core.shared.errors import ProblemError

    invoice_id, po_id = new_id("inv"), new_id("po")
    invoice = {"invoice_id": invoice_id, "tenant_id": TENANT_A, "vendor_id": new_id("ven"),
               "store_id": new_id("sto"), "status": status, "total_vnd": 1000, "purchase_order_id": None}
    updates = []

    def execute(sql, params=()):
        rows = []
        if "SELECT * FROM core.invoices" in sql:
            rows = [invoice]
        elif "SELECT 1 FROM core.approvals" in sql:
            rows = [{"exists": 1}] if active_approval else []
        elif "SELECT p.store_id, a.amount_vnd" in sql:
            rows = [{"store_id": invoice["store_id"], "amount_vnd": 1000,
                     "source_invoice_id": invoice_id if matching_source else new_id("inv")}]
        elif "UPDATE core.invoices" in sql:
            updates.append(params)
            rows = [{**invoice, "purchase_order_id": po_id}]
        return SimpleNamespace(fetchone=lambda: rows[0] if rows else None, fetchall=lambda: rows)

    conn = SimpleNamespace(execute=execute, transaction=lambda: nullcontext())
    db = SimpleNamespace(connect=lambda **kwargs: nullcontext(conn))
    monkeypatch.setattr(merchant_api, "_lock_operational_idempotency", lambda *args: {})
    monkeypatch.setattr(merchant_api, "_check_idempotency", lambda *args, **kwargs: None)
    monkeypatch.setattr(merchant_api, "_store_idempotency", lambda *args, **kwargs: None)
    monkeypatch.setattr(merchant_api, "build_full_invoice", lambda conn, inv, **kwargs: {**inv, "etag": "test"})
    app = create_merchant_app(CoreSettings(), db=db, clock=fixed_clock)
    endpoint = next(route.endpoint for route in app.routes if route.path == "/m/invoices/{invoice_id}:link-purchase-order")
    args = (invoice_id, LinkInvoicePurchaseOrderRequest(purchase_order_id=po_id), SimpleNamespace())
    kwargs = {"idempotency_key": "source-link", "principal": SimpleNamespace(tenant_id=TENANT_A, user_id=OWNER_A, role="owner")}
    if allowed:
        assert endpoint(*args, **kwargs).status_code == 200
        assert len(updates) == 1
    else:
        with pytest.raises(ProblemError) as exc:
            endpoint(*args, **kwargs)
        assert (exc.value.status, exc.value.code) == (409, "INVALID_STATE")
        assert updates == []


@pytest.mark.db
def test_latest_job_tie_on_business_clock_breaks_by_job_id(invoice_actions, seeded_db):
    """Same ORDER BY as Gate (completed_at DESC NULLS LAST, job_id DESC): with completed_at tied, the larger job_id wins
    even when its created_at is earlier, so core and Gate always agree on the latest investigation."""
    from psycopg.types.json import Jsonb

    client, invoice_id, headers = invoice_actions
    with seeded_db.connect() as conn:
        first = conn.execute("SELECT job_id, created_at FROM core.jobs WHERE invoice_id = %s", (invoice_id,)).fetchone()
        second = new_id("job")
        assert second > first["job_id"]
        conn.execute("UPDATE core.jobs SET status = 'completed', completed_at = %s WHERE job_id = %s", (first["created_at"], first["job_id"]))
        conn.execute(
            "INSERT INTO core.jobs (job_id, tenant_id, task_type, subject, invoice_id, status, created_at, completed_at) "
            "VALUES (%s, %s, 'investigate_invoice', %s, %s, 'completed', %s, %s)",
            (second, TENANT_A, Jsonb({"invoice_id": invoice_id}), invoice_id, first["created_at"] - timedelta(minutes=5), first["created_at"]),
        )
        conn.execute("UPDATE core.invoices SET status = 'pending_approval', severity = 'yellow' WHERE invoice_id = %s", (invoice_id,))
    preview = client.get(f"/m/invoices/{invoice_id}/approval-preview", headers=headers["owner"])
    assert preview.status_code == 200, preview.text
    assert preview.json()["job_id"] == second


@pytest.mark.db
def test_paid_invoice_receipt_uses_the_settled_intent_not_a_newer_denied_one(invoice_actions, seeded_db, fixed_clock, monkeypatch):
    client, invoice_id, headers = invoice_actions
    settled, denied, approval_id = new_id("pi"), new_id("pi"), new_id("apv")
    now = fixed_clock.now()
    with seeded_db.connect() as conn:
        conn.execute("UPDATE core.invoices SET status = 'paid' WHERE invoice_id = %s", (invoice_id,))
        conn.execute(
            """
            INSERT INTO core.approvals (approval_id, tenant_id, invoice_id, status, amount_vnd, payee_account_id,
                                        channel, intent_hash, method, approver_user_id)
            SELECT %s, i.tenant_id, i.invoice_id, 'consumed', i.total_vnd, va.vendor_account_id, 'bank_transfer', %s, 'single', %s
            FROM core.invoices i JOIN core.vendor_accounts va ON va.tenant_id = i.tenant_id AND va.vendor_id = i.vendor_id
            WHERE i.invoice_id = %s AND va.status = 'verified' LIMIT 1
            """,
            (approval_id, "a" * 64, OWNER_A, invoice_id),
        )
        conn.execute(
            "INSERT INTO core.payment_intent_links (payment_intent_id, tenant_id, invoice_id, approval_id, created_at, gate_created_at) "
            "VALUES (%s, %s, %s, %s, %s, %s), (%s, %s, %s, %s, %s, %s)",
            (settled, TENANT_A, invoice_id, approval_id, now, now,
             denied, TENANT_A, invoice_id, approval_id, now + timedelta(minutes=1), now + timedelta(minutes=1)),
        )
    statuses = {settled: ("settled", now.isoformat()), denied: ("denied", None)}
    seen = []

    def get_intent(*, payment_intent_id):
        seen.append(payment_intent_id)
        status, settled_at = statuses[payment_intent_id]
        return {"payment_intent_id": payment_intent_id, "status": status, "channel": "bank_transfer", "settled_at": settled_at}

    monkeypatch.setattr(client.app.state.gate, "get_intent", get_intent)
    detail = client.get(f"/m/invoices/{invoice_id}", headers=headers["owner"]).json()
    assert seen == [denied, settled]
    assert detail["payment"]["payment_intent_id"] == settled
    assert detail["payment"]["status"] == "settled"


@pytest.mark.db
def test_brief_is_marked_outdated_after_a_later_system_finding(invoice_actions, seeded_db, fixed_clock):
    from psycopg.types.json import Jsonb

    client, invoice_id, headers = invoice_actions
    now = fixed_clock.now()
    with seeded_db.connect() as conn:
        job = conn.execute("SELECT job_id FROM core.jobs WHERE invoice_id = %s", (invoice_id,)).fetchone()["job_id"]
        conn.execute(
            "INSERT INTO core.briefs (brief_id, tenant_id, job_id, invoice_id, lines, model, prompt_hash, created_at) "
            "VALUES (%s, %s, %s, %s, %s, 'm', 'h', %s)",
            (new_id("brf"), TENANT_A, job, invoice_id,
             Jsonb([{"text": "Các kiểm tra đều OK, không ngoại lệ.", "provenance": "untrusted", "source": "bot_reason"}]), now),
        )
    fresh = client.get(f"/m/invoices/{invoice_id}", headers=headers["owner"]).json()
    assert fresh["brief_outdated"] is None
    with seeded_db.connect() as conn:
        conn.execute(
            """
            INSERT INTO core.findings (finding_id, tenant_id, job_id, invoice_id, attempt, bot_id, bot_version, skill_version,
                                       prompt_hash, severity, severity_reported, reason_codes, reason, evidence, provenance, created_at)
            VALUES (%s, %s, NULL, %s, 0, 'system', 1, 1, 'cross-alert-reval', 'yellow', 'yellow', ARRAY['CROSS_ALERT_HIT'],
                    %s, '[]'::jsonb, 'trusted', %s)
            """,
            (new_id("fnd"), TENANT_A, invoice_id, Jsonb({"text": "x", "provenance": "untrusted", "source": "bot_reason"}),
             now + timedelta(minutes=5)),
        )
    stale = client.get(f"/m/invoices/{invoice_id}", headers=headers["owner"]).json()
    assert "Tờ trình viết trước kết luận mới" in stale["brief_outdated"]
    assert "cxa_" not in stale["brief_outdated"]


@pytest.mark.db
def test_brief_outdated_orders_equal_business_timestamps_by_id(invoice_actions, seeded_db, fixed_clock):
    """The demo business clock can stand still: a system finding written after the brief at the same timestamp still counts."""
    import time

    from psycopg.types.json import Jsonb

    client, invoice_id, headers = invoice_actions
    now = fixed_clock.now()
    finding_sql = """
        INSERT INTO core.findings (finding_id, tenant_id, job_id, invoice_id, attempt, bot_id, bot_version, skill_version,
                                   prompt_hash, severity, severity_reported, reason_codes, reason, evidence, provenance, created_at)
        VALUES (%s, %s, NULL, %s, 0, 'system', 1, 1, 'cross-alert-reval', 'yellow', 'yellow', ARRAY['CROSS_ALERT_HIT'],
                %s, '[]'::jsonb, 'trusted', %s)
    """
    reason = Jsonb({"text": "x", "provenance": "untrusted", "source": "bot_reason"})
    earlier_finding = new_id("fnd")
    time.sleep(0.005)
    brief_id = new_id("brf")
    with seeded_db.connect() as conn:
        job = conn.execute("SELECT job_id FROM core.jobs WHERE invoice_id = %s", (invoice_id,)).fetchone()["job_id"]
        conn.execute(finding_sql, (earlier_finding, TENANT_A, invoice_id, reason, now))
        conn.execute(
            "INSERT INTO core.briefs (brief_id, tenant_id, job_id, invoice_id, lines, model, prompt_hash, created_at) "
            "VALUES (%s, %s, %s, %s, %s, 'm', 'h', %s)",
            (brief_id, TENANT_A, job, invoice_id,
             Jsonb([{"text": "Các kiểm tra đều OK.", "provenance": "untrusted", "source": "bot_reason"}]), now),
        )
    assert client.get(f"/m/invoices/{invoice_id}", headers=headers["owner"]).json()["brief_outdated"] is None
    time.sleep(0.005)
    with seeded_db.connect() as conn:
        conn.execute(finding_sql, (new_id("fnd"), TENANT_A, invoice_id, reason, now))
    stale = client.get(f"/m/invoices/{invoice_id}", headers=headers["owner"]).json()
    assert "Tờ trình viết trước kết luận mới" in stale["brief_outdated"]


@pytest.mark.db
@pytest.mark.parametrize('method,expected', [('mandate', 'Đã tự duyệt theo quy tắc chi tiền.'), ('single', 'Đã được Chủ chuỗi duyệt.')])
def test_t13_paid_brief_and_treasury_follow_recorded_approval(invoice_actions, seeded_db, fixed_clock, method, expected):
    from psycopg.types.json import Jsonb
    client, invoice_id, headers = invoice_actions
    reason = 'Đủ chứng từ. Đề xuất chuyển Chủ chuỗi xem xét duyệt theo quy trình.'
    now = fixed_clock.now()
    with seeded_db.connect() as conn:
        job = conn.execute('SELECT job_id, attempt FROM core.jobs WHERE invoice_id = %s', (invoice_id,)).fetchone()
        conn.execute("UPDATE core.jobs SET status = 'completed', completed_at = %s WHERE job_id = %s", (now, job['job_id']))
        conn.execute("UPDATE core.invoices SET status = 'paid' WHERE invoice_id = %s", (invoice_id,))
        conn.execute(
            """INSERT INTO core.approvals (approval_id, tenant_id, invoice_id, status, amount_vnd, payee_account_id,
               channel, intent_hash, method, approver_user_id)
               SELECT %s, i.tenant_id, i.invoice_id, 'consumed', i.total_vnd, va.vendor_account_id,
               'bank_transfer', %s, %s, %s FROM core.invoices i JOIN core.vendor_accounts va
               ON va.tenant_id = i.tenant_id AND va.vendor_id = i.vendor_id
               WHERE i.invoice_id = %s AND va.status = 'verified' LIMIT 1""",
            (new_id('apv'), 'a'*64, method, OWNER_A, invoice_id),
        )
        text = Jsonb({'text':reason, 'provenance':'untrusted', 'source':'bot_reason'})
        conn.execute(
            """INSERT INTO core.findings (finding_id, tenant_id, job_id, invoice_id, attempt, bot_id, bot_version,
            skill_version, prompt_hash, severity, severity_reported, reason_codes, reason, evidence, provenance, created_at)
            VALUES (%s, %s, %s, %s, %s, 'treasury', 1, 1, 'fake', 'green', 'green', ARRAY['OK'], %s, '[]', 'untrusted', %s)""",
            (new_id('fnd'), TENANT_A, job['job_id'], invoice_id, job['attempt'], text, now),
        )
        conn.execute(
            """INSERT INTO core.briefs (brief_id, tenant_id, job_id, invoice_id, lines, model, prompt_hash, created_at)
            VALUES (%s, %s, %s, %s, %s, 'fake', 'fake', %s)""",
            (new_id('brf'), TENANT_A, job['job_id'], invoice_id, Jsonb([text.obj]), now),
        )
    detail = client.get(f'/m/invoices/{invoice_id}', headers=headers['owner'])
    assert detail.status_code == 200, detail.text
    assert expected in detail.json()['brief']['lines'][0]['text']
    findings = client.get(f'/m/invoices/{invoice_id}/findings', headers=headers['owner'])
    assert findings.status_code == 200, findings.text
    assert expected in next(f for f in findings.json() if f['bot_id'] == 'treasury')['reason']['text']
    with seeded_db.connect() as conn:
        stored = conn.execute("SELECT reason FROM core.findings WHERE invoice_id = %s AND bot_id = 'treasury'", (invoice_id,)).fetchone()
        assert stored['reason']['text'] == reason
