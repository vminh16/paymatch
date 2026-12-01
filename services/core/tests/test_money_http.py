"""Money screens at merchant HTTP; fake DB/ports, real authentication and serialization."""

import asyncio
from contextlib import suppress
from copy import deepcopy
from core.tools.domain.payments import VN_TZ
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from core.entrypoints.merchant_api import create_merchant_app
from core.shared.clock import FixedClock
from core.shared.config import CoreSettings
from core.shared.ids import new_id
from core.shared.jwt_tokens import Ed25519KeyManager
from core.tools.application.payments import payment_history
from core.tools.ports import UpstreamToolError
from test_mandate_http import MemoryDatabase


class MoneyDatabase(MemoryDatabase):
    def __init__(self):
        super().__init__()
        self.expenses = []
        self.invoices = []
        self.prior = []
        self.approvals = []
        self.price_items = []
        self.price_lines = []
        self.findings = []

    def execute(self, sql, params=()):
        sql = " ".join(sql.split())
        rows = []
        if "FROM core.tenants" in sql:
            rows = [{"wallet_id": "wallet"}]
        elif "FROM core.stores" in sql:
            rows = []
        elif "FROM core.invoice_lines" in sql:
            rows = deepcopy(self.price_lines)
        elif "FROM core.contract_items" in sql:
            rows = deepcopy(self.price_items)
        elif "FROM core.invoices" in sql:
            rows = deepcopy(self.invoices)
        elif "FROM core.payables" in sql:
            rows = deepcopy(self.prior)
        elif "FROM core.findings" in sql:
            rows = deepcopy(self.findings)
        elif "FROM core.jobs" in sql:
            rows = []
        elif "FROM core.approvals" in sql:
            rows = [deepcopy(a) for a in self.approvals if a.get('status', 'active') in {'active', 'consumed'}]
        elif sql.startswith("INSERT INTO core.expense_records"):
            names = (
                "expense_id",
                "tenant_id",
                "store_id",
                "amount_vnd",
                "payee_name",
                "reason",
                "spent_on",
                "recorded_by",
                "created_at",
            )
            row = dict(zip(names, params))
            self.expenses.append(row)
        elif "FROM core.expense_records" in sql:
            rows = [
                {**r, "store_name": None}
                for r in self.expenses
                if r["tenant_id"] == params[0]
                and r["spent_on"].strftime("%Y-%m") == params[1]
            ]
        else:
            return super().execute(sql, params)
        return SimpleNamespace(
            fetchone=lambda: rows[0] if rows else None, fetchall=lambda: rows
        )


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def money_http():
    db, keys = MoneyDatabase(), Ed25519KeyManager()
    gate = SimpleNamespace(payments=[], fail=False)

    def settled(**kwargs):
        if gate.fail:
            raise UpstreamToolError("UPSTREAM_UNAVAILABLE", "offline")
        assert kwargs["tenant_id"] == db.tenant
        return deepcopy(gate.payments)

    gate.list_settled_payments = settled
    sim = SimpleNamespace(
        get_wallet_balance=lambda **kw: {
            "balance_vnd": 123456,
            "as_of": db.now.isoformat(),
        }
    )
    app = create_merchant_app(
        CoreSettings(),
        db=db,
        gate_client=gate,
        sim_world=sim,
        session_keys=keys,
        clock=FixedClock(db.now),
    )

    def headers(role="owner", key=None):
        return {
            "Authorization": "Bearer "
            + keys.sign(
                {
                    "iss": "core",
                    "aud": "merchant-api",
                    "sub": "person",
                    "tenant_id": db.tenant,
                    "role": role,
                    "name": "Lan",
                    "exp": int(db.now.timestamp()) + 3600,
                }
            ),
            "Idempotency-Key": key or new_id("key"),
        }

    async def tick():
        while True:
            await asyncio.sleep(0.01)

    ticker = asyncio.create_task(tick())
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield SimpleNamespace(client=client, db=db, gate=gate, headers=headers)
    finally:
        ticker.cancel()
        with suppress(asyncio.CancelledError):
            await ticker


