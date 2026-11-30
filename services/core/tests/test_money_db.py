"""Reviewer-run PostgreSQL proof for tenant scope, QT-05 and payment projection parity."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from core.entrypoints.merchant_api import create_merchant_app
from core.shared.config import CoreSettings
from core.shared.jwt_tokens import Ed25519KeyManager
from core.tools.application.payments import payment_history
from core.tools.domain.payments import VN_TZ
from conftest import TENANT_A, TENANT_B, OWNER_A
from test_internal_api import _ingest_demo


@pytest.mark.db
def test_money_record_replay_rls_and_no_payment_intent(
    seeded_db, merchant_db, fixed_clock
):
    keys = Ed25519KeyManager()
    gate = SimpleNamespace(list_settled_payments=lambda **kwargs: [])
    app = create_merchant_app(
        CoreSettings(),
        db=merchant_db,
        gate_client=gate,
        clock=fixed_clock,
        session_keys=keys,
    )
    client = TestClient(app)

    def headers(tenant=TENANT_A, role="owner"):
        return {
            "Authorization": "Bearer "
            + keys.sign(
                {
                    "iss": "core",
                    "aud": "merchant-api",
                    "sub": OWNER_A,
                    "tenant_id": tenant,
                    "role": role,
                    "name": "Lan",
                    "exp": int(datetime.now(timezone.utc).timestamp()) + 3600,
                }
            ),
            "Idempotency-Key": "qt05-replay",
        }

    today = fixed_clock.now().date().isoformat()
    body = {
        "amount_vnd": 137000,
        "payee_name": "Cô Ba",
        "reason": "Mua đá khẩn",
        "spent_on": today,
    }
    with seeded_db.connect() as conn:
        before = conn.execute(
            "SELECT count(*) AS n FROM core.approvals WHERE tenant_id=%s", (TENANT_A,)
        ).fetchone()["n"]
    first = client.post("/m/expense-records", headers=headers(), json=body)
    assert first.status_code == 201, first.text
    assert (
        client.post("/m/expense-records", headers=headers(), json=body).json()
        == first.json()
    )
    assert (
        client.post(
            "/m/expense-records", headers=headers(), json={**body, "amount_vnd": 138000}
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/m/expense-records", headers=headers(role="store_manager"), json=body
        ).status_code
        == 403
    )
    mine = client.get(
        "/m/expense-records", headers=headers(), params={"month": today[:7]}
    ).json()
    other = client.get(
        "/m/expense-records", headers=headers(TENANT_B), params={"month": today[:7]}
    ).json()
    assert (
        sum(e["expense_id"] == first.json()["expense_id"] for e in mine["items"]) == 1
    )
    assert first.json()["expense_id"] not in [e["expense_id"] for e in other["items"]]
    assert mine["month_total_vnd"] == sum(e["amount_vnd"] for e in mine["items"])
    with seeded_db.connect() as conn:
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM core.approvals WHERE tenant_id=%s",
                (TENANT_A,),
            ).fetchone()["n"]
            == before
        )
    with merchant_db.connect(role="merchant", tenant_id=TENANT_A) as conn:
        spending = payment_history(
            conn,
            gate=gate,
            tenant_id=TENANT_A,
            store_ids=None,
            inp={
                "from": fixed_clock.now().date(),
                "to": fixed_clock.now().date(),
                "group_by": "vendor",
            },
        )
    stats = client.get(
        "/m/statistics", headers=headers(), params={"from": today, "to": today}
    )
    assert stats.status_code == 200, stats.text
    assert stats.json()["total_vnd"] == spending["total_vnd"]
    assert stats.json()["gate_total_vnd"] == spending["gate_total_vnd"]
    assert (
        stats.json()["prior_payables_total_vnd"] == spending["prior_payables_total_vnd"]
    )
    daily = client.get("/m/summaries/daily", headers=headers(), params={"date": today})
    assert daily.status_code == 200, daily.text


@pytest.mark.db
def test_cash_flow_real_invoice_rows_are_tenant_scoped_and_keep_blocked_separate(
    seeded_db, merchant_db, fixed_clock
):
    """Reviewer-run proof through merchant HTTP, with real migrations/RLS and fake rails."""
    keys = Ed25519KeyManager()
    today = fixed_clock.now().astimezone(VN_TZ).date()
    invoice_ids = [
        _ingest_demo(seeded_db, f"inbox/attachments/{filename}", fixed_clock)[0]
        for filename in (
            "1C26TTN_00001425.xml",
            "1C26TNX_00000744.xml",
            "1C26TTN_00001430.xml",
            "1C26TDM_00000312.xml",
        )
    ]
    assert len(set(invoice_ids)) == 4
    with seeded_db.connect() as conn:
        for invoice_id, status, amount, offset in zip(
            invoice_ids,
            ["pending_approval", "approved", "blocked", "rejected"],
            [10000, 20000, 7000, 9000],
            [0, 6, 0, 0],
        ):
            conn.execute(
                """UPDATE core.invoices SET status=%s, total_vnd=%s, due_on=%s
                WHERE tenant_id=%s AND invoice_id=%s""",
                (status, amount, today + timedelta(days=offset), TENANT_A, invoice_id),
            )
        conn.execute(
            "UPDATE core.payables SET status='open', paid_at=NULL WHERE tenant_id=%s",
            (TENANT_A,),
        )
    app = create_merchant_app(
        CoreSettings(),
        db=merchant_db,
        clock=fixed_clock,
        session_keys=keys,
        gate_client=SimpleNamespace(list_settled_payments=lambda **kwargs: []),
        sim_world=SimpleNamespace(
            get_wallet_balance=lambda **kwargs: {
                "balance_vnd": 123456,
                "as_of": fixed_clock.now().isoformat(),
            }
        ),
    )

    def headers(tenant, role="owner"):
        return {
            "Authorization": "Bearer "
            + keys.sign(
                {
                    "iss": "core",
                    "aud": "merchant-api",
                    "sub": OWNER_A,
                    "tenant_id": tenant,
                    "role": role,
                    "name": "Lan",
                    "exp": int(datetime.now(timezone.utc).timestamp()) + 3600,
                }
            )
        }

    with TestClient(app) as client:
        result = client.get("/m/cash-flow", headers=headers(TENANT_A))
        assert result.status_code == 200, result.text
        data = result.json()
        assert data["due"] == {"count": 2, "total_vnd": 30000}
        assert data["remaining_vnd"] == 93456
        assert data["blocked"] == {"count": 1, "total_vnd": 7000}
        other = client.get("/m/cash-flow", headers=headers(TENANT_B))
        assert other.status_code == 200, other.text
        other = other.json()
        assert not set(invoice_ids) & {
            i["invoice_id"] for d in other["days"] for i in d["invoices"]
        }
        assert not set(invoice_ids) & {
            i["invoice_id"] for i in other["blocked_invoices"]
        }
        assert (
            client.get(
                "/m/cash-flow", headers=headers(TENANT_A, "store_manager")
            ).status_code
            == 403
        )


@pytest.mark.db
def test_daily_consumed_approvals_and_settled_mandate_survive_superseding(seeded_db, merchant_db, fixed_clock):
    from core.shared.ids import new_id
    invoice_id, _ = _ingest_demo(seeded_db, 'inbox/attachments/1C26TTN_00001425.xml', fixed_clock)
    with seeded_db.connect() as conn:
        account = conn.execute("SELECT vendor_account_id FROM core.vendor_accounts WHERE tenant_id=%s LIMIT 1", (TENANT_A,)).fetchone()['vendor_account_id']
        for method, status, amount in [('single','consumed',14305323), ('bulk','active',12000), ('single','superseded',999999)]:
            conn.execute("""INSERT INTO core.approvals(approval_id,tenant_id,invoice_id,status,amount_vnd,payee_account_id,channel,intent_hash,method,created_at)
                VALUES (%s,%s,%s,%s,%s,%s,'bank_transfer','hash',%s,%s)""", (new_id('apr'),TENANT_A,invoice_id,status,amount,account,method,fixed_clock.now()))
    keys = Ed25519KeyManager()
    gate = SimpleNamespace(list_settled_payments=lambda **kwargs: [dict(invoice_id=invoice_id,payment_id=new_id('pay'),channel='bank_transfer',approval_method='mandate',rail_txn_id='MOMO-db',transfer_memo='NCC · 1425',amount_vnd=3709765,settled_at=fixed_clock.now())])
    app = create_merchant_app(CoreSettings(),db=merchant_db,gate_client=gate,clock=fixed_clock,session_keys=keys)
    token = keys.sign({'iss':'core','aud':'merchant-api','sub':OWNER_A,'tenant_id':TENANT_A,'role':'owner','exp':int(datetime.now(timezone.utc).timestamp())+3600})
    with TestClient(app) as client:
        response = client.get('/m/summaries/daily',params={'date':fixed_clock.now().astimezone(VN_TZ).date().isoformat()},headers={'Authorization':'Bearer '+token})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['auto_paid'] == {'count':1,'total_vnd':3709765}
    assert data['single_approved'] == {'count':1,'total_vnd':14305323}
    assert data['bulk_approved'] == {'count':1,'total_vnd':12000}
    assert len(data['approved_invoices']) == 2

    assert data['payments'][0]['rail_txn_id'] == 'MOMO-db'
    assert data['payments'][0]['transfer_memo'] == 'NCC · 1425'
