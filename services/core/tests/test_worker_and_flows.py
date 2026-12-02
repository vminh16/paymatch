"""Tests for core-worker loops: F1/F2 auto-pay + scheduling + Gate + ledger.outbox, QT-03, F3 cross-alert after approval, stale approval superseded."""

from __future__ import annotations

import pathlib
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from core.entrypoints.internal_api import create_internal_app
from core.entrypoints.worker import (
    _handle_invoice_status_changed,
    execute_scheduled_payments_once,
    process_core_outbox_once,
    process_ledger_outbox_once,
    run_worker_tick,
)
from core.ingest.application.ingest_invoice import IngestCommand, ingest_invoice
from core.persistence.db import Database
from core.risk.application.cross_alerts import publish_cross_alert
from core.shared.clock import FixedClock
from core.shared.config import CoreSettings
from core.shared.hashing import hash_tax_id_indicator, intent_hash_invoice
from core.shared.ids import new_id
from core.tools.ports import GateEvaluation, UpstreamToolError

VN_TZ = timezone(timedelta(hours=7))
DEMO_DATA_DIR = pathlib.Path(__file__).resolve().parents[3] / "services" / "sim-world" / "data" / "demo"

TENANT_A = "ten_01M88D3C06B97Y4G0S9W8BVKNG"
TENANT_B = "ten_01M88AXX2KPMD46VQQTDDH040J"
AGENT_KEY = "worker-test-key"


class SeparateReaderGate:
    """Gate reads core through its own connection, so it only sees what the worker has committed."""

    def __init__(self, gate: "RecordingGate", db: Any) -> None:
        self._gate, self._db, self.unseen = gate, db, []

    def __getattr__(self, name: str) -> Any:
        return getattr(self._gate, name)

    def create_intent(self, *, invoice_id: str, approval_id: str) -> dict[str, Any]:
        with self._db.connect() as conn:
            if conn.execute("SELECT 1 FROM core.approvals WHERE approval_id = %s", (approval_id,)).fetchone() is None:
                self.unseen.append(approval_id)
        return self._gate.create_intent(invoice_id=invoice_id, approval_id=approval_id)


class RecordingGate:
    def __init__(self) -> None:
        self.created: list[tuple[str, str, str]] = []  # (pi_id, invoice_id, approval_id)
        self.executed: list[str] = []
        self.cancelled: list[tuple[str, str]] = []
        self.authorized_by_invoice: dict[str, list[dict[str, Any]]] = {}

    def evaluate_invoice(self, *, invoice_id: str, tenant_id: str) -> GateEvaluation:
        return GateEvaluation(
            decision="ALLOW",
            allowed_methods=["single"],
            verification_required=False,
            intent_hash="a" * 64,
            payee_account_id="vac_01M885170DEVTBBKXKDK90DBAS",
            amount_vnd=26500000,
            channel="bank_transfer",
            reasons=[],
            evaluated_at="2026-11-26T09:00:00+07:00",
        )

    def get_daily_budget(self, *, tenant_id: str, date_str: str) -> dict[str, Any]:
        return {
            "date": date_str,
            "auto_pay_used_vnd": 0,
            "auto_pay_reserved_vnd": 0,
            "auto_pay_limit_vnd": 50_000_000,
            "total_paid_vnd": 0,
        }

    def create_intent(self, *, invoice_id: str, approval_id: str) -> dict[str, Any]:
        pi_id = new_id("pi")
        self.created.append((pi_id, invoice_id, approval_id))
        rec = {
            "payment_intent_id": pi_id,
            "invoice_id": invoice_id,
            "approval_id": approval_id,
            "status": "authorized",
        }
        self.authorized_by_invoice.setdefault(invoice_id, []).append(rec)
        return rec

    def get_intent(self, *, payment_intent_id: str) -> dict[str, Any] | None:
        for recs in self.authorized_by_invoice.values():
            for rec in recs:
                if rec["payment_intent_id"] == payment_intent_id:
                    return rec
        return None

    def execute_intent(self, *, payment_intent_id: str) -> dict[str, Any]:
        self.executed.append(payment_intent_id)
        return {"payment_intent_id": payment_intent_id, "status": "settled"}

    def cancel_intent(self, *, payment_intent_id: str, reason: str) -> dict[str, Any]:
        self.cancelled.append((payment_intent_id, reason))
        return {"payment_intent_id": payment_intent_id, "status": "expired"}

    def list_intents(self, *, tenant_id: str, invoice_id: str | None = None, status: str | None = None):
        if invoice_id:
            return list(self.authorized_by_invoice.get(invoice_id, []))
        return []


class DummySim:
    def lookup_einvoice_portal(self, *, seller_tax_id: str, symbol: str, number: str):
        return {
            "found": True,
            "invoice_status_code": 1,
            "invoice_status_label": "Mới",
            "processing_status_code": 5,
            "processing_status_label": "Đã cấp mã",
            "illegal_flag": False,
            "tax_authority_code": "00BACF19B7832F6A604EAD35C7D18858E5",
            "total_vnd": 26500000,
            "related_invoice": None,
        }

    def lookup_taxpayer(self, *, tax_id: str):
        return {
            "tax_id": tax_id,
            "name": "CÔNG TY MẪU",
            "status_code": "00",
            "status_label": "Đang hoạt động",
            "status_reason_code": "02",
            "address": "TP.HCM",
        }

    def lookup_tax_risk_list(self, *, tax_id: str):
        return {"listed": False, "list_name": None, "listed_on": None}

    def check_simo_indicator(self, *, kind: str, value_hash: str):
        return {"listed": False, "list_ref": None}

    def get_wallet_balance(self, *, wallet_id: str):
        return {"wallet_id": wallet_id, "balance_vnd": 350_000_000, "as_of": "2026-11-26T09:00:00+07:00"}

    def get_inbox_messages(self, **kw):
        return []

    def get_chat_threads(self, **kw):
        return []

    def get_chat_messages(self, **kw):
        return []

    def get_momo_revenue(self, **kw):
        return {"revenue_vnd": 300_000_000, "transaction_count": 4000}

    def reset_scenario(self, **kw):
        return {"loaded_at": "2026-11-26T08:00:00+07:00", "counts": {}}