@pytest.mark.anyio
async def test_wallet_real_balance_and_roles(money_http):
    h = money_http
    for role in ["owner", "accountant"]:
        r = await h.client.get("/m/wallet", headers=h.headers(role))
        assert r.status_code == 200, r.text
        assert r.json()["balance_vnd"] == 123456
    assert (
        await h.client.get("/m/wallet", headers=h.headers("store_manager"))
    ).status_code == 403


@pytest.mark.anyio
async def test_expense_idempotency_month_total_never_calls_gate(money_http):
    h = money_http
    payload = {
        "amount_vnd": 12000,
        "payee_name": "Cô Ba",
        "reason": "Mua đá",
        "spent_on": h.db.now.astimezone(VN_TZ).date().isoformat(),
    }
    headers = h.headers(key="same")
    first = await h.client.post("/m/expense-records", headers=headers, json=payload)
    assert first.status_code == 201, first.text
    assert (
        await h.client.post("/m/expense-records", headers=headers, json=payload)
    ).json() == first.json()
    changed = await h.client.post(
        "/m/expense-records", headers=headers, json={**payload, "amount_vnd": 13000}
    )
    assert changed.status_code == 409
    r = await h.client.get(
        "/m/expense-records",
        params={"month": payload["spent_on"][:7]},
        headers=h.headers("accountant"),
    )
    assert r.json()["month_total_vnd"] == 12000
    assert r.json()["items"][0]["recorded_by"] == "Lan"
    assert len(h.db.expenses) == 1
    assert (
        await h.client.post(
            "/m/expense-records", headers=h.headers("store_manager"), json=payload
        )
    ).status_code == 403
    assert (
        await h.client.post(
            "/m/expense-records", headers=h.headers(), json={**payload, "reason": " "}
        )
    ).status_code == 400


@pytest.mark.anyio
async def test_statistics_history_equal_spending_summary_and_separate_queue(money_http):
    h = money_http
    today = h.db.now.astimezone(
        __import__("datetime").timezone(__import__("datetime").timedelta(hours=7))
    ).date()
    inv = new_id("inv")
    h.db.invoices = [
        {
            "invoice_id": inv,
            "vendor_id": h.db.vendor,
            "vendor_name": "NCC",
            "store_id": None,
            "symbol": "1C26ABC",
            "number": "12",
            "status": "paid",
            "received_at": h.db.now,
            "total_vnd": 24000,
        }
    ]
    h.gate.payments = [
        {
            "invoice_id": inv,
            "payment_id": new_id("pay"),
            "payment_intent_id": None,
            "amount_vnd": 24000,
            "settled_at": h.db.now,
            "channel": "bank_transfer",
        }
    ]
    params = {"from": today.isoformat(), "to": today.isoformat()}
    h.db.prior = [
        {
            "invoice_id": new_id("inv"),
            "vendor_id": h.db.vendor,
            "vendor_name": "NCC",
            "symbol": "1C26ABC",
            "number": "13",
            "amount_vnd": 5000,
            "paid_at": h.db.now,
        },
        {
            "invoice_id": new_id("inv"),
            "vendor_id": h.db.vendor,
            "vendor_name": "NCC",
            "symbol": "1C26ABC",
            "number": "000012",
            "amount_vnd": 24000,
            "paid_at": h.db.now,
        },
    ]
    h.db.invoices += [
        {
            "invoice_id": new_id("inv"),
            "vendor_name": "NCC",
            "number": str(amount),
            "status": status,
            "received_at": h.db.now,
            "total_vnd": amount,
        }
        for status, amount in [("pending_approval", 9000), ("blocked", 7000)]
    ]
    with h.db.connect(role="merchant", tenant_id=h.db.tenant) as conn:
        expected = payment_history(
            conn,
            gate=h.gate,
            tenant_id=h.db.tenant,
            store_ids=None,
            inp={"from": today, "to": today, "group_by": "vendor"},
        )
    r = await h.client.get("/m/statistics", params=params, headers=h.headers())
    assert r.status_code == 200, r.text
    assert r.json()["total_vnd"] == expected["total_vnd"] == 29000
    assert r.json()["pending"] == {"count": 1, "total_vnd": 9000}
    assert r.json()["blocked"] == {"count": 1, "total_vnd": 7000}
    history = await h.client.get("/m/payments", params=params, headers=h.headers())
    assert history.json()["payments"] == r.json()["payments"]
    assert r.json()["gate_total_vnd"] == 24000
    assert r.json()["prior_payables_total_vnd"] == 5000
    assert {p["source"] for p in r.json()["payments"]} == {"gate", "prior_payable"}
    h.gate.fail = True
    assert (
        await h.client.get("/m/statistics", params=params, headers=h.headers())
    ).status_code == 503
    assert (
        await h.client.get(
            "/m/payments", params=params, headers=h.headers("store_manager")
        )
    ).status_code == 403


