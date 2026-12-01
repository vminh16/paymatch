"""Reviewer DB gate: full demo restore, collection policy, aggregates and repeatability."""
from datetime import date
import json
from pathlib import Path

import pytest

from core.ingest.application.ingest_invoice import IngestCommand, ingest_invoice
from core.persistence.seeder import load_core_seed
from core.tools.application.payments import payment_history
from core.tools.application.price_trend import price_trend
from core.merchant.application.money_queries import money_snapshot

DEMO = Path(__file__).resolve().parents[2] / 'sim-world/data/demo'
TENANT_A = 'ten_01M88D3C06B97Y4G0S9W8BVKNG'


class HistoryGate:
    """External Gate seam; actual ledger restoration is tested by Gate's DB suite."""
    def list_settled_payments(self, *, tenant_id):
        data = json.loads((DEMO / 'living_demo.json').read_text())
        return [dict(payment_id=r['entry_id'], payment_intent_id=r['payment_intent_id'], invoice_id=r['invoice_id'],
                     amount_vnd=r['amount_vnd'], approval_method=r['method'], channel='bank_transfer',
                     settled_at=r['issued_on'] + 'T10:00:00+07:00')
                for r in data['history'] if r['tenant_id'] == tenant_id and r['method']]


@pytest.mark.db
def test_demo_reset_restores_history_and_unanalysed_batch_idempotently(demo_reset_db, fixed_clock):
    with demo_reset_db.connect() as conn:
        for _ in range(2):
            counts = load_core_seed(conn, DEMO / 'core_seed', living=True)
            assert counts['history_invoices'] == 386
            assert counts['collected_invoices'] == 18
            assert conn.execute("SELECT count(*) AS n FROM core.jobs WHERE status!='completed'").fetchone()['n'] == 0
            assert conn.execute("SELECT count(*) AS n FROM core.invoices WHERE status='new' AND severity IS NULL").fetchone()['n'] == 18
            assert conn.execute("SELECT count(*) AS n FROM core.approvals a JOIN core.invoices i USING (invoice_id) WHERE i.status='rejected'").fetchone()['n'] == 0
            assert conn.execute("SELECT count(*) AS n FROM core.payment_intent_links").fetchone()['n'] == 381
        totals = payment_history(conn, gate=HistoryGate(), tenant_id=TENANT_A, store_ids=None,
                                 inp={'from': date(2026, 9, 1), 'to': date(2026, 11, 25), 'group_by': 'month'})
        assert len(totals['groups']) == 3
        assert totals['gate_total_vnd'] > totals['prior_payables_total_vnd'] > 0
        rising = price_trend(conn, tenant_id=TENANT_A, store_ids=None, inp={'months': 3}, today=date(2026, 11, 26))
        assert rising['comparable_count'] >= 3
        assert sum(s['went_up'] for s in rising['series']) >= 3
        today = money_snapshot(conn, gate=HistoryGate(), tenant_id=TENANT_A,
                               start=date(2026, 11, 26), end=date(2026, 11, 26), daily=True)
        assert today['auto_paid']['total_vnd'] == 0
        assert today['bulk_approved']['total_vnd'] == 0
        assert today['payments'] == []


@pytest.mark.db
def test_collection_only_mode_keeps_ingestion_idempotent_and_automatic_mode_available(seeded_db, fixed_clock):
    raw = (DEMO / 'inbox/attachments/1C26TTN_00001425.xml').read_bytes()
    with seeded_db.connect() as conn:
        conn.execute('UPDATE core.tenants SET auto_investigate=false WHERE tenant_id=%s', (TENANT_A,))
        cmd = IngestCommand(tenant_id=TENANT_A, raw_bytes=raw, filename='invoice.xml', content_type='application/xml', source='email')
        first = ingest_invoice(conn, cmd, clock=fixed_clock)
        assert first.status == 'new' and first.job_id is None
        assert ingest_invoice(conn, cmd, clock=fixed_clock).invoice_id == first.invoice_id
        conn.execute('UPDATE core.tenants SET auto_investigate=true WHERE tenant_id=%s', (TENANT_A,))
        other = IngestCommand(tenant_id=TENANT_A, raw_bytes=raw.replace(b'00001425', b'00001426'), filename='other.xml', content_type='application/xml', source='upload')
        automatic = ingest_invoice(conn, other, clock=fixed_clock)
        assert automatic.status == 'investigating' and automatic.job_id is not None


@pytest.mark.db
def test_living_demo_invoice_payloads_and_digest_match_contract(seeded_db, fixed_clock):
    from core.merchant.application.serializers import build_full_invoice
    from core.merchant.application.digest_queries import compute_daily_digest
    from paymatch_contracts import Invoice

    class Sim:
        def get_wallet_balance(self, *, wallet_id):
            return dict(balance_vnd=350_000_000, as_of='2026-11-26T08:00:00+07:00')
    with seeded_db.connect() as conn:
        load_core_seed(conn, DEMO / 'core_seed', living=True)
        rows = conn.execute('SELECT * FROM core.invoices WHERE tenant_id=%s ORDER BY invoice_id', (TENANT_A,)).fetchall()
        for row in rows:
            payload = build_full_invoice(conn, row, role='owner')
            Invoice.model_validate(payload)
        digest = compute_daily_digest(conn, gate=HistoryGate(), sim=Sim(), tenant_id=TENANT_A,
                                      target_date=date(2026, 11, 26), as_of=fixed_clock.now())
        assert digest['new_today']['count'] == 17
        assert digest['auto_paid_today']['total_vnd'] == 0
        assert digest['bulk_eligible_invoice_ids'] == []


@pytest.mark.db
def test_restored_bill_documents_keep_dock_source_references(demo_reset_db):
    with demo_reset_db.connect() as conn:
        load_core_seed(conn, DEMO / 'core_seed', living=True)
        data = json.loads((DEMO / 'living_demo.json').read_text())
        for row in data['morning']:
            if row.get('bill'):
                filename = conn.execute('SELECT filename FROM core.invoice_documents WHERE document_id=%s', (row['document_id'],)).fetchone()['filename']
                assert filename == row['bill']['bill_id'] + '.xml'


@pytest.mark.db
def test_historical_bulk_batches_keep_all_approved_members(demo_reset_db):
    from paymatch_contracts.merchant import ApprovalBatch
    with demo_reset_db.connect() as conn:
        load_core_seed(conn, DEMO / 'core_seed', living=True)
        rows = conn.execute('SELECT result FROM core.approval_batches').fetchall()
        assert any(len(row['result']['items']) > 1 for row in rows)
        assert sum(len(row['result']['items']) for row in rows) == 83
        for row in rows:
            ApprovalBatch.model_validate(row['result'])