def _ensure_ledger_outbox(db: Database) -> None:
    """Create a simulated ledger.outbox matching the shared Event envelope for worker tests."""
    with db.connect() as conn:
        with conn.transaction():
            conn.execute("CREATE SCHEMA IF NOT EXISTS ledger")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ledger.outbox (
                    seq BIGSERIAL,
                    event_id TEXT PRIMARY KEY,
                    type TEXT NOT NULL,
                    schema_version INT NOT NULL DEFAULT 1,
                    occurred_at TIMESTAMPTZ NOT NULL,
                    tenant_id TEXT NULL,
                    trace_id TEXT NULL,
                    data JSONB NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
            conn.execute("TRUNCATE TABLE ledger.outbox RESTART IDENTITY")
            conn.execute("GRANT USAGE ON SCHEMA ledger TO worker")
            conn.execute("GRANT SELECT ON ledger.outbox TO worker")


@pytest.mark.db
def test_f2_autopay_scheduling_gate_and_ledger_outbox_to_paid(
    seeded_db: Database, fixed_clock: FixedClock
) -> None:
    """F2: green coffee 26.5M -> auto_pay_eligible -> worker mandate approval -> scheduled -> Gate execute -> ledger.outbox -> paid."""
    _ensure_ledger_outbox(seeded_db)
    coffee_xml = (DEMO_DATA_DIR / "inbox/attachments/1C26TTN_00001425.xml").read_bytes()
    with seeded_db.connect() as conn:
        res = ingest_invoice(
            conn,
            IngestCommand(
                tenant_id=TENANT_A,
                raw_bytes=coffee_xml,
                filename="1C26TTN_00001425.xml",
                content_type="application/xml",
                source="email",
                due_on_hint=fixed_clock.today(),
            ),
            clock=fixed_clock,
        )
    inv_id, job_id = res.invoice_id, res.job_id
    assert job_id is not None

    gate = RecordingGate()
    cfg = CoreSettings(database_url=seeded_db.dsn, internal_agent_service_key=AGENT_KEY)
    iapp = create_internal_app(cfg, db=seeded_db, sim_world=DummySim(), gate_client=gate, clock=fixed_clock)
    ic = TestClient(iapp)
    hdr = {"X-Service-Key": AGENT_KEY}

    # Run all required bots -> OK, treasury proposes today
    claimed = ic.post("/internal/jobs:claim", json={"worker_id": "w1"}, headers=hdr).json()
    sess = ic.post(
        f"/internal/jobs/{job_id}/session",
        json={"worker_id": "w1", "attempt": claimed["attempt"]},
        headers=hdr,
    ).json()
    for b in sess["bots"]:
        bhdr = {"Authorization": f"Bearer {b['capability_token']}"}
        for pf in b["prefetch"]:
            inp = {"tax_id": "0999010001"} if pf in {"tax_id_lookup", "tax_risk_list"} else {}
            r = ic.post(f"/internal/tools/{pf}:invoke", json={"input": inp}, headers=bhdr)
            assert r.status_code == 200
        ic.post(
            f"/internal/jobs/{job_id}/findings",
            json={
                "bot_id": b["bot_id"],
                "bot_version": b["bot_version"],
                "skill_version": 1,
                "prompt_hash": "sha256:ok",
                "severity_reported": "green",
                "reason_codes": ["OK"],
                "reason": "Khớp toàn bộ",
                "evidence": [],
                "provenance": "trusted",
                "proposed_pay_on": fixed_clock.today().isoformat() if b["bot_id"] == "treasury" else None,
            },
            headers=bhdr,
        )
    comp = ic.post(
        f"/internal/jobs/{job_id}:complete",
        json={
            "worker_id": "w1",
            "attempt": 1,
            "result": {"brief": {"lines": ["Khớp hợp đồng."], "cited_evidence": [], "model": "m", "prompt_hash": "p"}},
        },
        headers=hdr,
    )
    assert comp.status_code == 200
    assert comp.json()["invoice_status"] == "auto_pay_eligible"

    # Worker tick: creates mandate approval -> approved -> scheduled -> executes via Gate
    reader = SeparateReaderGate(gate, seeded_db)
    stats = run_worker_tick(seeded_db, source_port=None, gate_client=reader, clock=fixed_clock)
    assert stats["scheduled_runs"] == 1
    assert reader.unseen == []
    assert len(gate.created) == 1
    assert len(gate.executed) == 1
    pi_id = gate.created[0][0]

    # Simulate Gate writing payment.authorized & payment.executed to ledger.outbox
    with seeded_db.connect() as conn:
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO ledger.outbox (event_id, type, occurred_at, tenant_id, data)
                VALUES (%s, 'payment.authorized', %s, %s, %s),
                       (%s, 'payment.executed', %s, %s, %s)
                """,
                (
                    new_id("evt"),
                    fixed_clock.now(),
                    TENANT_A,
                    Jsonb({"payment_intent_id": pi_id, "invoice_id": inv_id, "amount_vnd": 26500000, "channel": "bank_transfer"}),
                    new_id("evt"),
                    fixed_clock.now(),
                    TENANT_A,
                    Jsonb({"payment_intent_id": pi_id, "invoice_id": inv_id, "rail_txn_id": "rtx_1", "settled_at": fixed_clock.now().isoformat()}),
                ),
            )

    # An earlier event Gate cannot resolve (its approval is gone) must not stop the good ones behind it.
    with seeded_db.connect() as conn:
        conn.execute(
            "INSERT INTO ledger.outbox (event_id, type, occurred_at, tenant_id, data) VALUES (%s, 'payment.executed', %s, %s, %s)",
            (new_id("evt"), fixed_clock.now() - timedelta(seconds=1), TENANT_A,
             Jsonb({"payment_intent_id": "pi_poison", "invoice_id": inv_id, "rail_txn_id": "rtx_0", "settled_at": fixed_clock.now().isoformat()})),
        )
    real_get_intent = gate.get_intent

    def get_intent(*, payment_intent_id: str) -> dict[str, Any] | None:
        if payment_intent_id == "pi_poison":
            raise UpstreamToolError("UPSTREAM_UNAVAILABLE", "gate GET /intents/pi_poison HTTP 404")
        return real_get_intent(payment_intent_id=payment_intent_id)

    gate.get_intent = get_intent  # type: ignore[method-assign]
    run_worker_tick(seeded_db, source_port=None, gate_client=gate, clock=fixed_clock)
    with seeded_db.connect() as conn:
        inv = conn.execute("SELECT status FROM core.invoices WHERE invoice_id = %s", (inv_id,)).fetchone()
        apv = conn.execute("SELECT status, method FROM core.approvals WHERE invoice_id = %s", (inv_id,)).fetchone()
    assert inv["status"] == "paid"
    assert apv["status"] == "consumed"
    assert apv["method"] == "mandate"


@pytest.mark.db
def test_invariant_cross_alert_after_approval_re_evaluates_and_supersedes(
    seeded_db: Database, fixed_clock: FixedClock
) -> None:
    """Invariant (repo-and-testing.md §4): scheduled invoice + cross_alert.published -> pending_approval,
    CROSS_ALERT_HIT added, verification_required=True, old approval superseded, Gate intent cancelled, notification created.
    """
    syrup_xml = (DEMO_DATA_DIR / "inbox/attachments/1C26TAC_00000088.xml").read_bytes()
    with seeded_db.connect() as conn:
        res = ingest_invoice(
            conn,
            IngestCommand(
                tenant_id=TENANT_B,
                raw_bytes=syrup_xml,
                filename="syrup_b.xml",
                content_type="application/xml",
                source="email",
            ),
            clock=fixed_clock,
        )
        inv_b = res.invoice_id
        # Put Tenant B's invoice into `scheduled` with an active approval + authorized Gate intent
        va_b = conn.execute(
            "SELECT vendor_account_id FROM core.vendor_accounts WHERE tenant_id = %s LIMIT 1",
            (TENANT_B,),
        ).fetchone()["vendor_account_id"]
        apv_id = new_id("apv")
        with conn.transaction():
            conn.execute(
                """
                UPDATE core.invoices
                SET status = 'scheduled', severity = 'green', reason_codes = ARRAY['OK'],
                    scheduled_for = '2026-11-28', updated_at = %s
                WHERE invoice_id = %s
                """,
                (fixed_clock.now(), inv_b),
            )
            conn.execute(
                """
                INSERT INTO core.approvals (
                    approval_id, tenant_id, invoice_id, status, amount_vnd,
                    payee_account_id, channel, intent_hash, method, created_at
                )
                VALUES (%s, %s, %s, 'active', 8800000, %s, 'bank_transfer', %s, 'single', %s)
                """,
                (apv_id, TENANT_B, inv_b, va_b, "b" * 64, fixed_clock.now()),
            )

    gate = RecordingGate()
    pi_id = new_id("pi")
    gate.authorized_by_invoice[inv_b] = [{"payment_intent_id": pi_id, "invoice_id": inv_b, "status": "authorized"}]

    # MoMo specialist publishes cross alert on syrup seller MST 0999090001
    with seeded_db.connect() as conn:
        publish_cross_alert(
            conn,
            indicators=[{"kind": "tax_id", "value_hash": hash_tax_id_indicator("0999090001")}],
            reason_codes=["PERSONAL_ACCOUNT", "HIDDEN_INSTRUCTION"],
            published_by="stf_01",
            clock=fixed_clock,
        )
        process_core_outbox_once(conn, gate, clock=fixed_clock)

        inv_after = conn.execute(
            "SELECT status, severity, reason_codes, verification_required FROM core.invoices WHERE invoice_id = %s",
            (inv_b,),
        ).fetchone()
        apv_after = conn.execute(
            "SELECT status, superseded_reason FROM core.approvals WHERE approval_id = %s",
            (apv_id,),
        ).fetchone()
        ntfs = conn.execute(
            "SELECT kind, invoice_ids FROM core.notifications WHERE tenant_id = %s AND kind = 'cross_alert_affected'",
            (TENANT_B,),
        ).fetchall()

    assert inv_after["status"] == "pending_approval"
    assert inv_after["severity"] == "yellow"
    assert "CROSS_ALERT_HIT" in inv_after["reason_codes"]
    assert inv_after["verification_required"] is True
    assert apv_after["status"] == "superseded"
    assert apv_after["superseded_reason"] == "NEW_SYSTEM_FINDING"
    assert (pi_id, "CROSS_ALERT") in gate.cancelled
    assert len(ntfs) == 1 and inv_b in ntfs[0]["invoice_ids"]


@pytest.mark.db
def test_invariant_stale_approval_superseded_on_payment_failed_and_qt03_suspension(
    seeded_db: Database, fixed_clock: FixedClock
) -> None:
    """Invariant: payment.failed from ledger.outbox supersedes active approval (PAYMENT_FAILED) and moves invoice back to pending_approval; QT-03 suspends vendor."""
    _ensure_ledger_outbox(seeded_db)
    cups_xml = (DEMO_DATA_DIR / "inbox/attachments/1C26TNX_00000744.xml").read_bytes()
    with seeded_db.connect() as conn:
        res = ingest_invoice(
            conn,
            IngestCommand(
                tenant_id=TENANT_A,
                raw_bytes=cups_xml,
                filename="cups.xml",
                content_type="application/xml",
                source="email",
            ),
            clock=fixed_clock,
        )
        inv_id = res.invoice_id
        va = conn.execute(
            "SELECT vendor_account_id FROM core.vendor_accounts WHERE tenant_id = %s LIMIT 1",
            (TENANT_A,),
        ).fetchone()["vendor_account_id"]
        apv_id = new_id("apv")
        with conn.transaction():
            # Emit job.completed with QT-03 reason code
            conn.execute(
                """
                INSERT INTO core.outbox (event_id, type, occurred_at, tenant_id, data)
                VALUES (%s, 'job.completed', %s, %s, %s)
                """,
                (
                    new_id("evt"),
                    fixed_clock.now(),
                    TENANT_A,
                    Jsonb(
                        {
                            "job_id": res.job_id,
                            "task_type": "investigate_invoice",
                            "invoice_id": inv_id,
                            "final_severity": "yellow",
                            "reason_codes": ["PACK_SIZE_CHANGED", "PRICE_ABOVE_CONTRACT"],
                        }
                    ),
                ),
            )
            # Simulate invoice in paying with active approval and a payment.failed event in ledger.outbox
            conn.execute(
                "UPDATE core.invoices SET status = 'paying' WHERE invoice_id = %s", (inv_id,)
            )
            conn.execute(
                """
                INSERT INTO core.approvals (
                    approval_id, tenant_id, invoice_id, status, amount_vnd,
                    payee_account_id, channel, intent_hash, method, created_at
                )
                VALUES (%s, %s, %s, 'active', 22400000, %s, 'bank_transfer', %s, 'single', %s)
                """,
                (apv_id, TENANT_A, inv_id, va, "c" * 64, fixed_clock.now()),
            )
            pi_fail = new_id("pi")
            conn.execute(
                """
                INSERT INTO core.payment_intent_links (payment_intent_id, tenant_id, invoice_id, approval_id, created_at)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (pi_fail, TENANT_A, inv_id, apv_id, fixed_clock.now()),
            )
            conn.execute(
                """
                INSERT INTO ledger.outbox (event_id, type, occurred_at, tenant_id, data)
                VALUES (%s, 'payment.failed', %s, %s, %s)
                """,
                (
                    new_id("evt"),
                    fixed_clock.now(),
                    TENANT_A,
                    Jsonb({"payment_intent_id": pi_fail, "invoice_id": inv_id, "failure_code": "INSUFFICIENT_FUNDS"}),
                ),
            )

        process_core_outbox_once(conn, RecordingGate(), clock=fixed_clock)
        process_ledger_outbox_once(conn, clock=fixed_clock)

        inv_row = conn.execute("SELECT status, vendor_id FROM core.invoices WHERE invoice_id = %s", (inv_id,)).fetchone()
        apv_row = conn.execute("SELECT status, superseded_reason FROM core.approvals WHERE approval_id = %s", (apv_id,)).fetchone()
        susp = conn.execute(
            "SELECT reason_codes FROM core.auto_pay_suspensions WHERE tenant_id = %s AND vendor_id = %s AND lifted_at IS NULL",
            (TENANT_A, inv_row["vendor_id"]),
        ).fetchone()

    assert inv_row["status"] == "pending_approval"
    assert apv_row["status"] == "superseded"
    assert apv_row["superseded_reason"] == "PAYMENT_FAILED"
    assert susp is not None
    assert "PACK_SIZE_CHANGED" in susp["reason_codes"]