@pytest.mark.anyio
async def test_daily_summary_reads_real_approvals_and_current_queue(money_http):
    h = money_http
    r = await h.client.get(
        "/m/summaries/daily",
        params={"date": h.db.now.astimezone(VN_TZ).date().isoformat()},
        headers=h.headers(),
    )
    assert r.status_code == 200, r.text
    assert r.json()["auto_paid"] == {"count": 0, "total_vnd": 0}
    assert r.json()["blocked_count"] == 0


@pytest.mark.anyio
async def test_daily_approval_figures_have_document_and_time_evidence(money_http):
    h = money_http
    inv = new_id("inv")
    h.db.invoices = [
        {
            "invoice_id": inv,
            "vendor_id": h.db.vendor,
            "vendor_name": "NCC thật",
            "number": "17",
            "status": "pending_approval",
            "received_at": h.db.now,
            "total_vnd": 15000,
        }
    ]
    h.db.approvals = [
        {
            "invoice_id": inv,
            "method": "bulk",
            "amount_vnd": 15000,
            "created_at": h.db.now,
        }
    ]
    r = await h.client.get(
        "/m/summaries/daily",
        params={"date": h.db.now.astimezone(VN_TZ).date().isoformat()},
        headers=h.headers(),
    )
    assert r.status_code == 200, r.text
    assert r.json()["bulk_approved"] == {"count": 1, "total_vnd": 15000}
    assert r.json()["approved_invoices"][0]["number"] == "17"
    assert r.json()["approved_invoices"][0]["method_label"] == "Duyệt hàng loạt"
    assert r.json()["approved_invoices"][0]["approved_at"]


@pytest.mark.anyio
async def test_blocked_unknown_amount_is_not_reported_as_zero(money_http):
    h = money_http
    h.db.invoices = [
        {
            "invoice_id": new_id("inv"),
            "vendor_name": "NCC",
            "number": "8",
            "status": "blocked",
            "received_at": h.db.now,
            "total_vnd": None,
        }
    ]
    today = h.db.now.astimezone(VN_TZ).date().isoformat()
    r = await h.client.get(
        "/m/statistics", params={"from": today, "to": today}, headers=h.headers()
    )
    assert r.status_code == 200, r.text
    assert r.json()["blocked"] == {"count": 1, "total_vnd": None}
    assert r.json()["blocked_invoices"][0]["amount_vnd"] is None


@pytest.mark.anyio
async def test_blocked_adjustment_preserves_its_signed_document_amount(money_http):
    h = money_http
    h.db.invoices = [
        {
            "invoice_id": new_id("inv"),
            "vendor_name": "NCC",
            "number": "9",
            "status": "blocked",
            "received_at": h.db.now,
            "total_vnd": -123000,
        }
    ]
    day = h.db.now.astimezone(VN_TZ).date().isoformat()
    r = await h.client.get(
        "/m/statistics", params={"from": day, "to": day}, headers=h.headers()
    )
    assert r.status_code == 200, r.text
    assert r.json()["blocked"]["total_vnd"] == -123000

@pytest.mark.anyio
async def test_daily_auto_paid_proof_matches_the_settled_payments(money_http):
    h = money_http
    auto, single = new_id('inv'), new_id('inv')
    h.db.invoices = [{'invoice_id':i,'vendor_name':'NCC','number':str(n),'status':'paid','received_at':h.db.now,'total_vnd':amount} for i,n,amount in [(auto,11,7000),(single,12,9000)]]
    h.db.approvals = [{'invoice_id':i,'method':method,'amount_vnd':amount,'created_at':h.db.now} for i,method,amount in [(auto,'mandate',7000),(single,'single',9000)]]
    h.gate.payments = [{'invoice_id':i,'payment_id':new_id('pay'),'channel':'bank_transfer','amount_vnd':amount,'settled_at':h.db.now,'approval_method':method} for i,amount,method in [(auto,7000,'mandate'),(single,9000,'single')]]
    day = h.db.now.astimezone(VN_TZ).date().isoformat()
    r = await h.client.get('/m/summaries/daily', params={'date':day}, headers=h.headers())
    assert r.status_code == 200, r.text
    assert r.json()['auto_paid'] == {'count':1,'total_vnd':7000}
    assert [p['invoice_id'] for p in r.json()['auto_paid_payments']] == [auto]
    assert r.json()['single_approved'] == {'count':1,'total_vnd':9000}

@pytest.mark.anyio
async def test_statistics_restores_vendor_shares_daily_payments_and_rejected(money_http):
    h = money_http
    day = h.db.now.astimezone(VN_TZ).date().isoformat()
    ids = [new_id('inv') for _ in range(3)]
    h.db.invoices = [dict(invoice_id=i, vendor_id=h.db.vendor if n < 2 else new_id('ven'), vendor_name='Công ty Gate software new goods' if n < 2 else 'Khác', number=str(n), status='paid', received_at=h.db.now, total_vnd=amount) for n,(i,amount) in enumerate(zip(ids,[10000,20000,10000]))]
    h.gate.payments = [dict(invoice_id=i,payment_id=new_id('pay'),amount_vnd=amount,settled_at=h.db.now,channel='bank_transfer') for i,amount in zip(ids,[10000,20000,10000])]
    h.db.invoices += [dict(invoice_id=new_id('inv'),vendor_name='Từ chối',number='8',status='rejected',received_at=h.db.now,total_vnd=8000)]
    r = await h.client.get('/m/statistics', params={'from':day,'to':day}, headers=h.headers())
    assert r.status_code == 200, r.text
    d=r.json()
    assert d['by_vendor'][0] == {'vendor_name':'Công ty Gate software new goods','amount_vnd':30000,'share_pct':75,'invoice_count':2}
    assert d['by_day'] == [{'date':day,'amount_vnd':40000,'height_pct':100,'invoice_count':3}]
    assert d['rejected'] == {'count':1,'total_vnd':8000}
    assert d['blocked']['count'] == 0

@pytest.mark.anyio
async def test_cash_flow_seven_days_excludes_paid_blocked_rejected_and_preserves_unknown(money_http):
    from datetime import timedelta
    h=money_http
    today=h.db.now.astimezone(VN_TZ).date()
    def invoice(status, amount, offset=0):
        return dict(invoice_id=new_id('inv'),vendor_name='Quán Open Kitchen',number=status,status=status,received_at=h.db.now,total_vnd=amount,due_on=today+timedelta(days=offset))
    paid=invoice('scheduled',99999)
    h.db.invoices=[invoice('pending_approval',10000,-2),invoice('approved',20000,6),invoice('blocked',7000),invoice('rejected',9000),invoice('paid',50000),invoice('scheduled',12000,7),paid]
    h.gate.payments=[dict(invoice_id=paid['invoice_id'],payment_id=new_id('pay'),amount_vnd=99999,settled_at=h.db.now,channel='bank_transfer')]
    for role in ['owner','accountant']:
        r=await h.client.get('/m/cash-flow',headers=h.headers(role))
        assert r.status_code==200,r.text
        d=r.json()
        assert len(d['days'])==7
        assert d['days'][0]['due']=={'count':1,'total_vnd':10000}
        assert d['due']=={'count':2,'total_vnd':30000}
        assert d['remaining_vnd']==93456
        assert d['blocked']=={'count':1,'total_vnd':7000}
    assert (await h.client.get('/m/cash-flow',headers=h.headers('store_manager'))).status_code==403
    h.db.invoices.append(invoice('investigating',None,1))
    r=await h.client.get('/m/cash-flow',headers=h.headers())
    assert r.json()['due']=={'count':3,'total_vnd':None}
    assert r.json()['remaining_vnd'] is None
    h.gate.fail=True
    assert (await h.client.get('/m/cash-flow',headers=h.headers())).status_code==503