@pytest.mark.db
def test_i6_payment_expired_authorization_timeout_reuses_active_approval_else_pending(
    seeded_db: Database, fixed_clock: FixedClock
) -> None:
    """Contract I6: payment.expired AUTHORIZATION_TIMEOUT -> scheduled if approval still active & valid; else pending_approval."""
    _ensure_ledger_outbox(seeded_db)
    xml_1 = (DEMO_DATA_DIR / "inbox/attachments/1C26TTN_00001425.xml").read_bytes()
    xml_2 = (DEMO_DATA_DIR / "inbox/attachments/1C26TNX_00000744.xml").read_bytes()

    with seeded_db.connect() as conn:
        r1 = ingest_invoice(
            conn,
            IngestCommand(
                tenant_id=TENANT_A,
                raw_bytes=xml_1,
                filename="1.xml",
                content_type="application/xml",
                source="email",
            ),
            clock=fixed_clock,
        )
        r2 = ingest_invoice(
            conn,
            IngestCommand(
                tenant_id=TENANT_A,
                raw_bytes=xml_2,
                filename="2.xml",
                content_type="application/xml",
                source="email",
            ),
            clock=fixed_clock,
        )
        va = conn.execute(
            "SELECT vendor_account_id FROM core.vendor_accounts WHERE tenant_id = %s LIMIT 1",
            (TENANT_A,),
        ).fetchone()["vendor_account_id"]

        apv1_id = new_id("apv")
        apv2_id = new_id("apv")
        pi1_id = new_id("pi")
        pi2_id = new_id("pi")
        with conn.transaction():
            # Invoice 1: paying + still-active valid approval bound to completed job -> should return to scheduled
            conn.execute(
                "UPDATE core.jobs SET status = 'completed', completed_at = %s WHERE job_id = %s",
                (fixed_clock.now(), r1.job_id),
            )
            conn.execute("UPDATE core.invoices SET status = 'paying' WHERE invoice_id = %s", (r1.invoice_id,))
            conn.execute(
                """
                INSERT INTO core.approvals (
                    approval_id, tenant_id, invoice_id, job_id, status, amount_vnd,
                    payee_account_id, channel, intent_hash, method, created_at
                )
                VALUES (%s, %s, %s, %s, 'active', 26500000, %s, 'bank_transfer', %s, 'single', %s)
                """,
                (apv1_id, TENANT_A, r1.invoice_id, r1.job_id, va, "d" * 64, fixed_clock.now()),
            )
            conn.execute(
                """
                INSERT INTO core.payment_intent_links (payment_intent_id, tenant_id, invoice_id, approval_id, created_at)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (pi1_id, TENANT_A, r1.invoice_id, apv1_id, fixed_clock.now()),
            )
            # Invoice 2: paying + superseded approval (no active approval) -> should return to pending_approval
            conn.execute("UPDATE core.invoices SET status = 'paying' WHERE invoice_id = %s", (r2.invoice_id,))
            conn.execute(
                """
                INSERT INTO core.approvals (
                    approval_id, tenant_id, invoice_id, job_id, status, amount_vnd,
                    payee_account_id, channel, intent_hash, method, created_at, superseded_at, superseded_reason
                )
                VALUES (%s, %s, %s, %s, 'superseded', 22400000, %s, 'bank_transfer', %s, 'single', %s, %s, 'NEW_JOB')
                """,
                (apv2_id, TENANT_A, r2.invoice_id, r2.job_id, va, "e" * 64, fixed_clock.now(), fixed_clock.now()),
            )
            conn.execute(
                """
                INSERT INTO core.payment_intent_links (payment_intent_id, tenant_id, invoice_id, approval_id, created_at)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (pi2_id, TENANT_A, r2.invoice_id, apv2_id, fixed_clock.now()),
            )

            conn.execute(
                """
                INSERT INTO ledger.outbox (event_id, type, occurred_at, tenant_id, data)
                VALUES (%s, 'payment.expired', %s, %s, %s),
                       (%s, 'payment.expired', %s, %s, %s)
                """,
                (
                    new_id("evt"),
                    fixed_clock.now(),
                    TENANT_A,
                    Jsonb({"payment_intent_id": pi1_id, "invoice_id": r1.invoice_id, "reason": "AUTHORIZATION_TIMEOUT"}),
                    new_id("evt"),
                    fixed_clock.now(),
                    TENANT_A,
                    Jsonb({"payment_intent_id": pi2_id, "invoice_id": r2.invoice_id, "reason": "AUTHORIZATION_TIMEOUT"}),
                ),
            )

        process_ledger_outbox_once(conn, clock=fixed_clock)
        st1 = conn.execute("SELECT status FROM core.invoices WHERE invoice_id = %s", (r1.invoice_id,)).fetchone()["status"]
        st2 = conn.execute("SELECT status FROM core.invoices WHERE invoice_id = %s", (r2.invoice_id,)).fetchone()["status"]

    assert st1 == "scheduled"
    assert st2 == "pending_approval"


@pytest.mark.db
def test_b2_outbox_receipts_picks_up_late_committed_lower_seq(
    seeded_db: Database, worker_db: Database, fixed_clock: FixedClock
) -> None:
    """B2: two independent connections commit outbox seq N+1 before seq N; receipt table picks up both with zero skips."""
    _ensure_ledger_outbox(seeded_db)
    hash_early = hash_tax_id_indicator("0399000001")
    hash_late = hash_tax_id_indicator("0399000002")
    evt_n = new_id("evt")
    evt_n1 = new_id("evt")

    # Connection 1 opens tx and allocates lower seq N (uncommitted)
    with seeded_db.connect() as conn1, seeded_db.connect() as conn2:
        conn1.execute(
            """
            INSERT INTO core.outbox (event_id, type, schema_version, occurred_at, tenant_id, data)
            VALUES (%s, 'indicator.flagged', 1, %s, NULL, %s)
            """,
            (
                evt_n,
                fixed_clock.now(),
                Jsonb(
                    {
                        "indicators": [{"kind": "tax_id", "value_hash": hash_early}],
                        "reason_codes": ["OFFICIAL_FRAUD_LIST"],
                        "source": "finding",
                        "source_ref": "srf_early",
                    }
                ),
            ),
        )
        # Connection 2 inserts higher seq N+1 and commits FIRST
        conn2.execute(
            """
            INSERT INTO core.outbox (event_id, type, schema_version, occurred_at, tenant_id, data)
            VALUES (%s, 'indicator.flagged', 1, %s, NULL, %s)
            """,
            (
                evt_n1,
                fixed_clock.now(),
                Jsonb(
                    {
                        "indicators": [{"kind": "tax_id", "value_hash": hash_late}],
                        "reason_codes": ["OFFICIAL_FRAUD_LIST"],
                        "source": "finding",
                        "source_ref": "srf_late",
                    }
                ),
            ),
        )
        conn2.commit()

        # Worker (non-superuser role!) polls while conn1 is still uncommitted -> processes N+1
        with worker_db.connect() as wconn:
            n_first = process_core_outbox_once(wconn, RecordingGate(), clock=fixed_clock)
        assert n_first == 1

        # Now conn1 commits lower seq N
        conn1.commit()

    # Next worker poll MUST pick up seq N (receipt table prevents seq cursor skip)
    with worker_db.connect() as wconn:
        n_second = process_core_outbox_once(wconn, RecordingGate(), clock=fixed_clock)
        hashes = {
            r["value_hash"]
            for r in wconn.execute("SELECT value_hash FROM risk.indicators").fetchall()
        }
    assert n_second == 1
    assert hash_early in hashes
    assert hash_late in hashes


@pytest.mark.db
def test_i3_cross_alert_creates_qt03_suspension_and_blocks_second_invoice_autopay(
    seeded_db: Database, worker_db: Database, fixed_clock: FixedClock
) -> None:
    """I3 & Nit 2: cross_alert creates QT-03 suspension for vendor; second auto_pay_eligible invoice is revalidated and demoted."""
    xml_1 = (DEMO_DATA_DIR / "inbox/attachments/1C26TTN_00001425.xml").read_bytes()
    xml_2 = (DEMO_DATA_DIR / "inbox/attachments/1C26TTN_00001430.xml").read_bytes()

    with seeded_db.connect() as conn:
        r1 = ingest_invoice(
            conn,
            IngestCommand(tenant_id=TENANT_A, raw_bytes=xml_1, filename="c1.xml", content_type="application/xml", source="email"),
            clock=fixed_clock,
        )
        r2 = ingest_invoice(
            conn,
            IngestCommand(tenant_id=TENANT_A, raw_bytes=xml_2, filename="c2.xml", content_type="application/xml", source="email"),
            clock=fixed_clock,
        )
        inv1_row = conn.execute("SELECT vendor_id, seller_tax_id FROM core.invoices WHERE invoice_id = %s", (r1.invoice_id,)).fetchone()
        with conn.transaction():
            conn.execute(
                "UPDATE core.invoices SET status = 'pending_approval', severity = 'green' WHERE invoice_id = %s",
                (r1.invoice_id,),
            )
            conn.execute(
                "UPDATE core.invoices SET status = 'auto_pay_eligible', severity = 'green' WHERE invoice_id = %s",
                (r2.invoice_id,),
            )
            conn.execute(
                "UPDATE core.jobs SET status = 'completed', completed_at = %s WHERE job_id = %s",
                (fixed_clock.now(), r2.job_id),
            )
        # Publish cross_alert matching inv1's vendor tax_id -> should create QT-03 suspension!
        publish_cross_alert(
            conn,
            indicators=[{"kind": "tax_id", "value_hash": hash_tax_id_indicator(inv1_row["seller_tax_id"])}],
            reason_codes=["PERSONAL_ACCOUNT"],
            published_by="stf_01",
            clock=fixed_clock,
        )

    with worker_db.connect() as wconn:
        process_core_outbox_once(wconn, RecordingGate(), clock=fixed_clock)
        susp = wconn.execute(
            "SELECT reason_codes FROM core.auto_pay_suspensions WHERE tenant_id = %s AND vendor_id = %s AND lifted_at IS NULL",
            (TENANT_A, inv1_row["vendor_id"]),
        ).fetchone()
    assert susp is not None
    assert "CROSS_ALERT_HIT" in susp["reason_codes"]

    # Now emit job.completed for invoice 2 (same vendor, still marked auto_pay_eligible before suspension)
    with seeded_db.connect() as conn:
        with conn.transaction():
            conn.execute(
                "UPDATE core.invoices SET status = 'auto_pay_eligible', severity = 'green', verification_required = FALSE WHERE invoice_id = %s",
                (r2.invoice_id,),
            )
            conn.execute(
                """
                INSERT INTO core.outbox (event_id, type, occurred_at, tenant_id, data)
                VALUES (%s, 'job.completed', %s, %s, %s)
                """,
                (
                    new_id("evt"),
                    fixed_clock.now(),
                    TENANT_A,
                    Jsonb({"job_id": r2.job_id, "task_type": "investigate_invoice", "invoice_id": r2.invoice_id, "final_severity": "green", "reason_codes": ["OK"]}),
                ),
            )

    with worker_db.connect() as wconn:
        process_core_outbox_once(wconn, RecordingGate(), clock=fixed_clock)
        inv2_after = wconn.execute("SELECT status FROM core.invoices WHERE invoice_id = %s", (r2.invoice_id,)).fetchone()
        apvs = wconn.execute("SELECT approval_id FROM core.approvals WHERE invoice_id = %s", (r2.invoice_id,)).fetchall()
    assert inv2_after["status"] == "pending_approval"
    assert apvs == []