@pytest.mark.anyio
async def test_budget_reads_gate_reservations_and_prices_use_existing_trend_logic(money_http):
    h=money_http
    h.gate.get_daily_budget=lambda **kw:dict(date=kw['date_str'],auto_pay_limit_vnd=50000,auto_pay_used_vnd=12000,auto_pay_reserved_vnd=3000,total_paid_vnd=99999)
    for role in ['owner','accountant']:
        r=await h.client.get('/m/auto-pay-budget',headers=h.headers(role))
        assert r.status_code==200,r.text
        assert r.json()['auto_pay_remaining_vnd']==35000
        r=await h.client.get('/m/price-trends',headers=h.headers(role))
        assert r.status_code==200,r.text
        assert r.json()['series']==[]
        assert r.json()['comparison_note']=='Chưa đủ lịch sử để so sánh với tháng trước.'
    for path in ['/m/auto-pay-budget','/m/price-trends']:
        assert (await h.client.get(path,headers=h.headers('store_manager'))).status_code==403

@pytest.mark.anyio
async def test_price_route_returns_code_computed_monthly_increase_and_budget_fails_closed(money_http):
    h=money_http
    h.db.price_items=[dict(sku='milk',vendor_id=h.db.vendor,vendor_name='Công ty Gate software new goods',name='Sữa new zealand',base_unit='hộp',pack_qty='12',unit_price='120000',pack_spec='thùng 12 hộp')]
    h.db.price_lines=[dict(vendor_id=h.db.vendor,sku='milk',month=month,line_id=new_id('line'),name='thùng 12 hộp',unit='thùng',quantity='1',unit_price=price,amount_vnd=None) for month,price in [('2026-10','120000'),('2026-11','144000')]]
    r=await h.client.get('/m/price-trends',headers=h.headers())
    assert r.status_code==200,r.text
    series=r.json()['series'][0]
    assert series['vendor_name']=='Công ty Gate software new goods'
    assert series['item_name']=='Sữa new zealand'
    assert series['points'][-1]['avg_unit_price']=='12000.000000'
    assert series['change_vs_previous_pct']=='20.000000'
    def offline(**kwargs):
        raise UpstreamToolError('UPSTREAM_TIMEOUT','offline')
    h.gate.get_daily_budget=offline
    r=await h.client.get('/m/auto-pay-budget',headers=h.headers())
    assert r.status_code==503
    assert 'Không tải được hạn mức' in r.json()['detail']

@pytest.mark.anyio
@pytest.mark.parametrize('status, body', [(403, {'detail':'denied'}), (200, {'auto_pay_limit_vnd':50000}), (200, {'date':'2026-11-30','auto_pay_limit_vnd':-1,'auto_pay_used_vnd':0,'auto_pay_reserved_vnd':0,'total_paid_vnd':0})])
async def test_budget_upstream_refusal_or_malformed_data_never_becomes_a_number(money_http, status, body):
    import httpx
    from core.tools.adapters.http_gate import HttpGateAdapter
    h=money_http
    with httpx.Client(transport=httpx.MockTransport(lambda request:httpx.Response(status,json=body))) as client:
        h.gate.get_daily_budget=HttpGateAdapter('http://gate',client=client).get_daily_budget
        r=await h.client.get('/m/auto-pay-budget',headers=h.headers())
        assert r.status_code==503,r.text
        assert 'auto_pay_remaining_vnd' not in r.json()

@pytest.mark.anyio
async def test_business_clock_and_bounded_statistics(money_http):
    h = money_http
    clock = await h.client.get('/m/business-clock', headers=h.headers())
    assert clock.status_code == 200
    assert clock.json()['today'] == h.db.now.astimezone(VN_TZ).date().isoformat()
    assert clock.json()['money_max_range_days'] == 366
    for start in ['1202-01-01', '1900-01-01']:
        r = await h.client.get('/m/statistics', params={'from':start,'to':'2026-11-26'}, headers=h.headers())
        assert r.status_code == 400
        assert '366 ngày' in r.json()['detail']

@pytest.mark.anyio
async def test_daily_uses_ledger_method_even_after_approval_superseded(money_http):
    h = money_http
    inv = new_id('inv')
    h.db.invoices = [dict(invoice_id=inv,vendor_name='NCC',number='908',status='paid',received_at=h.db.now,total_vnd=3709765)]
    h.db.approvals = [dict(invoice_id=inv,method='single',status='consumed',amount_vnd=14305323,created_at=h.db.now)]
    h.gate.payments = [dict(invoice_id=inv,payment_id=new_id('pay'),channel='bank_transfer',approval_method='mandate',amount_vnd=3709765,settled_at=h.db.now)]
    r = await h.client.get('/m/summaries/daily', params={'date':h.db.now.astimezone(VN_TZ).date().isoformat()}, headers=h.headers())
    assert r.json()['auto_paid'] == {'count':1,'total_vnd':3709765}
    assert r.json()['single_approved'] == {'count':1,'total_vnd':14305323}

@pytest.mark.anyio
async def test_flow_includes_all_blocked_and_excludes_day_after_seven_day_window(money_http):
    from datetime import timedelta
    h = money_http
    today = h.db.now.astimezone(VN_TZ).date()
    h.db.invoices = [dict(invoice_id=new_id('inv'),vendor_name='NCC',number=str(n),status=status,received_at=h.db.now,total_vnd=amount,due_on=due) for n,(status,amount,due) in enumerate([('blocked',7333333,today+timedelta(days=20)),('blocked',1000,None),('approved',2000,today+timedelta(days=7))])]
    r = await h.client.get('/m/cash-flow', headers=h.headers())
    assert r.json()['blocked'] == {'count':2,'total_vnd':7334333}
    assert r.json()['blocked_invoices'][0]['due_on'] == (today+timedelta(days=20)).isoformat()
    assert r.json()['due'] == {'count':0,'total_vnd':0}

@pytest.mark.anyio
async def test_finding_http_uses_merchant_diagnostics_without_changing_evidence(money_http):
    h = money_http
    invoice_id = new_id('inv')
    h.db.invoices = [{'invoice_id':invoice_id, 'status':'pending_approval'}]
    h.db.findings = [dict(finding_id=new_id('fnd'),job_id=None,attempt=1,bot_id='system',bot_version=1,skill_version=1,prompt_hash='hash',severity='yellow',severity_reported='yellow',reason_codes=['CUSTOM'],reason={'text':'invoice_account_match: not_in_registry; delta_pct; out_of_range; mức độ green; Payment Gate','provenance':'untrusted','source':'bot_reason'},evidence=[{'kind':'tool_call','ref_id':'original','tool_call_id':'source'}],provenance='untrusted',created_at=h.db.now)]
    response = await h.client.get(f'/m/invoices/{invoice_id}/findings',headers=h.headers())
    assert response.status_code == 200, response.text
    [finding] = response.json()
    assert finding['reason']['text'] == 'Đối chiếu tài khoản hóa đơn: không có trong danh bạ; chênh lệch phần trăm; ngoài mức thông thường; mức độ xanh; cổng thanh toán PayMatch'
    assert finding['reason']['provenance'] == 'untrusted'
    assert finding['evidence'] == h.db.findings[0]['evidence']

@pytest.mark.anyio
async def test_default_app_uses_env_money_config_without_explicit_settings(money_http, monkeypatch):
    h = money_http
    monkeypatch.setenv('DATABASE_URL', 'postgresql://unused')
    monkeypatch.setenv('MONEY_MAX_RANGE_DAYS', '12')
    keys = Ed25519KeyManager()
    app = create_merchant_app(db=h.db,gate_client=h.gate,clock=FixedClock(h.db.now),session_keys=keys)
    token = keys.sign({'iss':'core','aud':'merchant-api','sub':'person','tenant_id':h.db.tenant,'role':'owner','exp':int(h.db.now.timestamp())+3600})
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test') as client:
        response = await client.get('/m/business-clock',headers={'Authorization':'Bearer '+token})
    assert response.status_code == 200, response.text
    assert response.json()['money_max_range_days'] == 12