@pytest.mark.db
def test_i4_late_payment_events_do_not_invalidate_newer_approval(
    seeded_db: Database, worker_db: Database, fixed_clock: FixedClock
) -> None:
    """I4: late payment.failed/denied for an older intent generation MUST NOT supersede a newer active approval."""
    _ensure_ledger_outbox(seeded_db)
    xml_1 = (DEMO_DATA_DIR / "inbox/attachments/1C26TTN_00001425.xml").read_bytes()
    with seeded_db.connect() as conn:
        r1 = ingest_invoice(
            conn,
            IngestCommand(tenant_id=TENANT_A, raw_bytes=xml_1, filename="gen.xml", content_type="application/xml", source="email"),
            clock=fixed_clock,
        )
        va = conn.execute(
            "SELECT vendor_account_id FROM core.vendor_accounts WHERE tenant_id = %s LIMIT 1",
            (TENANT_A,),
        ).fetchone()["vendor_account_id"]
        apv_old = new_id("apv")
        apv_new = new_id("apv")
        pi_old = new_id("pi")
        with conn.transaction():
            conn.execute(
                "UPDATE core.invoices SET status = 'scheduled', scheduled_for = '2026-11-28' WHERE invoice_id = %s",
                (r1.invoice_id,),
            )
            conn.execute(
                """
                INSERT INTO core.approvals (
                    approval_id, tenant_id, invoice_id, job_id, status, amount_vnd,
                    payee_account_id, channel, intent_hash, method, created_at
                )
                VALUES
                    (%s, %s, %s, %s, 'superseded', 26500000, %s, 'bank_transfer', %s, 'single', %s),
                    (%s, %s, %s, %s, 'active', 26500000, %s, 'bank_transfer', %s, 'single', %s)
                """,
                (
                    apv_old, TENANT_A, r1.invoice_id, r1.job_id, va, "e" * 64, fixed_clock.now(),
                    apv_new, TENANT_A, r1.invoice_id, r1.job_id, va, "f" * 64, fixed_clock.now(),
                ),
            )
            conn.execute(
                """
                INSERT INTO core.payment_intent_links (payment_intent_id, tenant_id, invoice_id, approval_id, created_at)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (pi_old, TENANT_A, r1.invoice_id, apv_old, fixed_clock.now()),
            )
            # Late payment.failed and payment.denied for OLD pi_old arrive!
            conn.execute(
                """
                INSERT INTO ledger.outbox (event_id, type, occurred_at, tenant_id, data)
                VALUES (%s, 'payment.failed', %s, %s, %s),
                       (%s, 'payment.denied', %s, %s, %s)
                """,
                (
                    new_id("evt"), fixed_clock.now(), TENANT_A,
                    Jsonb({"payment_intent_id": pi_old, "invoice_id": r1.invoice_id, "failure_code": "TIMEOUT"}),
                    new_id("evt"), fixed_clock.now(), TENANT_A,
                    Jsonb({"payment_intent_id": pi_old, "invoice_id": r1.invoice_id, "gate_reasons": [{"code": "OVER_LIMIT"}]}),
                ),
            )

    with worker_db.connect() as wconn:
        process_ledger_outbox_once(wconn, clock=fixed_clock)
        inv = wconn.execute("SELECT status FROM core.invoices WHERE invoice_id = %s", (r1.invoice_id,)).fetchone()
        apv = wconn.execute("SELECT status FROM core.approvals WHERE approval_id = %s", (apv_new,)).fetchone()
    assert inv["status"] == "scheduled"
    assert apv["status"] == "active"


@pytest.mark.db
def test_i8_poller_checkpoints_terminal_page_and_isolates_failures(
    seeded_db: Database, worker_db: Database, fixed_clock: FixedClock
) -> None:
    """I8: terminal page (next_cursor=None) checkpoints last message_id/bill_id; per-tenant errors are isolated."""
    from core.ingest.application.poller import InboxAttachment, InboxMessage, poll_sources_once

    xml_bytes = (DEMO_DATA_DIR / "inbox/attachments/1C26TTN_00001425.xml").read_bytes()

    with worker_db.connect() as wconn:
        mbs = [
            r["mailbox"]
            for r in wconn.execute("SELECT mailbox FROM core.tenants ORDER BY tenant_id").fetchall()
        ]
    failing_mailbox, ok_mailbox = mbs[0], mbs[1]

    class StubSource:
        def __init__(self) -> None:
            self.inbox_calls: list[tuple[str, str | None]] = []
            self.bills_calls: list[tuple[str, str | None]] = []

        def list_inbox_messages(self, mailbox: str, after: str | None = None):
            self.inbox_calls.append((mailbox, after))
            if mailbox == failing_mailbox:
                raise RuntimeError("simulated upstream 503 on one tenant mailbox")
            if after == "msg_term_01":
                return [], None
            return [
                InboxMessage(
                    message_id="msg_term_01",
                    from_address="billing@vendor.test",
                    subject="Hoa don",
                    body_text="Gui hoa don",
                    received_at=fixed_clock.now(),
                    attachments=(
                        InboxAttachment(
                            attachment_id="att_1",
                            filename="1C26TTN_00001425.xml",
                            content_type="application/xml",
                            raw_bytes=xml_bytes,
                        ),
                    ),
                )
            ], None  # terminal page: next_cursor is None!

        def list_bills(self, wallet_id: str, after: str | None = None):
            self.bills_calls.append((wallet_id, after))
            return [], None

        def fetch_bill_document(self, bill_id: str) -> bytes | None:
            return None

    src = StubSource()
    with worker_db.connect() as wconn:
        res1 = poll_sources_once(wconn, src, clock=fixed_clock)
        res2 = poll_sources_once(wconn, src, clock=fixed_clock)

    assert len(res1) == 1
    assert res2 == []
    # Second call for ok_mailbox received after='msg_term_01' (checkpointed on terminal page!)
    ok_calls = [after for mb, after in src.inbox_calls if mb == ok_mailbox]
    assert ok_calls == [None, "msg_term_01"]


@pytest.mark.db
def test_b2_cross_alert_worker_serializes_with_concurrent_approval_invoice_first(
    seeded_db: Database, worker_db: Database, fixed_clock: FixedClock
) -> None:
    """B2: concurrent approval holds invoice FOR UPDATE while cross_alert worker runs; worker waits on invoice lock,
    reads LIVE approved state, supersedes the newly committed approval, and transitions cleanly to pending_approval.
    """
    import threading

    syrup_xml = (DEMO_DATA_DIR / "inbox/attachments/1C26TAC_00000088.xml").read_bytes()
    with seeded_db.connect() as conn:
        res = ingest_invoice(
            conn,
            IngestCommand(
                tenant_id=TENANT_B,
                raw_bytes=syrup_xml,
                filename="b2_race.xml",
                content_type="application/xml",
                source="email",
            ),
            clock=fixed_clock,
        )
        inv_b = res.invoice_id
        va_b = conn.execute(
            "SELECT vendor_account_id FROM core.vendor_accounts WHERE tenant_id = %s LIMIT 1",
            (TENANT_B,),
        ).fetchone()["vendor_account_id"]
        with conn.transaction():
            conn.execute(
                "UPDATE core.invoices SET status = 'pending_approval', severity = 'green' WHERE invoice_id = %s",
                (inv_b,),
            )
        publish_cross_alert(
            conn,
            indicators=[{"kind": "tax_id", "value_hash": hash_tax_id_indicator("0999090001")}],
            reason_codes=["PERSONAL_ACCOUNT"],
            published_by="stf_01",
            clock=fixed_clock,
        )

    apv_id = new_id("apv")
    lock_acquired = threading.Event()
    worker_started = threading.Event()
    worker_error: list[BaseException] = []

    def _run_worker() -> None:
        try:
            lock_acquired.wait(timeout=5)
            worker_started.set()
            with worker_db.connect() as wconn:
                process_core_outbox_once(wconn, RecordingGate(), clock=fixed_clock)
        except BaseException as exc:
            worker_error.append(exc)

    t = threading.Thread(target=_run_worker)
    t.start()

    # Simulate merchant_api.approve_invoice holding FOR UPDATE on core.invoices, inserting approval, updating to approved
    with seeded_db.connect() as mconn:
        with mconn.transaction():
            mconn.execute(
                "SELECT * FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s FOR UPDATE",
                (TENANT_B, inv_b),
            ).fetchone()
            lock_acquired.set()
            worker_started.wait(timeout=5)
            # Give worker thread a moment to reach SELECT ... FOR UPDATE on core.invoices
            import time as _time
            _time.sleep(0.15)
            mconn.execute(
                """
                INSERT INTO core.approvals (
                    approval_id, tenant_id, invoice_id, job_id, status, amount_vnd,
                    payee_account_id, channel, intent_hash, method, created_at
                )
                VALUES (%s, %s, %s, %s, 'active', 8800000, %s, 'bank_transfer', %s, 'single', %s)
                """,
                (apv_id, TENANT_B, inv_b, res.job_id, va_b, "a" * 64, fixed_clock.now()),
            )
            mconn.execute(
                "UPDATE core.invoices SET status = 'approved', version = version + 1 WHERE invoice_id = %s",
                (inv_b,),
            )
    t.join(timeout=10)
    assert worker_error == []

    with seeded_db.connect() as conn:
        inv_after = conn.execute(
            "SELECT status, verification_required, reason_codes FROM core.invoices WHERE invoice_id = %s",
            (inv_b,),
        ).fetchone()
        apv_after = conn.execute(
            "SELECT status, superseded_reason FROM core.approvals WHERE approval_id = %s",
            (apv_id,),
        ).fetchone()
    # Consistent final state: invoice reverted to pending_approval with verification_required=True AND approval superseded!
    assert inv_after["status"] == "pending_approval"
    assert inv_after["verification_required"] is True
    assert "CROSS_ALERT_HIT" in inv_after["reason_codes"]
    assert apv_after["status"] == "superseded"
    assert apv_after["superseded_reason"] == "NEW_SYSTEM_FINDING"


@pytest.mark.db
def test_b3_unresolved_payment_event_defers_then_resolves_via_gate_and_handles_422_nested(
    seeded_db: Database, worker_db: Database, fixed_clock: FixedClock
) -> None:
    """B3: unknown approval linkage defers without transitioning or writing receipt; resolves via GET /gate/intents/{id};
    422 nested payment_intent stores Gate's authoritative approval_id.
    """
    _ensure_ledger_outbox(seeded_db)
    xml_1 = (DEMO_DATA_DIR / "inbox/attachments/1C26TTN_00001425.xml").read_bytes()
    with seeded_db.connect() as conn:
        r1 = ingest_invoice(
            conn,
            IngestCommand(tenant_id=TENANT_A, raw_bytes=xml_1, filename="b3.xml", content_type="application/xml", source="email"),
            clock=fixed_clock,
        )
        va = conn.execute(
            "SELECT vendor_account_id FROM core.vendor_accounts WHERE tenant_id = %s LIMIT 1",
            (TENANT_A,),
        ).fetchone()["vendor_account_id"]
        apv_id = new_id("apv")
        pi_unresolved = new_id("pi")
        evt_fail = new_id("evt")
        with conn.transaction():
            conn.execute("UPDATE core.invoices SET status = 'paying' WHERE invoice_id = %s", (r1.invoice_id,))
            conn.execute(
                """
                INSERT INTO core.approvals (
                    approval_id, tenant_id, invoice_id, job_id, status, amount_vnd,
                    payee_account_id, channel, intent_hash, method, created_at
                )
                VALUES (%s, %s, %s, %s, 'active', 26500000, %s, 'bank_transfer', %s, 'single', %s)
                """,
                (apv_id, TENANT_A, r1.invoice_id, r1.job_id, va, "f" * 64, fixed_clock.now()),
            )
            conn.execute(
                """
                INSERT INTO ledger.outbox (event_id, type, occurred_at, tenant_id, data)
                VALUES (%s, 'payment.failed', %s, %s, %s)
                """,
                (evt_fail, fixed_clock.now(), TENANT_A, Jsonb({"payment_intent_id": pi_unresolved, "invoice_id": r1.invoice_id, "failure_code": "TIMEOUT"})),
            )

    # Tick 1: Gate does NOT know pi_unresolved yet -> MUST defer (no status change, no receipt!)
    gate_lookup = RecordingGate()
    with worker_db.connect() as wconn:
        n1 = process_ledger_outbox_once(wconn, gate_client=gate_lookup, clock=fixed_clock)
        inv1 = wconn.execute("SELECT status FROM core.invoices WHERE invoice_id = %s", (r1.invoice_id,)).fetchone()
        rcpt1 = wconn.execute("SELECT 1 FROM core.outbox_receipts WHERE source = 'ledger.outbox' AND event_id = %s", (evt_fail,)).fetchone()
    assert n1 == 0
    assert inv1["status"] == "paying"
    assert rcpt1 is None

    # Tick 2: Gate GET /intents/{id} now returns authoritative approval_id -> event processes cleanly and writes receipt!
    gate_lookup.authorized_by_invoice[r1.invoice_id] = [
        {"payment_intent_id": pi_unresolved, "invoice_id": r1.invoice_id, "approval_id": apv_id, "status": "failed"}
    ]
    with worker_db.connect() as wconn:
        n2 = process_ledger_outbox_once(wconn, gate_client=gate_lookup, clock=fixed_clock)
        inv2 = wconn.execute("SELECT status FROM core.invoices WHERE invoice_id = %s", (r1.invoice_id,)).fetchone()
        apv2 = wconn.execute("SELECT status FROM core.approvals WHERE approval_id = %s", (apv_id,)).fetchone()
        rcpt2 = wconn.execute("SELECT 1 FROM core.outbox_receipts WHERE source = 'ledger.outbox' AND event_id = %s", (evt_fail,)).fetchone()
    assert n2 == 1
    assert inv2["status"] == "pending_approval"
    assert apv2["status"] == "superseded"
    assert rcpt2 is not None

    # Part B: 422 nested payment_intent stores Gate's authoritative approval_id and does NOT call execute_intent
    apv_new = new_id("apv")
    pi_422 = new_id("pi")
    with seeded_db.connect() as conn:
        with conn.transaction():
            conn.execute(
                "UPDATE core.invoices SET status = 'scheduled', scheduled_for = %s WHERE invoice_id = %s",
                (fixed_clock.today(), r1.invoice_id),
            )
            conn.execute(
                """
                INSERT INTO core.approvals (
                    approval_id, tenant_id, invoice_id, job_id, status, amount_vnd,
                    payee_account_id, channel, intent_hash, method, created_at
                )
                VALUES (%s, %s, %s, %s, 'active', 26500000, %s, 'bank_transfer', %s, 'single', %s)
                """,
                (apv_new, TENANT_A, r1.invoice_id, r1.job_id, va, "9" * 64, fixed_clock.now()),
            )

    class Gate422(RecordingGate):
        def create_intent(self, *, invoice_id: str, approval_id: str) -> dict[str, Any]:
            return {
                "code": "GATE_DENIED",
                "payment_intent": {
                    "payment_intent_id": pi_422,
                    "invoice_id": invoice_id,
                    "approval_id": apv_id,  # Gate's authoritative approval_id (different from requested!)
                    "status": "denied",
                },
            }

    g422 = Gate422()
    with worker_db.connect() as wconn:
        execute_scheduled_payments_once(wconn, g422, clock=fixed_clock)
        link = wconn.execute(
            "SELECT approval_id FROM core.payment_intent_links WHERE payment_intent_id = %s",
            (pi_422,),
        ).fetchone()
    assert link is not None and link["approval_id"] == apv_id
    assert g422.executed == []


@pytest.mark.db
def test_payment_event_for_an_approval_core_no_longer_has_is_deferred_not_fatal(
    seeded_db: Database, worker_db: Database, fixed_clock: FixedClock
) -> None:
    """Gate and core diverged (e.g. after a demo reset): the event is deferred, the tick survives."""
    _ensure_ledger_outbox(seeded_db)
    xml_1 = (DEMO_DATA_DIR / "inbox/attachments/1C26TTN_00001425.xml").read_bytes()
    with seeded_db.connect() as conn:
        r1 = ingest_invoice(
            conn,
            IngestCommand(tenant_id=TENANT_A, raw_bytes=xml_1, filename="gone.xml", content_type="application/xml", source="email"),
            clock=fixed_clock,
        )
        pi_explicit, pi_via_gate = new_id("pi"), new_id("pi")
        evt_explicit, evt_via_gate = new_id("evt"), new_id("evt")
        with conn.transaction():
            conn.execute("UPDATE core.invoices SET status = 'paying' WHERE invoice_id = %s", (r1.invoice_id,))
            for evt, pi, data in (
                (evt_explicit, pi_explicit, {"approval_id": "apv_gone_from_core"}),
                (evt_via_gate, pi_via_gate, {}),
            ):
                conn.execute(
                    "INSERT INTO ledger.outbox (event_id, type, occurred_at, tenant_id, data) VALUES (%s, 'payment.executed', %s, %s, %s)",
                    (evt, fixed_clock.now(), TENANT_A, Jsonb({"payment_intent_id": pi, "invoice_id": r1.invoice_id, **data})),
                )

    gate_lookup = RecordingGate()
    gate_lookup.authorized_by_invoice[r1.invoice_id] = [
        {"payment_intent_id": pi_via_gate, "invoice_id": r1.invoice_id, "approval_id": "apv_also_gone", "status": "executed"}
    ]
    with worker_db.connect() as wconn:
        processed = process_ledger_outbox_once(wconn, gate_client=gate_lookup, clock=fixed_clock)
        status = wconn.execute("SELECT status FROM core.invoices WHERE invoice_id = %s", (r1.invoice_id,)).fetchone()["status"]
        receipts = wconn.execute(
            "SELECT count(*) AS n FROM core.outbox_receipts WHERE source = 'ledger.outbox' AND event_id IN (%s, %s)",
            (evt_explicit, evt_via_gate),
        ).fetchone()["n"]
        links = wconn.execute(
            "SELECT count(*) AS n FROM core.payment_intent_links WHERE payment_intent_id IN (%s, %s)", (pi_explicit, pi_via_gate)
        ).fetchone()["n"]
        # The connection is still usable: the failed insert was rolled back to its savepoint.
        assert wconn.execute("SELECT 1 AS ok").fetchone()["ok"] == 1
    assert processed == 0
    assert status == "paying"
    assert receipts == 0 and links == 0


@pytest.mark.db
def test_b4_worker_ledger_migration_both_orders_isolated(
    pg_dsn: str, fixed_clock: FixedClock
) -> None:
    """B4: test BOTH migration orders:
    1. ledger created BEFORE Core migrations -> 005/006 grant SELECT to worker -> worker reads ledger.outbox cleanly.
    2. Core migrations FIRST, ledger created AFTER without manual GRANT -> worker isolates ledger permission error
       via savepoint and continues core.outbox + scheduled payments without aborting!
    """
    from urllib.parse import urlparse, urlunparse
    import psycopg
    from psycopg.rows import dict_row
    from core.persistence.db import dsn_for_role
    from core.persistence.migrator import apply_migrations
    from core.persistence.seeder import load_core_seed

    demo_seed_dir = DEMO_DATA_DIR / "core_seed"
    parsed = urlparse(pg_dsn)

    for order in ("ledger_first", "core_first"):
        dbname = f"test_b4_{order}"
        with psycopg.connect(pg_dsn, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {dbname}")
            admin.execute(f"CREATE DATABASE {dbname}")
        db_dsn = urlunparse(parsed._replace(path=f"/{dbname}"))
        try:
            with psycopg.connect(db_dsn, row_factory=dict_row) as conn:
                if order == "ledger_first":
                    with conn.transaction():
                        conn.execute("CREATE SCHEMA ledger")
                        conn.execute(
                            """
                            CREATE TABLE ledger.outbox (
                                seq BIGSERIAL,
                                event_id TEXT PRIMARY KEY,
                                type TEXT NOT NULL,
                                schema_version INT NOT NULL DEFAULT 1,
                                occurred_at TIMESTAMPTZ NOT NULL,
                                tenant_id TEXT NULL,
                                trace_id TEXT NULL,
                                data JSONB NOT NULL,
                                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                            )
                            """
                        )
                    apply_migrations(conn)
                else:
                    apply_migrations(conn)
                    # Gate migrates later without granting SELECT to worker!
                    with conn.transaction():
                        conn.execute("CREATE SCHEMA ledger")
                        conn.execute(
                            """
                            CREATE TABLE ledger.outbox (
                                seq BIGSERIAL,
                                event_id TEXT PRIMARY KEY,
                                type TEXT NOT NULL,
                                schema_version INT NOT NULL DEFAULT 1,
                                occurred_at TIMESTAMPTZ NOT NULL,
                                tenant_id TEXT NULL,
                                trace_id TEXT NULL,
                                data JSONB NOT NULL,
                                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                            )
                            """
                        )
                load_core_seed(conn, seed_dir=demo_seed_dir, reset=True)
                # Insert one core.outbox event + one ledger.outbox event
                with conn.transaction():
                    conn.execute(
                        """
                        INSERT INTO core.outbox (event_id, type, schema_version, occurred_at, tenant_id, data)
                        VALUES (%s, 'indicator.flagged', 1, %s, NULL, %s)
                        """,
                        (
                            new_id("evt"),
                            fixed_clock.now(),
                            Jsonb(
                                {
                                    "indicators": [{"kind": "tax_id", "value_hash": hash_tax_id_indicator("0999888777")}],
                                    "reason_codes": ["OFFICIAL_FRAUD_LIST"],
                                    "source": "finding",
                                    "source_ref": "srf_b4",
                                }
                            ),
                        ),
                    )
                    conn.execute(
                        """
                        INSERT INTO ledger.outbox (event_id, type, occurred_at, tenant_id, data)
                        VALUES (%s, 'payment.noop', %s, NULL, '{}'::jsonb)
                        """,
                        (new_id("evt"), fixed_clock.now()),
                    )

            wdb = Database(dsn_for_role(db_dsn, "worker", "worker_dev"))
            stats = run_worker_tick(wdb, source_port=None, gate_client=RecordingGate(), clock=fixed_clock)
            assert stats["core_events"] == 1
            if order == "ledger_first":
                assert stats["ledger_events"] == 1
            else:
                # Worker skipped unreadable ledger.outbox via savepoint and did NOT fail or roll back core_events!
                assert stats["ledger_events"] == 0
                with wdb.connect() as wconn:
                    inds = wconn.execute("SELECT COUNT(*) AS cnt FROM risk.indicators").fetchone()
                assert inds["cnt"] == 1
        finally:
            with psycopg.connect(pg_dsn, autocommit=True) as admin:
                admin.execute(f"DROP DATABASE IF EXISTS {dbname}")


@pytest.mark.db
def test_n1_n2_n9_b3_per_intent_ordering_batch_skip_reused_approval_and_strict_gate(
    seeded_db: Database, worker_db: Database, fixed_clock: FixedClock
) -> None:
    """N1: deferred authorized defers executed for same intent on same tick; retry finishes paid.
    N9: >batch_size deferred events never starve healthy intents on the same tick.
    N2: same approval reused after AUTHORIZATION_TIMEOUT ranks by Gate created_at and upserts over stale local link.
    B3 rest: Gate response with missing approval/invoice or tenant mismatch is rejected as unresolved.
    """
    _ensure_ledger_outbox(seeded_db)
    xml_1 = (DEMO_DATA_DIR / "inbox/attachments/1C26TTN_00001425.xml").read_bytes()
    xml_2 = (DEMO_DATA_DIR / "inbox/attachments/1C26TTN_00001430.xml").read_bytes()
    xml_3 = (DEMO_DATA_DIR / "inbox/attachments/1C26TNX_00000744.xml").read_bytes()

    with seeded_db.connect() as conn:
        r1 = ingest_invoice(
            conn,
            IngestCommand(tenant_id=TENANT_A, raw_bytes=xml_1, filename="n1_1.xml", content_type="application/xml", source="email"),
            clock=fixed_clock,
        )
        r2 = ingest_invoice(
            conn,
            IngestCommand(tenant_id=TENANT_A, raw_bytes=xml_2, filename="n1_2.xml", content_type="application/xml", source="email"),
            clock=fixed_clock,
        )
        r3 = ingest_invoice(
            conn,
            IngestCommand(tenant_id=TENANT_A, raw_bytes=xml_3, filename="n2_3.xml", content_type="application/xml", source="email"),
            clock=fixed_clock,
        )
        va = conn.execute(
            "SELECT vendor_account_id FROM core.vendor_accounts WHERE tenant_id = %s LIMIT 1",
            (TENANT_A,),
        ).fetchone()["vendor_account_id"]

        apv1, apv2, apv3, apv3_stale = new_id("apv"), new_id("apv"), new_id("apv"), new_id("apv")
        pi1, pi2 = new_id("pi"), new_id("pi")
        evt_auth1, evt_exec1 = new_id("evt"), new_id("evt")
        evt_auth2, evt_exec2 = new_id("evt"), new_id("evt")

        with conn.transaction():
            for r_obj, apv_id in [(r1, apv1), (r2, apv2), (r3, apv3)]:
                conn.execute(
                    "UPDATE core.jobs SET status = 'completed', completed_at = %s WHERE job_id = %s",
                    (fixed_clock.now(), r_obj.job_id),
                )
                conn.execute(
                    "UPDATE core.invoices SET status = 'scheduled', scheduled_for = %s WHERE invoice_id = %s",
                    (fixed_clock.today(), r_obj.invoice_id),
                )
                conn.execute(
                    """
                    INSERT INTO core.approvals (
                        approval_id, tenant_id, invoice_id, job_id, status, amount_vnd,
                        payee_account_id, channel, intent_hash, method, created_at
                    )
                    VALUES (%s, %s, %s, %s, 'active', 26500000, %s, 'bank_transfer', %s, 'single', %s)
                    """,
                    (apv_id, TENANT_A, r_obj.invoice_id, r_obj.job_id, va, "a" * 64, fixed_clock.now()),
                )
            # Also insert a superseded approval for r3 to seed a stale misattributed local link
            conn.execute(
                """
                INSERT INTO core.approvals (
                    approval_id, tenant_id, invoice_id, job_id, status, amount_vnd,
                    payee_account_id, channel, intent_hash, method, created_at, superseded_at, superseded_reason
                )
                VALUES (%s, %s, %s, %s, 'superseded', 26500000, %s, 'bank_transfer', %s, 'single', %s, %s, 'NEW_JOB')
                """,
                (apv3_stale, TENANT_A, r3.invoice_id, r3.job_id, va, "b" * 64, fixed_clock.now(), fixed_clock.now()),
            )

            # N9: Insert 6 unresolved events (exceeds batch_size=4!) BEFORE healthy pi2 events,
            # plus N1: pi1 authorized followed by pi1 executed!
            for idx in range(6):
                conn.execute(
                    """
                    INSERT INTO ledger.outbox (event_id, type, occurred_at, tenant_id, data)
                    VALUES (%s, 'payment.authorized', %s, %s, %s)
                    """,
                    (new_id("evt"), fixed_clock.now(), TENANT_A, Jsonb({"payment_intent_id": new_id("pi"), "invoice_id": r1.invoice_id})),
                )
            conn.execute(
                """
                INSERT INTO ledger.outbox (event_id, type, occurred_at, tenant_id, data)
                VALUES (%s, 'payment.authorized', %s, %s, %s),
                       (%s, 'payment.executed', %s, %s, %s),
                       (%s, 'payment.authorized', %s, %s, %s),
                       (%s, 'payment.executed', %s, %s, %s)
                """,
                (
                    evt_auth1, fixed_clock.now(), TENANT_A, Jsonb({"payment_intent_id": pi1, "invoice_id": r1.invoice_id}),
                    evt_exec1, fixed_clock.now(), TENANT_A, Jsonb({"payment_intent_id": pi1, "invoice_id": r1.invoice_id}),
                    evt_auth2, fixed_clock.now(), TENANT_A, Jsonb({"payment_intent_id": pi2, "invoice_id": r2.invoice_id}),
                    evt_exec2, fixed_clock.now(), TENANT_A, Jsonb({"payment_intent_id": pi2, "invoice_id": r2.invoice_id}),
                ),
            )

    # Gate fails on FIRST lookup of pi1 (authorized), would succeed on SECOND lookup (executed), and always knows pi2!
    pi1_lookups = {"n": 0}

    class FlakyAuthGate(RecordingGate):
        def get_intent(self, *, payment_intent_id: str) -> dict[str, Any] | None:
            if payment_intent_id == pi1:
                pi1_lookups["n"] += 1
                if pi1_lookups["n"] == 1:
                    return None  # transient miss on authorized!
                return {
                    "payment_intent_id": pi1,
                    "tenant_id": TENANT_A,
                    "invoice_id": r1.invoice_id,
                    "approval_id": apv1,
                    "status": "settled",
                    "created_at": fixed_clock.now().isoformat(),
                }
            if payment_intent_id == pi2:
                return {
                    "payment_intent_id": pi2,
                    "tenant_id": TENANT_A,
                    "invoice_id": r2.invoice_id,
                    "approval_id": apv2,
                    "status": "settled",
                    "created_at": fixed_clock.now().isoformat(),
                }
            return None

    flaky_gate = FlakyAuthGate()

    # Tick 1 (batch_size=4, smaller than 6 stuck events!):
    # - N9: skips all 6 stuck events AND processes pi2 (r2 -> paid!)
    # - N1: pi1 authorized misses lookup -> BOTH evt_auth1 AND evt_exec1 are deferred (NO receipt, r1 stays scheduled!)
    with worker_db.connect() as wconn:
        n1 = process_ledger_outbox_once(wconn, gate_client=flaky_gate, clock=fixed_clock, batch_size=4)
        st1 = wconn.execute("SELECT status FROM core.invoices WHERE invoice_id = %s", (r1.invoice_id,)).fetchone()["status"]
        st2 = wconn.execute("SELECT status FROM core.invoices WHERE invoice_id = %s", (r2.invoice_id,)).fetchone()["status"]
        rcpts_pi1 = wconn.execute(
            "SELECT event_id FROM core.outbox_receipts WHERE source = 'ledger.outbox' AND event_id = ANY(%s)",
            ([evt_auth1, evt_exec1],),
        ).fetchall()
    assert n1 == 2
    assert st2 == "paid"
    assert st1 == "scheduled"
    assert rcpts_pi1 == []
    assert pi1_lookups["n"] == 1  # executed was deferred without even calling get_intent!

    # Tick 2: Gate lookup for pi1 now succeeds -> authorized + executed BOTH run in order -> r1 ends PAID!
    with worker_db.connect() as wconn:
        n2 = process_ledger_outbox_once(wconn, gate_client=flaky_gate, clock=fixed_clock, batch_size=4)
        st1_after = wconn.execute("SELECT status FROM core.invoices WHERE invoice_id = %s", (r1.invoice_id,)).fetchone()["status"]
        apv1_after = wconn.execute("SELECT status FROM core.approvals WHERE approval_id = %s", (apv1,)).fetchone()["status"]
    assert n2 == 2
    assert st1_after == "paid"
    assert apv1_after == "consumed"

    # --- N2: Same approval reused after AUTHORIZATION_TIMEOUT + Gate UPSERT overrides stale local link ---
    pi3_old = "pi_01ZZZZZZZZZZZZZZZZZZZZZZ"  # Deliberately lexicographically GREATER ULID than pi3_new!
    pi3_new = "pi_01AAAAAAAAAAAAAAAAAAAAAA"
    t_old = fixed_clock.now()
    t_new = fixed_clock.now() + timedelta(minutes=5)

    with seeded_db.connect() as conn:
        with conn.transaction():
            conn.execute("UPDATE core.invoices SET status = 'paying' WHERE invoice_id = %s", (r3.invoice_id,))
            # Local cache has pi3_old -> apv3 (t_old) AND a stale misattributed pi3_new -> apv3_stale!
            conn.execute(
                """
                INSERT INTO core.payment_intent_links (payment_intent_id, tenant_id, invoice_id, approval_id, created_at, gate_created_at)
                VALUES (%s, %s, %s, %s, %s, %s),
                       (%s, %s, %s, %s, %s, NULL)
                """,
                (
                    pi3_old, TENANT_A, r3.invoice_id, apv3, t_old, t_old,
                    pi3_new, TENANT_A, r3.invoice_id, apv3_stale, t_old,
                ),
            )
            conn.execute(
                """
                INSERT INTO ledger.outbox (event_id, type, occurred_at, tenant_id, data)
                VALUES (%s, 'payment.expired', %s, %s, %s),
                       (%s, 'payment.authorized', %s, %s, %s),
                       (%s, 'payment.executed', %s, %s, %s)
                """,
                (
                    new_id("evt"), t_old + timedelta(minutes=1), TENANT_A,
                    Jsonb({"payment_intent_id": pi3_old, "invoice_id": r3.invoice_id, "reason": "AUTHORIZATION_TIMEOUT"}),
                    new_id("evt"), t_new, TENANT_A,
                    Jsonb({"payment_intent_id": pi3_new, "invoice_id": r3.invoice_id}),
                    new_id("evt"), t_new + timedelta(seconds=5), TENANT_A,
                    Jsonb({"payment_intent_id": pi3_new, "invoice_id": r3.invoice_id}),
                ),
            )

    class ReusedApprovalGate(RecordingGate):
        def get_intent(self, *, payment_intent_id: str) -> dict[str, Any] | None:
            if payment_intent_id == pi3_old:
                return {
                    "payment_intent_id": pi3_old,
                    "tenant_id": TENANT_A,
                    "invoice_id": r3.invoice_id,
                    "approval_id": apv3,
                    "status": "expired",
                    "created_at": t_old.isoformat(),
                }
            if payment_intent_id == pi3_new:
                return {
                    "payment_intent_id": pi3_new,
                    "tenant_id": TENANT_A,
                    "invoice_id": r3.invoice_id,
                    "approval_id": apv3,  # Same approval reused! Overrides stale local apv3_stale!
                    "status": "settled",
                    "created_at": t_new.isoformat(),
                }
            return None

    with worker_db.connect() as wconn:
        process_ledger_outbox_once(wconn, gate_client=ReusedApprovalGate(), clock=fixed_clock, batch_size=20)
        st3 = wconn.execute("SELECT status FROM core.invoices WHERE invoice_id = %s", (r3.invoice_id,)).fetchone()["status"]
        apv3_st = wconn.execute("SELECT status FROM core.approvals WHERE approval_id = %s", (apv3,)).fetchone()["status"]
        link_new = wconn.execute(
            "SELECT approval_id, gate_created_at FROM core.payment_intent_links WHERE payment_intent_id = %s",
            (pi3_new,),
        ).fetchone()
    assert st3 == "paid"
    assert apv3_st == "consumed"
    assert link_new["approval_id"] == apv3
    assert link_new["gate_created_at"] == t_new

    # --- B3 rest: Gate response missing approval_id or tenant mismatch is rejected as unresolved (no fallback/link) ---
    pi_bad = new_id("pi")
    with seeded_db.connect() as conn:
        with conn.transaction():
            conn.execute(
                "UPDATE core.invoices SET status = 'scheduled', scheduled_for = %s WHERE invoice_id = %s",
                (fixed_clock.today(), r3.invoice_id),
            )
            conn.execute(
                "UPDATE core.approvals SET status = 'active' WHERE approval_id = %s",
                (apv3,),
            )

    class MalformedGate(RecordingGate):
        def create_intent(self, *, invoice_id: str, approval_id: str) -> dict[str, Any]:
            # Missing approval_id! Must NOT fall back to requested approval_id!
            return {"payment_intent_id": pi_bad, "tenant_id": TENANT_A, "invoice_id": invoice_id, "status": "authorized"}

    bad_gate = MalformedGate()
    with worker_db.connect() as wconn:
        execute_scheduled_payments_once(wconn, bad_gate, clock=fixed_clock)
        bad_link = wconn.execute(
            "SELECT * FROM core.payment_intent_links WHERE payment_intent_id = %s",
            (pi_bad,),
        ).fetchone()
    assert bad_link is None
    assert bad_gate.executed == []


@pytest.mark.db
def test_trap_02_cross_alert_links_tenant_b_vendor_through_seller_phone_on_xml(
    seeded_db: Database, fixed_clock: FixedClock
) -> None:
    """TRAP_02 (sim-world-dataset.md §5.1): the BRD_04 fraudster is not in tenant A's registry, so its phone exists
    only in NBan/SDThoai. A cross alert built from BRD_04's indicators must still reach tenant B's syrup vendor."""
    from core.tools.application.executor import _collect_invoice_indicator_pairs

    def _ingest(tenant_id: str, filename: str) -> str:
        with seeded_db.connect() as conn:
            res = ingest_invoice(
                conn,
                IngestCommand(
                    tenant_id=tenant_id,
                    raw_bytes=(DEMO_DATA_DIR / "inbox/attachments" / filename).read_bytes(),
                    filename=filename,
                    content_type="application/xml",
                    source="email",
                ),
                clock=fixed_clock,
            )
            return res.invoice_id

    brd04 = _ingest(TENANT_A, "1C26TAC_00000088.xml")
    trap02 = _ingest(TENANT_B, "1C26TDA_00000231.xml")
    with seeded_db.connect() as conn:
        with conn.transaction():
            conn.execute(
                "UPDATE core.invoices SET status = 'pending_approval', severity = 'green', reason_codes = ARRAY['OK'] "
                "WHERE invoice_id = %s",
                (trap02,),
            )
        brd04_row = conn.execute("SELECT * FROM core.invoices WHERE invoice_id = %s", (brd04,)).fetchone()
        flagged = _collect_invoice_indicator_pairs(conn, brd04_row)
        assert any(kind == "phone" for kind, _ in flagged)
        publish_cross_alert(
            conn,
            indicators=[{"kind": kind, "value_hash": value_hash} for kind, value_hash in flagged],
            reason_codes=["PERSONAL_ACCOUNT", "HIDDEN_INSTRUCTION"],
            published_by="stf_01",
            clock=fixed_clock,
        )
        process_core_outbox_once(conn, RecordingGate(), clock=fixed_clock)
        after = conn.execute(
            "SELECT severity, reason_codes, verification_required FROM core.invoices WHERE invoice_id = %s",
            (trap02,),
        ).fetchone()

    assert after["severity"] == "yellow"
    assert "CROSS_ALERT_HIT" in after["reason_codes"]
    assert after["verification_required"] is True


@pytest.mark.db
def test_no_payment_due_status_is_accepted_by_db_and_kept_out_of_queue(
    seeded_db: Database, fixed_clock: FixedClock
) -> None:
    """Migration 007: EDGE_XML_ADJUST_NEG (-1.620.000 đ) can be stored as `no_payment_due`."""
    with seeded_db.connect() as conn:
        res = ingest_invoice(
            conn,
            IngestCommand(
                tenant_id=TENANT_A,
                raw_bytes=(DEMO_DATA_DIR / "inbox/attachments/1C26TTN_00001430.xml").read_bytes(),
                filename="1C26TTN_00001430.xml",
                content_type="application/xml",
                source="email",
            ),
            clock=fixed_clock,
        )
        with conn.transaction():
            conn.execute(
                "UPDATE core.invoices SET status = 'no_payment_due' WHERE invoice_id = %s", (res.invoice_id,)
            )
        row = conn.execute(
            "SELECT status, total_vnd FROM core.invoices WHERE invoice_id = %s", (res.invoice_id,)
        ).fetchone()
    assert row["status"] == "no_payment_due"
    assert row["total_vnd"] == -1_620_000


@pytest.mark.parametrize(
    ("before", "after", "cancel_reason"),
    [
        ("scheduled", "pending_approval", "OWNER_CANCELLED"),
        ("scheduled", "investigating", "INVOICE_REINVESTIGATED"),
        ("approved", "rejected", "OWNER_CANCELLED"),
        ("auto_pay_eligible", "blocked", "OWNER_CANCELLED"),
        ("blocked", "investigating", None),
        ("scheduled", "scheduled", None),
    ],
)
def test_status_changed_cancels_authorized_intents(before, after, cancel_reason, fixed_clock):
    gate = RecordingGate()
    invoice_id = new_id("inv")
    pi_id = new_id("pi")
    gate.authorized_by_invoice[invoice_id] = [{"payment_intent_id": pi_id, "status": "authorized"}]
    event = {"tenant_id": TENANT_A, "data": {"invoice_id": invoice_id, "from": before, "to": after}}
    _handle_invoice_status_changed(None, event=event, gate_client=gate, now=fixed_clock.now())
    assert gate.cancelled == ([(pi_id, cancel_reason)] if cancel_reason else [])


@pytest.mark.parametrize("problem_code", ["INVALID_STATE", "OTHER_CONFLICT", "UPSTREAM_UNAVAILABLE"])
def test_status_changed_only_ignores_gate_invalid_state(problem_code, fixed_clock, caplog):
    class FailingGate(RecordingGate):
        def cancel_intent(self, *, payment_intent_id: str, reason: str) -> dict[str, Any]:
            if payment_intent_id == first_id:
                if problem_code == "UPSTREAM_UNAVAILABLE":
                    raise UpstreamToolError("UPSTREAM_UNAVAILABLE", "Gate down")
                return {"status": 409, "code": problem_code}
            return super().cancel_intent(payment_intent_id=payment_intent_id, reason=reason)

    gate = FailingGate()
    invoice_id = new_id("inv")
    first_id, second_id = new_id("pi"), new_id("pi")
    gate.authorized_by_invoice[invoice_id] = [
        {"payment_intent_id": first_id, "status": "authorized"},
        {"payment_intent_id": second_id, "status": "authorized"},
    ]
    event = {
        "tenant_id": TENANT_A,
        "data": {"invoice_id": invoice_id, "from": "scheduled", "to": "pending_approval"},
    }
    if problem_code == "INVALID_STATE":
        _handle_invoice_status_changed(None, event=event, gate_client=gate, now=fixed_clock.now())
        assert first_id in caplog.text
        assert gate.cancelled == [(second_id, "OWNER_CANCELLED")]
    else:
        with pytest.raises(UpstreamToolError):
            _handle_invoice_status_changed(None, event=event, gate_client=gate, now=fixed_clock.now())
        assert gate.cancelled == []


class EscrowGate:
    def __init__(self) -> None:
        self.released: list[tuple[str, str, str]] = []
        self.refunded: list[tuple[str, str]] = []

    def release_escrow(self, *, escrow_id: str, approval_id: str, goods_receipt_id: str) -> dict[str, Any]:
        self.released.append((escrow_id, approval_id, goods_receipt_id))
        return {"escrow_id": escrow_id, "status": "released"}

    def refund_escrow(self, *, escrow_id: str, reason: str) -> dict[str, Any]:
        self.refunded.append((escrow_id, reason))
        return {"escrow_id": escrow_id, "status": "refunded"}


def _escrow_world(db: Database, clock: FixedClock, *, link_status: str = "held", expires_in_days: int = 30) -> dict[str, str]:
    """PO + held escrow whose creation approval came from a blocked source invoice; plus a delivery invoice."""
    ids = {k: new_id(p) for k, p in (
        ("po", "po"), ("esc", "esc"), ("create_apv", "apv"), ("release_apv", "apv"), ("grn", "grn"),
        ("source", "inv"), ("delivery", "inv"),
    )}
    with db.connect() as conn:
        va = conn.execute(
            "SELECT vendor_account_id, vendor_id FROM core.vendor_accounts WHERE tenant_id = %s AND status = 'verified' LIMIT 1",
            (TENANT_A,),
        ).fetchone()
        store_id = conn.execute("SELECT store_id FROM core.stores WHERE tenant_id = %s LIMIT 1", (TENANT_A,)).fetchone()["store_id"]
        ids.update(vendor_id=va["vendor_id"], account=va["vendor_account_id"], store=store_id)
        conn.execute(
            "INSERT INTO core.purchase_orders (purchase_order_id, tenant_id, vendor_id, store_id, lines, total_vnd, status, created_by, created_at) "
            "VALUES (%s, %s, %s, %s, '[]', 10000, 'open', 'usr_x', %s)",
            (ids["po"], TENANT_A, va["vendor_id"], store_id, clock.now()),
        )
        for key, status in (("source", "escrow_held"), ("delivery", "pending_approval")):
            doc = new_id("doc")
            conn.execute(
                "INSERT INTO core.invoice_documents (document_id, tenant_id, format, sha256, raw_bytes, received_at) VALUES (%s, %s, 'xml', %s, %s, now())",
                (doc, TENANT_A, doc, b"<t/>"),
            )
            conn.execute(
                "INSERT INTO core.invoices (invoice_id, tenant_id, document_id, vendor_id, store_id, invoice_type, source, status, severity, reason_codes, untrusted, total_vnd, purchase_order_id) "
                "VALUES (%s, %s, %s, %s, %s, 'goods', 'upload', %s, 'red', '{}', '{}', 10000, %s)",
                (ids[key], TENANT_A, doc, va["vendor_id"], store_id, status, ids["po"]),
            )
        for key, invoice in (("create_apv", None), ("release_apv", ids["delivery"])):
            conn.execute(
                "INSERT INTO core.approvals (approval_id, tenant_id, invoice_id, purchase_order_id, source_invoice_id, status, amount_vnd, payee_account_id, channel, intent_hash, approver_user_id, method, created_at) "
                "VALUES (%s, %s, %s, %s, %s, 'active', 10000, %s, 'escrow', %s, 'usr_x', 'single', %s)",
                (ids[key], TENANT_A, invoice, None if invoice else ids["po"], None if invoice else ids["source"],
                 va["vendor_account_id"], "a" * 64, clock.now()),
            )
        conn.execute(
            "INSERT INTO core.escrow_links (escrow_id, tenant_id, purchase_order_id, vendor_id, approval_id, status, expires_on, created_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (ids["esc"], TENANT_A, ids["po"], va["vendor_id"], ids["create_apv"], link_status,
             clock.today() + timedelta(days=expires_in_days), clock.now()),
        )
    return ids


def _add_receipt(db: Database, clock: FixedClock, ids: dict[str, str]) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO core.goods_receipts (goods_receipt_id, tenant_id, purchase_order_id, store_id, lines, confirmed_by, confirmed_at) "
            "VALUES (%s, %s, %s, %s, '[]', 'usr_x', %s)",
            (ids["grn"], TENANT_A, ids["po"], ids["store"], clock.now()),
        )


def _core_event(db: Database, clock: FixedClock, event_type: str, data: dict[str, Any]) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO core.outbox (event_id, type, schema_version, occurred_at, tenant_id, data) VALUES (%s, %s, 1, %s, %s, %s)",
            (new_id("evt"), event_type, clock.now(), TENANT_A, Jsonb(data)),
        )


def _ledger_event(db: Database, clock: FixedClock, event_type: str, data: dict[str, Any]) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO ledger.outbox (event_id, type, occurred_at, tenant_id, data) VALUES (%s, %s, %s, %s, %s)",
            (new_id("evt"), event_type, clock.now(), TENANT_A, Jsonb(data)),
        )


def _status(db: Database, table: str, key: str, value: str) -> str:
    with db.connect() as conn:
        return conn.execute(f"SELECT status FROM core.{table} WHERE {key} = %s", (value,)).fetchone()["status"]


@pytest.mark.db
def test_escrow_held_released_refunded_events_move_invoices_and_approvals(
    seeded_db: Database, worker_db: Database, fixed_clock: FixedClock,
) -> None:
    _ensure_ledger_outbox(seeded_db)
    gate = EscrowGate()
    ids = _escrow_world(seeded_db, fixed_clock, link_status="pending")
    with seeded_db.connect() as conn:
        conn.execute("UPDATE core.invoices SET status = 'blocked' WHERE invoice_id = %s", (ids["source"],))
    _ledger_event(seeded_db, fixed_clock, "escrow.held", {
        "escrow_id": ids["esc"], "purchase_order_id": ids["po"], "source_invoice_id": ids["source"],
    })
    with worker_db.connect() as conn:
        process_ledger_outbox_once(conn, gate_client=gate, clock=fixed_clock)
    assert _status(seeded_db, "invoices", "invoice_id", ids["source"]) == "escrow_held"
    assert _status(seeded_db, "escrow_links", "escrow_id", ids["esc"]) == "held"

    with seeded_db.connect() as conn:
        conn.execute("UPDATE core.invoices SET status = 'approved' WHERE invoice_id = %s", (ids["delivery"],))
    _ledger_event(seeded_db, fixed_clock, "escrow.released", {
        "escrow_id": ids["esc"], "release_invoice_id": ids["delivery"], "source_invoice_id": ids["source"],
    })
    with worker_db.connect() as conn:
        process_ledger_outbox_once(conn, gate_client=gate, clock=fixed_clock)
    assert _status(seeded_db, "invoices", "invoice_id", ids["delivery"]) == "paid"
    assert _status(seeded_db, "invoices", "invoice_id", ids["source"]) == "rejected"
    assert _status(seeded_db, "approvals", "approval_id", ids["release_apv"]) == "consumed"
    assert _status(seeded_db, "escrow_links", "escrow_id", ids["esc"]) == "released"


@pytest.mark.db
def test_escrow_released_for_the_source_invoice_itself_pays_it(
    seeded_db: Database, worker_db: Database, fixed_clock: FixedClock,
) -> None:
    _ensure_ledger_outbox(seeded_db)
    ids = _escrow_world(seeded_db, fixed_clock)
    _ledger_event(seeded_db, fixed_clock, "escrow.released", {
        "escrow_id": ids["esc"], "release_invoice_id": ids["source"], "source_invoice_id": ids["source"],
    })
    with worker_db.connect() as conn:
        process_ledger_outbox_once(conn, gate_client=EscrowGate(), clock=fixed_clock)
    assert _status(seeded_db, "invoices", "invoice_id", ids["source"]) == "paid"
    assert _status(seeded_db, "invoices", "invoice_id", ids["delivery"]) == "pending_approval"


@pytest.mark.db
@pytest.mark.parametrize("event_type", ["escrow.refunded", "escrow.failed"])
def test_escrow_refunded_or_failed_supersedes_creation_approval(
    event_type: str, seeded_db: Database, worker_db: Database, fixed_clock: FixedClock,
) -> None:
    _ensure_ledger_outbox(seeded_db)
    ids = _escrow_world(seeded_db, fixed_clock)
    data = {"escrow_id": ids["esc"], "source_invoice_id": ids["source"]}
    _ledger_event(seeded_db, fixed_clock, event_type, data | ({"reason": "EXPIRED"} if event_type == "escrow.refunded" else {"failure_code": "X"}))
    with worker_db.connect() as conn:
        process_ledger_outbox_once(conn, gate_client=EscrowGate(), clock=fixed_clock)
    assert _status(seeded_db, "approvals", "approval_id", ids["create_apv"]) == "superseded"
    assert _status(seeded_db, "invoices", "invoice_id", ids["source"]) == ("rejected" if event_type == "escrow.refunded" else "escrow_held")
    assert _status(seeded_db, "escrow_links", "escrow_id", ids["esc"]) == event_type.split(".")[1]


@pytest.mark.db
def test_escrow_release_triggers_from_receipt_and_from_approval_once(
    seeded_db: Database, worker_db: Database, fixed_clock: FixedClock,
) -> None:
    _ensure_ledger_outbox(seeded_db)
    gate = EscrowGate()
    ids = _escrow_world(seeded_db, fixed_clock)
    expected = (ids["esc"], ids["release_apv"], ids["grn"])

    # approval exists, receipt arrives later
    _add_receipt(seeded_db, fixed_clock, ids)
    _core_event(seeded_db, fixed_clock, "goods_receipt.confirmed", {"goods_receipt_id": ids["grn"], "purchase_order_id": ids["po"]})
    with worker_db.connect() as conn:
        process_core_outbox_once(conn, gate, clock=fixed_clock)
        process_core_outbox_once(conn, gate, clock=fixed_clock)
    assert gate.released == [expected]

    # Gate reports the release; later triggers do not release again
    _ledger_event(seeded_db, fixed_clock, "escrow.released", {
        "escrow_id": ids["esc"], "release_invoice_id": ids["delivery"], "source_invoice_id": ids["source"],
    })
    _core_event(seeded_db, fixed_clock, "approval.created", {
        "approval_id": ids["release_apv"], "invoice_id": ids["delivery"], "purchase_order_id": None, "method": "single", "reason": None,
    })
    with worker_db.connect() as conn:
        process_ledger_outbox_once(conn, gate_client=gate, clock=fixed_clock)
        process_core_outbox_once(conn, gate, clock=fixed_clock)
    assert gate.released == [expected]


@pytest.mark.db
def test_escrow_release_triggers_when_approval_follows_receipt(
    seeded_db: Database, worker_db: Database, fixed_clock: FixedClock,
) -> None:
    gate = EscrowGate()
    ids = _escrow_world(seeded_db, fixed_clock)
    _add_receipt(seeded_db, fixed_clock, ids)
    with seeded_db.connect() as conn:
        conn.execute("UPDATE core.approvals SET status = 'superseded' WHERE approval_id = %s", (ids["release_apv"],))
    _core_event(seeded_db, fixed_clock, "goods_receipt.confirmed", {"goods_receipt_id": ids["grn"], "purchase_order_id": ids["po"]})
    with worker_db.connect() as conn:
        process_core_outbox_once(conn, gate, clock=fixed_clock)
    assert gate.released == []  # no active escrow-channel approval yet

    with seeded_db.connect() as conn:
        conn.execute("UPDATE core.approvals SET status = 'active' WHERE approval_id = %s", (ids["release_apv"],))
    _core_event(seeded_db, fixed_clock, "approval.created", {
        "approval_id": ids["release_apv"], "invoice_id": ids["delivery"], "purchase_order_id": None, "method": "single", "reason": None,
    })
    with worker_db.connect() as conn:
        process_core_outbox_once(conn, gate, clock=fixed_clock)
    assert gate.released == [(ids["esc"], ids["release_apv"], ids["grn"])]


@pytest.mark.db
def test_held_escrows_are_refunded_on_po_cancel_and_expiry_only(
    seeded_db: Database, worker_db: Database, fixed_clock: FixedClock,
) -> None:
    from core.entrypoints.worker_escrow import refund_due_escrows_once

    gate = EscrowGate()
    cancelled = _escrow_world(seeded_db, fixed_clock)
    expired = _escrow_world(seeded_db, fixed_clock, expires_in_days=-1)
    _escrow_world(seeded_db, fixed_clock)  # healthy
    _escrow_world(seeded_db, fixed_clock, link_status="released", expires_in_days=-1)  # already settled
    with seeded_db.connect() as conn:
        conn.execute("UPDATE core.purchase_orders SET status = 'cancelled' WHERE purchase_order_id = %s", (cancelled["po"],))
    with worker_db.connect() as conn:
        assert refund_due_escrows_once(conn, gate, clock=fixed_clock) == 2
    assert sorted(gate.refunded) == sorted([(cancelled["esc"], "ORDER_CANCELLED"), (expired["esc"], "EXPIRED")])