@pytest.mark.anyio
async def test_payment_metadata_survives_merchant_serialization_without_inventing_prior_fields(money_http):
    h = money_http
    day = h.db.now.astimezone(VN_TZ).date().isoformat()
    h.gate.payments = [{"invoice_id": new_id("inv"), "payment_id": "entry", "payment_intent_id": "intent", "amount_vnd": 42000, "channel": "bank_transfer", "settled_at": h.db.now, "rail_txn_id": "MOMO-real", "transfer_memo": "NCC · 12"}]
    h.db.prior = [{"invoice_id": new_id("inv"), "vendor_id": h.db.vendor, "symbol": "ABC", "number": "13", "amount_vnd": 100, "paid_at": h.db.now}]
    response = await h.client.get("/m/payments", params={"from": day, "to": day}, headers=h.headers())
    assert response.status_code == 200, response.text
    by_source = {p["source"]: p for p in response.json()["payments"]}
    assert by_source["gate"]["rail_txn_id"] == "MOMO-real"
    assert by_source["gate"]["transfer_memo"] == "NCC · 12"
    assert by_source["prior_payable"]["rail_txn_id"] is None
    assert by_source["prior_payable"]["transfer_memo"] is None


@pytest.mark.anyio
async def test_pdf_finding_text_is_readable_without_mutating_business_data(money_http):
    h = money_http
    invoice_id = new_id('inv')
    h.db.invoices = [{'invoice_id': invoice_id, 'status':'pending_approval'}]
    raw = 'Hóa đơn PDF: amount_vnd = 0; DENY; prefetch bắt buộc. [Lỗi tool: INTERNAL_ERROR traceback secret]'
    original = dict(finding_id=new_id('fnd'), job_id=None, attempt=1, bot_id='ingest', bot_version=1,
        skill_version=1, prompt_hash='hash', severity='yellow', severity_reported='yellow',
        reason_codes=['NON_XML_SOURCE'], reason={'text':raw,'provenance':'untrusted','source':'bot_reason'},
        evidence=[{'kind':'invoice','ref_id':invoice_id}], provenance='untrusted', created_at=h.db.now)
    h.db.findings = [deepcopy(original)]
    response = await h.client.get(f'/m/invoices/{invoice_id}/findings', headers=h.headers())
    assert response.status_code == 200
    [finding] = response.json()
    assert finding['reason']['text'] == 'Hóa đơn PDF: Số tiền (đồng) = 0; Không được chi; tra cứu bắt buộc. Nguồn dữ liệu chưa tra cứu được.'
    assert finding['reason_codes'] == ['NON_XML_SOURCE']
    assert finding['evidence'] == original['evidence']
    assert h.db.findings == [original]


@pytest.mark.anyio
async def test_finding_display_names_the_bot_without_changing_normal_findings(money_http):
    h = money_http
    invoice_id = new_id('inv')
    h.db.invoices = [{'invoice_id': invoice_id, 'status':'pending_approval'}]
    original = dict(finding_id=new_id('fnd'), job_id=None, attempt=1, bot_id='system', bot_version=1,
        skill_version=1, prompt_hash='hash', severity='yellow', severity_reported='yellow',
        reason_codes=['NON_XML_SOURCE'], reason={'text':"Công cụ prefetch bắt buộc của bot 'tax' chưa hoàn tất.",
        'provenance':'untrusted','source':'bot_reason'}, evidence=[], provenance='untrusted', created_at=h.db.now)
    normal = deepcopy(original)
    normal['reason']['text'] = 'Hóa đơn 0007123: tổng 1.250.000 đồng, cửa hàng số 2.'
    h.db.findings = [original, normal]
    response = await h.client.get(f'/m/invoices/{invoice_id}/findings', headers=h.headers())
    assert response.status_code == 200
    first, second = response.json()
    assert first['reason']['text'] == 'Công cụ tra cứu bắt buộc của Thuế chưa hoàn tất.'
    assert second['reason'] == normal['reason']
    for result, stored in zip((first, second), h.db.findings):
        for field in ('finding_id','job_id','bot_id','reason_codes','evidence','severity','attempt'):
            assert result[field] == stored[field]
