"""Question tools through the real HTTP app, with only DB and external ports replaced."""

from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import asyncio
from httpx import AsyncClient, ASGITransport

from core.entrypoints.internal_api import create_internal_app
from core.shared.clock import FixedClock
from core.shared.config import CoreSettings
from core.shared.ids import new_id
from core.shared.jwt_tokens import Ed25519KeyManager
from core.tools.domain.registry import V1_TOOL_SPECS

pytestmark = pytest.mark.anyio


class ToolDatabase:
    def __init__(self):
        self.tenant = new_id("ten")
        self.job = dict(
            job_id=new_id("job"),
            tenant_id=self.tenant,
            task_type="question",
            attempt=1,
            worker_id="worker",
            lease_expires_at=datetime.now(timezone.utc) + timedelta(seconds=120),
            subject={"user": {"role": "owner", "store_ids": []}},
        )
        self.invoices = []
        self.calls = []
        self.tool_grants = dict.fromkeys(V1_TOOL_SPECS, 1)
        self.pinned_tool_grants = None
        self.query = lambda sql, params: []

    def connect(self, **kwargs):
        return nullcontext(self)

    def transaction(self):
        return nullcontext()

    def execute(self, sql, params=()):
        sql = " ".join(sql.split())
        assert sql.count("%s") == len(params), (sql, params)
        rows = []
        if sql.startswith("SELECT * FROM core.jobs"):
            rows = [self.job]
        elif "FROM control.policies" in sql and "kill_switch" in sql:
            pass
        elif sql.startswith("SELECT tool_id, version FROM control.tool_grants"):
            rows = [{"tool_id": tool, "version": version} for tool, version in self.tool_grants.items()]
        elif sql.startswith("SELECT tool_grant_versions FROM core.job_attempts"):
            rows = [{"tool_grant_versions": self.pinned_tool_grants}]
        elif sql.startswith("UPDATE core.job_attempts SET tool_grant_versions"):
            if self.pinned_tool_grants is None:
                self.pinned_tool_grants = params[0].obj
        elif sql.startswith("SELECT g.tool_id FROM control.tool_grants"):
            rows = [{"tool_id": tool} for tool, version in self.tool_grants.items() if version == 1]
        elif sql.startswith("SELECT control.lock_tool_grant_version"):
            rows = [{"version": self.tool_grants.get(params[1])}]
        elif sql.startswith("SELECT d.enabled AND NOT d.archived"):
            rows = [{"enabled": True}]
        elif sql.startswith("SELECT core.record_gateway_tool_event"):
            rows = [{"recorded": True}]
        elif sql.startswith("INSERT INTO core.tool_calls"):
            self.calls.append(
                dict(
                    tool_call_id=params[0],
                    tool_id=params[5],
                    output=params[7].obj,
                    provenance=params[8],
                    error=params[9].obj if params[9] else None,
                )
            )
        elif sql.startswith("SELECT tool_call_id, tool_id, output"):
            rows = self.calls
        elif sql.startswith("INSERT INTO core.bot_answers"):
            pass
        elif sql.startswith(
            "SELECT * FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s"
        ):
            rows = [
                i
                for i in self.invoices
                if i["tenant_id"] == params[0] and i["invoice_id"] == params[1]
            ]
        else:
            rows = self.query(sql, params)
        return SimpleNamespace(
            fetchone=lambda: rows[0] if rows else None, fetchall=lambda: rows
        )


@pytest.fixture
async def tool_http():
    db = ToolDatabase()
    keys = Ed25519KeyManager()
    clock = FixedClock(datetime(2026, 11, 29, 17, 30, tzinfo=timezone.utc))
    gate = SimpleNamespace()
    app = create_internal_app(
        CoreSettings(internal_agent_service_key="test-key"),
        db=db,
        capability_keys=keys,
        clock=clock,
        gate_client=gate,
        sim_world=SimpleNamespace(),
    )
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")

    async def invoke(tool, inp=None, *, stores=None, invoice=None, requested=None):
        token, _ = keys.issue_capability_token(
            sub="treasury",
            bot_version=1,
            tenant_id=db.tenant,
            job_id=db.job["job_id"],
            invoice_id=invoice,
            attempt=1,
            worker_id="worker",
            tools=[tool],
            store_ids=stores,
        )
        body = {"input": inp or {}}
        if requested:
            body["invoice_id"] = requested
        response = await client.post(
            f"/internal/tools/{tool}:invoke",
            json=body,
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200, response.text
        return response.json()

    async def tick():
        while True:
            await asyncio.sleep(0.01)

    ticker = asyncio.create_task(tick())
    try:
        yield db, gate, invoke, client, keys, clock
    finally:
        ticker.cancel()
        await client.aclose()


@pytest.mark.parametrize(
    "tool",
    [
        "three_way_match",
        "price_check",
        "vendor_registry",
        "cross_alerts",
        "official_fraud_list",
        "einvoice_portal",
        "utility_baseline",
        "payment_policy_preview",
    ],
)
async def test_no_invoice_is_an_error(tool_http, tool):
    _, _, invoke, *_ = tool_http
    inp = (
        {"mappings": [{"line_id": new_id("lin"), "sku": "coffee"}]}
        if tool == "price_check"
        else {}
    )
    result = await invoke(tool, inp)
    assert result["data"] == {}
    assert result["error"]["code"] == "INVALID_INPUT"


async def test_explicit_invoice_cannot_cross_store_or_tenant(tool_http):
    db, _, invoke, *_ = tool_http
    own_store, other_store = new_id("sto"), new_id("sto")
    other = dict(invoice_id=new_id("inv"), tenant_id=db.tenant, store_id=other_store)
    foreign = dict(
        invoice_id=new_id("inv"), tenant_id=new_id("ten"), store_id=own_store
    )
    db.invoices = [other, foreign]
    for row in db.invoices:
        result = await invoke(
            "three_way_match", stores=[own_store], requested=row["invoice_id"]
        )
        assert result["data"] == {}
        assert result["error"]["code"] == "NOT_FOUND"


async def test_bound_invoice_is_rechecked_for_store_visibility(tool_http):
    db, _, invoke, *_ = tool_http
    row = dict(invoice_id=new_id("inv"), tenant_id=db.tenant, store_id=new_id("sto"))
    db.invoices = [row]
    result = await invoke(
        "three_way_match", invoice=row["invoice_id"], stores=[new_id("sto")]
    )
    assert result["error"]["code"] == "NOT_FOUND"


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def test_payment_history_uses_both_sources_and_vietnam_payment_dates(tool_http):
    db, gate, invoke, *_ = tool_http
    vendor, store = new_id("ven"), new_id("sto")
    paid, prior, orphan = new_id("inv"), new_id("inv"), new_id("inv")
    gate.list_settled_payments = lambda **_: [
        dict(
            payment_id=new_id("led"),
            payment_intent_id=new_id("pi"),
            invoice_id=paid,
            channel="bank_transfer",
            amount_vnd=100,
            settled_at="2026-11-29T17:00:00Z",
        ),
        dict(
            payment_id=new_id("led"),
            payment_intent_id=None,
            invoice_id=orphan,
            channel="escrow",
            amount_vnd=200,
            settled_at="2026-11-30T16:59:59Z",
        ),
    ]

    def query(sql, params):
        assert db.tenant == params[0]
        if "FROM core.payables" in sql:
            return [
                dict(
                    invoice_id=i,
                    vendor_id=vendor,
                    vendor_name="NCC",
                    symbol="1C26ABC",
                    number="12",
                    amount_vnd=amount,
                    paid_at=datetime.fromisoformat("2026-11-30T00:00:00+07:00"),
                )
                for i, amount in [(paid, 100), (prior, 300)]
            ]
        if "FROM core.invoices i" in sql:
            return [
                dict(
                    invoice_id=paid,
                    vendor_id=vendor,
                    vendor_name="NCC",
                    store_id=store,
                    store_name="Quán",
                    invoice_type="goods",
                    symbol="1C26ABC",
                    number="11",
                )
            ]
        raise AssertionError(sql)

    db.query = query
    result = await invoke("payment_history", {"from": "2026-11-30", "to": "2026-11-30"})
    data = result["data"]
    assert result["error"] is None
    assert (
        data["total_vnd"],
        data["gate_total_vnd"],
        data["prior_payables_total_vnd"],
        data["invoice_count"],
    ) == (600, 300, 300, 3)
    assert {p["source"] for p in data["payments"]} == {"gate", "prior_payable"}
    assert (
        next(p for p in data["payments"] if p["invoice_id"] == orphan)["vendor_name"]
        == "Chưa biết nhà cung cấp"
    )
    legacy = next(p for p in data["payments"] if p["source"] == "prior_payable")
    assert (legacy["payment_id"], legacy["payment_intent_id"], legacy["channel"]) == (
        None,
        None,
        None,
    )
    assert legacy["symbol"] == "1C26ABC"
    summary = await invoke(
        "spending_summary",
        {"from": "2026-11-30", "to": "2026-11-30", "group_by": "month"},
    )
    assert summary["data"]["total_vnd"] == data["total_vnd"]
    assert summary["data"]["invoice_count"] == 3
    assert summary["data"]["groups"][0]["label"] == "Tháng 2026-11"
    scoped = (
        await invoke(
            "payment_history",
            {"from": "2026-11-30", "to": "2026-11-30"},
            stores=[store],
        )
    )["data"]
    assert scoped["total_vnd"] == 100
    assert "công nợ" in scoped["scope_note"]
    assert (
        await invoke("payment_history", {"from": "2026-11-29", "to": "2026-11-29"})
    )["data"]["total_vnd"] == 0
    assert (
        await invoke("payment_history", {"from": "2026-12-01", "to": "2026-12-01"})
    )["data"]["total_vnd"] == 0
    assert (
        await invoke(
            "payment_history",
            {"from": "2026-11-30", "to": "2026-11-30", "vendor_id": vendor},
        )
    )["data"]["total_vnd"] == 400
    original_payments = gate.list_settled_payments(tenant_id=db.tenant)
    original_payments[0]["settled_at"] = "2026-11-29T16:59:59Z"
    gate.list_settled_payments = lambda **_: original_payments
    # A legacy copy with an in-range date cannot count an invoice paid by Gate on a different date.
    assert (
        await invoke("payment_history", {"from": "2026-11-30", "to": "2026-11-30"})
    )["data"]["total_vnd"] == 500


async def test_gate_failure_never_yields_partial_spending(tool_http):
    from core.tools.ports import UpstreamToolError

    _, gate, invoke, *_ = tool_http

    def unavailable(**kwargs):
        raise UpstreamToolError("UPSTREAM_UNAVAILABLE", "Gate unavailable")

    gate.list_settled_payments = unavailable
    for tool, extra in [
        ("payment_history", {}),
        ("spending_summary", {"group_by": "vendor"}),
    ]:
        result = await invoke(tool, {"from": "2026-11-01", "to": "2026-11-30", **extra})
        assert result["data"] == {}
        assert result["error"]["code"] == "UPSTREAM_UNAVAILABLE"


async def test_invoice_explain_labels_stay_with_the_bot_that_reported_them(tool_http):
    from core.risk.domain.aggregation import REASON_CODE_RULES

    db, _, invoke, *_ = tool_http
    invoice = dict(
        invoice_id=new_id("inv"),
        tenant_id=db.tenant,
        store_id=None,
        invoice_type="goods",
        status="blocked",
        updated_at=datetime.now(timezone.utc),
    )
    db.invoices = [invoice]

    def query(sql, params):
        if "FROM core.findings" in sql:
            return [
                dict(
                    finding_id=new_id("fnd"),
                    bot_id=bot,
                    severity="yellow",
                    reason_codes=[code],
                    evidence=[],
                )
                for bot, code in [
                    ("procurement", "PRICE_ABOVE_CONTRACT"),
                    ("accounts-payable", "NO_GOODS_RECEIPT"),
                ]
            ]
        return []

    db.query = query
    result = await invoke("invoice_explain", {"invoice_id": invoice["invoice_id"]})
    assert result["error"] is None
    findings = result["data"]["findings"]
    assert [(f["bot_id"], f["reason_labels"]) for f in findings] == [
        (
            "procurement",
            [
                {
                    "code": "PRICE_ABOVE_CONTRACT",
                    "label": REASON_CODE_RULES["PRICE_ABOVE_CONTRACT"].label_vi,
                }
            ],
        ),
        (
            "accounts-payable",
            [
                {
                    "code": "NO_GOODS_RECEIPT",
                    "label": REASON_CODE_RULES["NO_GOODS_RECEIPT"].label_vi,
                }
            ],
        ),
    ]


@pytest.mark.parametrize(
    ("used", "reserved", "remaining"),
    [(12_000_000, 3_000_000, 35_000_000), (48_000_000, 5_000_000, 0)],
)
async def test_remaining_limit_survives_tool_bot_answer_and_verifier(
    tool_http, used, reserved, remaining
):
    from core.merchant.domain.conversation_answer import verify_answer

    db, gate, invoke, client, keys, _ = tool_http
    gate.get_daily_budget = lambda **kw: dict(
        date=kw["date_str"],
        auto_pay_used_vnd=used,
        auto_pay_reserved_vnd=reserved,
        auto_pay_limit_vnd=50_000_000,
        total_paid_vnd=18_015_088,
    )
    result = await invoke("spending_limits")
    assert result["data"]["daily_budget"]["date"] == "2026-11-30"
    assert result["data"]["daily_budget"]["auto_pay_remaining_vnd"] == remaining
    token, _ = keys.issue_capability_token(
        sub="treasury",
        bot_version=1,
        tenant_id=db.tenant,
        job_id=db.job["job_id"],
        invoice_id=None,
        attempt=1,
        worker_id="worker",
        tools=["spending_limits"],
    )
    response = await client.post(
        f"/internal/jobs/{db.job['job_id']}/bot-answers",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "bot_id": "treasury",
            "facts": [
                {
                    "key": "auto_pay_remaining_vnd",
                    "value": remaining,
                    "tool_call_id": result["evidence_ref"],
                }
            ],
            "reason_codes": [],
        },
    )
    assert response.status_code == 201, response.text
    fact = response.json()["facts"][0]
    assert fact["verified"] is True
    assert type(fact["value"]) is int
    money = f"{remaining:,}".replace(",", ".") + "đ"
    answer = verify_answer(
        {
            "text": f"Còn {money}",
            "citations": [
                {"tool_call_id": result["evidence_ref"], "values": [str(remaining)]}
            ],
        },
        {result["evidence_ref"]: result["data"]},
    )
    assert answer.text == f"Còn {money}" and answer.unverified_values == []


async def test_queue_pending_and_blocked_are_separate_and_scoped(tool_http):
    from datetime import date

    db, _, invoke, *_ = tool_http
    store = new_id("sto")

    def query(sql, params):
        assert "store_id = ANY(%s)" in sql and params == [db.tenant, [store]]
        return [
            dict(
                status="pending_approval", cnt=1, total=100, min_due=date(2026, 12, 3)
            ),
            dict(status="blocked", cnt=2, total=7333333, min_due=date(2026, 11, 29)),
        ]

    db.query = query
    result = await invoke("queue_status", stores=[store])
    assert result["data"]["pending_approval_total_vnd"] == 100
    assert result["data"]["pending_approval_count"] == 1
    assert result["data"]["blocked_total_vnd"] == 7333333
    assert result["data"]["blocked_count"] == 2
    assert result["data"]["nearest_due_on"] == "2026-12-03"


async def test_due_search_reports_entire_match_not_page_and_applies_scope(tool_http):
    from datetime import date

    db, _, invoke, *_ = tool_http
    store = new_id("sto")
    queries = []

    def query(sql, params):
        queries.append(sql)
        assert "i.due_on >= %s" in sql and "i.due_on <= %s" in sql
        assert "i.store_id = ANY(%s)" in sql and "i.status = ANY(%s)" in sql
        assert params[:4] == [db.tenant, [store], date(2026, 11, 30), date(2026, 12, 6)]
        if "GROUP BY i.status" in sql:
            assert "LIMIT" not in sql
            return [dict(status="pending_approval", cnt=2, total=200)]
        assert params[-1] == 1
        return [
            dict(
                invoice_id=new_id("inv"),
                invoice_type="goods",
                status="pending_approval",
                total_vnd=100,
                due_on=date(2026, 11, 30),
                updated_at=datetime.now(timezone.utc),
            )
        ]

    db.query = query
    result = await invoke(
        "invoice_search",
        {
            "due_from": "2026-11-30",
            "due_to": "2026-12-06",
            "unpaid_only": True,
            "limit": 1,
        },
        stores=[store],
    )
    assert result["data"]["total_count"] == 2 and result["data"]["total_vnd"] == 200
    assert len(result["data"]["items"]) == 1
    assert result["data"]["items"][0]["due_on"] == "2026-11-30"
    assert result["data"]["by_status"] == [
        dict(status="pending_approval", count=2, total_vnd=200)
    ]
    assert len(queries) == 2


@pytest.mark.parametrize(
    "tool,inp",
    [
        ("invoices", {"invoice_ids": ["inv_01M88D3C06B97Y4G0S9W8BVKNG"]}),
        ("price_history", {"sku": "coffee"}),
        ("purchase_orders", {}),
        ("goods_receipts", {}),
        ("payables_ledger", {}),
    ],
)
async def test_bound_vendor_queries_keep_store_scope(tool_http, tool, inp):
    db, _, invoke, *_ = tool_http
    store = new_id("sto")
    inv = dict(
        invoice_id=new_id("inv"),
        tenant_id=db.tenant,
        store_id=store,
        vendor_id=new_id("ven"),
    )
    db.invoices = [inv]

    def query(sql, params):
        assert (
            "FROM core.payables" not in sql
        ), "Legacy payables have no store and must be excluded"
        assert "store_id = ANY(%s)" in sql and [store] in params
        return []

    db.query = query
    assert (await invoke(tool, inp, invoice=inv["invoice_id"], stores=[store]))[
        "error"
    ] is None


async def test_spending_counts_payments_not_invoice_values(tool_http):
    db, gate, invoke, *_ = tool_http
    invoice = new_id("inv")
    gate.list_settled_payments = lambda **_: [
        dict(
            payment_id=new_id("led"),
            invoice_id=invoice,
            payment_intent_id=new_id("pi"),
            amount_vnd=100,
            channel="bank_transfer",
            settled_at="2026-11-30T00:00:00+07:00",
        )
    ]

    def query(sql, params):
        if "FROM core.payables" in sql:
            return [
                dict(
                    invoice_id=new_id("inv"),
                    vendor_id=None,
                    symbol="1C26ABC",
                    number="1",
                    amount_vnd=200,
                    paid_at=datetime.fromisoformat("2026-11-30T00:00:00+07:00"),
                )
            ]
        return [
            dict(
                invoice_id=invoice,
                vendor_id=None,
                vendor_name=None,
                store_id=None,
                store_name=None,
                invoice_type="goods",
                symbol="1C26ABC",
                number="2",
                total_vnd=999,
                month="2026-11",
            )
        ]

    db.query = query
    result = await invoke(
        "spending_summary",
        {"from": "2026-11-30", "to": "2026-11-30", "group_by": "invoice_type"},
    )
    assert result["data"]["total_vnd"] == 300
    assert result["data"]["invoice_count"] == 2
    assert {g["label"] for g in result["data"]["groups"]} == {
        "Hàng hóa",
        "Chưa xác định loại hóa đơn",
    }
    assert (
        result["data"]["gate_total_vnd"] == 100
        and result["data"]["prior_payables_total_vnd"] == 200
    )


@pytest.mark.parametrize("tool", ["inbox", "chat_messages"])
async def test_store_manager_must_bind_invoice_before_reading_correspondence(
    tool_http, tool
):
    _, _, invoke, *_ = tool_http
    result = await invoke(tool, stores=[new_id("sto")])
    assert result["error"]["code"] == "INVALID_INPUT" and result["data"] == {}


async def test_gate_payment_http_port_validates_response_and_never_falls_back_to_empty():
    import httpx
    from core.tools.adapters.http_gate import HttpGateAdapter
    from core.tools.ports import UpstreamToolError

    tenant = new_id("ten")

    def handler(request):
        assert (
            request.url.path == "/gate/payments"
            and request.url.params["tenant_id"] == tenant
        )
        assert request.headers["X-Service-Key"] == "test-gate-key"
        return httpx.Response(
            200,
            json={
                "payments": [
                    dict(
                        payment_id=new_id("led"),
                        payment_intent_id=None,
                        invoice_id=new_id("inv"),
                        amount_vnd=7333333,
                        channel="escrow",
                        settled_at="2026-11-29T17:00:00Z",
                    )
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        gate = HttpGateAdapter("http://gate.test/gate", "test-gate-key", client=client)
        payments = gate.list_settled_payments(tenant_id=tenant)
        assert (
            type(payments[0]["amount_vnd"]) is int
            and payments[0]["amount_vnd"] == 7333333
        )
    for status, payload in [
        (503, {}),
        (403, {}),
        (200, {"items": []}),
        (200, {"payments": [{"amount_vnd": 10}]}),
    ]:
        with httpx.Client(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(status, json=payload)
            )
        ) as client:
            gate = HttpGateAdapter("http://gate.test/gate", client=client)
            with pytest.raises(UpstreamToolError):
                gate.list_settled_payments(tenant_id=tenant)


async def test_question_context_invoice_is_bound_into_the_capability_token_by_core(
    tool_http,
):
    db, _, _, client, keys, clock = tool_http
    store, invoice = new_id("sto"), new_id("inv")
    db.job["subject"].update(
        invoice_id=invoice, user={"role": "store_manager", "store_ids": [store]}
    )

    def query(sql, params):
        if "lookup_job_tenant" in sql:
            return [{"tenant_id": db.tenant}]
        if sql.startswith("SELECT store_id FROM core.invoices"):
            assert params == (db.tenant, invoice)
            return [{"store_id": store}]
        return []

    db.query = query
    response = await client.post(
        f"/internal/jobs/{db.job['job_id']}/session",
        json={"worker_id": "worker", "attempt": 1},
        headers={"X-Service-Key": "test-key"},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert (
        data["context"]["invoice_id"] == invoice
        and data["context"]["today"] == "2026-11-30"
    )
    claims = keys.verify(
        data["supervisor"]["capability_token"], audience="internal-api", issuer="core"
    )
    assert claims["invoice_id"] == invoice and claims["store_ids"] == [store]


async def test_question_completion_stores_vietnamese_display_without_losing_citations(
    tool_http,
):
    db, _, _, client, *_ = tool_http
    db.job["attempt"] = 1
    db.job["subject"].update(message_id=new_id("cmg"), conversation_id=new_id("cnv"))
    tcl = new_id("tcl")
    stored = []
    db.calls.append({
        "tool_call_id": tcl,
        "tool_id": "invoice_search",
        "provenance": "trusted",
        "error": None,
        "output": {"total_vnd": 7333333, "symbol": "1C26TTN", "number": "00001425", "status": "blocked"},
    })

    def query(sql, params):
        if "lookup_job_tenant" in sql:
            return [{"tenant_id": db.tenant}]
        if "SELECT v.bot_id, v.manifest" in sql:
            return [dict(bot_id="procurement", manifest={"name": "Kiểm soát mua hàng"})]
        if sql.startswith("UPDATE core.conversation_messages"):
            stored.append(params)
            return [dict(conversation_id=db.job["subject"]["conversation_id"])]
        return []

    db.query = query
    raw = "<x>procurement PRICE_ABOVE_CONTRACT pending_approval bank_transfer invoice_search</x> 7.333.333đ 1C26TTN 00001425"
    response = await client.post(
        f"/internal/jobs/{db.job['job_id']}:complete",
        headers={"X-Service-Key": "test-key"},
        json={
            "worker_id": "worker",
            "attempt": 1,
            "result": {
                "answer": {
                    "text": raw,
                    "citations": [
                        {
                            "tool_call_id": tcl,
                            "values": ["7333333", "1C26TTN", "00001425"],
                        }
                    ],
                    "tables": [
                        {
                            "title": raw,
                            "columns": ["Trạng thái"],
                            "rows": [["blocked"]],
                            "tool_call_id": tcl,
                        }
                    ],
                    "proposed_actions": [],
                }
            },
        },
    )
    assert response.status_code == 200, response.text
    text, _, citations, _, tables, *_ = stored[0]
    assert (
        "Thu mua" in text and "Chờ duyệt" in text and "Chuyển khoản" in text
    )
    assert "7.333.333đ 1C26TTN 00001425" in text
    assert (
        "<x>" not in text
        and "procurement" not in text
        and "invoice_search" not in text
        and "PRICE_ABOVE_CONTRACT" not in text
    )
    assert tables.obj[0]["rows"] == [["Bị khóa"]]
    assert citations.obj[0]["values"] == ["7333333", "1C26TTN", "00001425"]


async def test_question_three_way_match_uses_visible_invoice_and_actual_receipt(
    tool_http,
):
    db, _, invoke, *_ = tool_http
    store, po, invoice = new_id("sto"), new_id("po"), new_id("inv")
    db.invoices = [
        dict(
            invoice_id=invoice,
            tenant_id=db.tenant,
            store_id=store,
            purchase_order_id=po,
        )
    ]

    def query(sql, params):
        if "FROM core.invoice_lines" in sql:
            assert params == (db.tenant, invoice)
            return [
                dict(
                    line_id=new_id("lin"),
                    kind="goods_service",
                    item_code={"text": "coffee"},
                    quantity="2",
                )
            ]
        assert "store_id = ANY(%s)" in sql and [store] in params
        if "FROM core.purchase_orders" in sql:
            return [
                dict(
                    purchase_order_id=po,
                    store_id=store,
                    lines=[{"sku": "coffee", "quantity": "2"}],
                )
            ]
        if "FROM core.goods_receipts" in sql:
            return [
                dict(
                    goods_receipt_id=new_id("grn"),
                    store_id=store,
                    lines=[{"sku": "coffee", "quantity_received": "2"}],
                )
            ]
        raise AssertionError(sql)

    db.query = query
    result = await invoke("three_way_match", stores=[store], requested=invoice)
    assert result["error"] is None and result["data"]["matched"] is True
    assert (
        result["data"]["missing_goods_receipt"] is False
        and result["data"]["lines"][0]["grn_quantity"] == "2.000000"
    )


@pytest.mark.parametrize("invoice_type", ["goods", "software", "utility"])
async def test_utility_baseline_requires_utility_invoice_and_registered_account(tool_http, invoice_type):
    db, _, invoke, *_ = tool_http
    invoice = new_id("inv")
    db.invoices = [dict(invoice_id=invoice, tenant_id=db.tenant, store_id=new_id("sto"),
                        vendor_id=new_id("ven"), invoice_type=invoice_type, total_vnd=100,
                        untrusted={"seller_name": {"text": "Điện nước"}})]
    result = await invoke("utility_baseline", invoice=invoice)
    assert result["data"] == {}
    assert result["error"]["code"] == "INVALID_INPUT"
    assert "điện nước" in result["error"]["detail"]


async def test_price_trend_reports_zero_comparable_items_but_keeps_above_contract(tool_http):
    db, _, invoke, *_ = tool_http
    def query(sql, params):
        if "FROM core.invoice_lines" in sql:
            return [dict(vendor_id="vendor", sku="milk", month="2026-11", line_id="line",
                         name="milk", unit="kg", quantity="1", unit_price="110", amount_vnd=None)]
        return [dict(vendor_id="vendor", vendor_name="NCC", sku="milk", name="Sữa", base_unit="kg",
                     pack_spec="gói 1kg", pack_qty="1", unit_price="100")]
    db.query = query
    data = (await invoke("price_trend"))["data"]
    assert data["comparable_count"] == 0
    assert "chưa đủ lịch sử" in data["comparison_note"].lower()
    assert data["series"][0]["above_contract"] is True


async def test_due_search_echoes_period_even_with_no_matches(tool_http):
    _, _, invoke, *_ = tool_http
    data = (await invoke("invoice_search", {"due_from": "2026-11-23", "due_to": "2026-11-29"}))["data"]
    assert data["due_from"] == "2026-11-23"
    assert data["due_to"] == "2026-11-29"


async def test_empty_payment_history_echoes_filtered_period(tool_http):
    _, gate, invoke, *_ = tool_http
    gate.list_settled_payments = lambda **_: []
    data = (await invoke("payment_history", {"from": "2026-11-23", "to": "2026-11-29"}))["data"]
    assert data["from"] == "2026-11-23" and data["to"] == "2026-11-29"


async def test_utility_baseline_uses_account_for_bound_invoice_store_and_ignores_redirect(tool_http):
    db, _, invoke, *_ = tool_http
    invoice, store, vendor = new_id("inv"), new_id("sto"), new_id("ven")
    db.invoices = [dict(invoice_id=invoice, tenant_id=db.tenant, store_id=store,
                        vendor_id=vendor, invoice_type="utility", total_vnd=100)]
    def query(sql, params):
        if "FROM core.utility_accounts" in sql:
            assert params == (db.tenant, vendor, store)
            return [{"utility_type": "water"}]
        if "FROM core.invoice_lines" in sql:
            return [{"quantity": "10.000000"}]
        assert params[:3] == (db.tenant, store, "water")
        return [dict(reading_id=new_id("urd"), total_usage="10", total_vnd=100, billing_period="2026-10")]
    db.query = query
    data = (await invoke("utility_baseline", {"store_id": new_id("sto")}, invoice=invoice))["data"]
    assert data["store_id"] == store and data["utility_type"] == "water"
    assert data["current_usage"] == "10.000000" and not data["out_of_range"]


@pytest.mark.parametrize("history, expected_median, expected_count", [
    ([("2026-10", 100), ("2026-09", 200)], 150, 1),
    ([], None, None),
])
async def test_utility_summary_one_month_compares_only_prior_history(
    tool_http, history, expected_median, expected_count
):
    db, _, invoke, *_ = tool_http
    store = new_id("sto")
    db.query = lambda sql, params: [
        dict(store_id=store, store_name="Quán", utility_type="water", total_vnd=amount, billing_period=month)
        for month, amount in [("2026-11", 1000), *history]
    ]
    data = (await invoke("utility_summary", {"months": 1}))["data"]
    item = data["stores"][0]
    assert item["from_month"] == item["to_month"] == "2026-11"
    assert item["median_amount_vnd"] == expected_median
    assert item["out_of_range_months"] == expected_count
    if not history:
        assert "Chưa đủ lịch sử" in item["comparison_note"]


async def test_queue_figures_carry_code_built_vietnamese_meaning(tool_http):
    db, _, invoke, *_ = tool_http
    db.query = lambda sql, params: [dict(status="blocked", cnt=1, total=7333333, min_due=None)]
    data = (await invoke("queue_status"))["data"]
    assert data["pending_approval_summary"] == "Chờ duyệt: 0 hóa đơn, tổng 0đ."
    assert data["blocked_summary"] == "Bị chặn: 1 hóa đơn, tổng 7.333.333đ; không phải khoản chờ duyệt."


async def test_utility_baseline_excludes_the_bound_invoice_month(tool_http):
    from datetime import date

    db, _, invoke, *_ = tool_http
    invoice, store, vendor = new_id("inv"), new_id("sto"), new_id("ven")
    db.invoices = [dict(invoice_id=invoice, tenant_id=db.tenant, store_id=store,
                        vendor_id=vendor, invoice_type="utility", total_vnd=1000, issued_on=date(2026, 11, 20))]
    def query(sql, params):
        if "FROM core.utility_accounts" in sql:
            return [{"utility_type": "water"}]
        if "FROM core.invoice_lines" in sql:
            return []
        readings = [dict(reading_id=new_id("urd"), total_usage="10", total_vnd=amount, billing_period=month)
                    for month, amount in [("2026-11", 1000), ("2026-10", 100)]]
        if "billing_period < %s" in sql:
            assert params[-2] == "2026-11"
            readings = [r for r in readings if r["billing_period"] < params[-2]]
        return readings
    db.query = query
    data = (await invoke("utility_baseline", invoice=invoice))["data"]
    assert data["median_amount_vnd"] == 100
    assert data["out_of_range"] is True


async def test_utility_summary_carries_current_month_coverage_and_vietnamese_notes(tool_http):
    db, _, invoke, *_ = tool_http
    first, second, missing = [new_id("sto") for _ in range(3)]
    def query(sql, params):
        if "FROM core.stores s" in sql:
            return [dict(store_id=s, utility_type=t) for s, t in
                    [(first, "water"), (first, "electricity"), (second, "water"), (missing, "water")]]
        return [dict(store_id=s, store_name="Quán", utility_type=t, total_vnd=100, billing_period=m)
                for s, t, m in [(first, "water", "2026-11"), (first, "water", "2026-10"),
                                (second, "water", "2026-11"), (missing, "water", "2026-10")]]
    db.query = query
    data = (await invoke("utility_summary", {"months": 1}))["data"]
    assert data["current_month"] == "2026-11"
    assert data["stores_with_current_data_count"] == 2
    assert data["stores_without_current_data_count"] == 1
    assert data["readings_with_current_data_count"] == 2
    assert data["readings_without_current_data_count"] == 2
    assert data["compared_stores_count"] == 1
    assert data["not_comparable_stores_count"] == 1
    assert data["compared_readings_count"] == 1
    assert data["not_comparable_readings_count"] == 1
    assert "baseline" not in str(data)


@pytest.mark.parametrize("has_next", [False, True])
async def test_successful_empty_due_search_is_known_empty_and_names_next_unpaid(tool_http, has_next):
    from datetime import date
    db, _, invoke, *_ = tool_http
    store = new_id("sto")
    def query(sql, params):
        if "ORDER BY i.due_on" not in sql:
            return []
        assert "i.store_id = ANY(%s)" in sql and params[0:2] == [db.tenant, [store]]
        assert "i.status = ANY(%s)" in sql and "i.due_on > %s" in sql
        return [dict(invoice_id=new_id("inv"), invoice_type="goods", status="approved",
                     total_vnd=1500000, number="00001425", due_on=date(2026, 12, 3), updated_at=datetime.now(timezone.utc))] if has_next else []
    db.query = query
    data = (await invoke("invoice_search", {"due_from": "2026-11-23", "due_to": "2026-11-29", "unpaid_only": True}, stores=[store]))["data"]
    assert "Không có hóa đơn chưa thanh toán đến hạn trong kỳ" in data["summary"]
    assert "chưa có dữ liệu" not in data["summary"].lower()
    if has_next:
        assert data["next_due_invoice"]["number"] == "00001425"
        assert "00001425" in data["summary"] and "1.500.000đ" in data["summary"] and "03/12/2026" in data["summary"]
    else:
        assert data["next_due_invoice"] is None


async def test_order_context_is_visible_in_session_and_rechecked(tool_http):
    db, _, _, client, _, _ = tool_http
    store, po = new_id('sto'), new_id('po')
    db.job['subject'].update(purchase_order_id=po, user={'role': 'store_manager', 'store_ids': [store]})
    visible_store = store

    def query(sql, params):
        if 'lookup_job_tenant' in sql:
            return [{'tenant_id': db.tenant}]
        if 'FROM core.purchase_orders' in sql:
            assert params == (db.tenant, po)
            return [{'store_id': visible_store}]
        return []

    db.query = query
    async def session():
        response = await client.post(f"/internal/jobs/{db.job['job_id']}/session", json={'worker_id': 'worker', 'attempt': 1}, headers={'X-Service-Key': 'test-key'})
        assert response.status_code == 200, response.text
        return response.json()['context']

    assert (await session())['purchase_order_id'] == po
    visible_store = new_id('sto')
    assert 'purchase_order_id' not in await session()


async def test_order_ledger_uses_only_linked_invoices_and_checks_store(tool_http):
    db, _, invoke, *_ = tool_http
    po, vendor, store = new_id('po'), new_id('ven'), new_id('sto')
    row = dict(invoice_id=new_id('inv'), vendor_id=vendor, symbol='C26', number='123', issued_on=None, due_on=None, amount_vnd=5750000, status='paid', paid_at=None)

    def query(sql, params):
        if sql.startswith('SELECT store_id FROM core.purchase_orders'):
            assert params == (db.tenant, po)
            return [{'store_id': store}]
        if 'FROM core.invoices' in sql:
            assert 'purchase_order_id = %s' in sql
            assert po in params and store in params[-1]
            return [row]
        if 'FROM core.payables' in sql:
            pytest.fail('Unlinked old payables are not evidence for this order')
        return []

    db.query = query
    result = await invoke('payables_ledger', {'purchase_order_id': po}, stores=[store])
    assert result['error'] is None, result
    assert result['data']['entries'][0]['amount_vnd'] == 5750000
    assert result['data']['entries'][0]['status'] == 'paid'
    for tool in ('purchase_orders', 'goods_receipts', 'payables_ledger', 'invoices'):
        denied = await invoke(tool, {'purchase_order_id': po}, stores=[new_id('sto')])
        assert denied['error']['code'] == 'NOT_FOUND'


async def test_merchant_order_conversation_persists_and_queues_context(tool_http):
    from core.entrypoints.merchant_api import create_merchant_app
    db, _, _, _, keys, clock = tool_http
    po, store, other_store = new_id('po'), new_id('sto'), new_id('sto')
    conversation = None
    queued = []
    visible_store = store

    def query(sql, params):
        nonlocal conversation
        if sql.startswith('SELECT store_id FROM core.purchase_orders'):
            assert params == (db.tenant, po)
            return [{'store_id': visible_store}]
        if 'SELECT v.manifest' in sql:
            return [{'manifest': {'task_types': ['question']}}]
        if sql.startswith('INSERT INTO core.conversations'):
            conversation = dict(conversation_id=params[0], tenant_id=params[1], user_id=params[2], title=params[3], context=params[4].obj, status='open', created_at=params[5], updated_at=params[6])
            return [conversation]
        if sql.startswith('SELECT * FROM core.conversations'):
            return [conversation] if conversation else []
        if sql.startswith('INSERT INTO core.jobs'):
            queued.append(params[2].obj)
        return []

    db.query = query
    app = create_merchant_app(CoreSettings(), db=db, session_keys=keys, clock=clock, security_clock=clock)
    token = keys.sign(dict(iss='core', aud='merchant-api', sub=new_id('usr'), tenant_id=db.tenant, role='store_manager', store_ids=[store], exp=int(clock.now().timestamp()) + 3600))
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test', headers={'Authorization': 'Bearer ' + token, 'Idempotency-Key': 'create-order'}) as client:
        context = {'purchase_order_id': po, 'bot_id': 'accounts-payable'}
        response = await client.post('/m/conversations', json={'context': context})
        assert response.status_code == 201, response.text
        cid = response.json()['conversation_id']
        assert response.json()['context'] == context
        loaded = await client.get(f'/m/conversations/{cid}')
        assert loaded.status_code == 200 and loaded.json()['context'] == context
        asked = await client.post(f'/m/conversations/{cid}/messages', json={'text': 'tình trạng đơn này thế nào'}, headers={'Idempotency-Key': 'ask-order'})
        assert asked.status_code == 202, asked.text
        assert queued[0]['purchase_order_id'] == po
        assert queued[0]['bot_id'] == 'accounts-payable'
        for bad in ({**context, 'invoice_id': new_id('inv')}, context):
            visible_store = other_store
            response = await client.post('/m/conversations', json={'context': bad}, headers={'Idempotency-Key': new_id('req')})
            assert response.status_code == 400, response.text
            assert response.json()['code'] == 'VALIDATION_FAILED'
            assert response.json()['errors'][0]['field'] == 'context.purchase_order_id'


async def test_only_visible_order_sessions_gain_trusted_document_tools(tool_http):
    db, _, _, client, _, _ = tool_http
    store, po = new_id('sto'), new_id('po')
    tools = {'purchase_orders', 'goods_receipts', 'payables_ledger', 'invoices', 'invoice_search'}
    db.tool_grants = dict.fromkeys(tools, 1)
    def query(sql, params):
        if 'lookup_job_tenant' in sql:
            return [{'tenant_id': db.tenant}]
        if sql.startswith('SELECT store_id FROM core.purchase_orders'):
            return [{'store_id': store}]
        return []
    db.query = query
    async def granted():
        response = await client.post(f"/internal/jobs/{db.job['job_id']}/session", json={'worker_id': 'worker', 'attempt': 1}, headers={'X-Service-Key': 'test-key'})
        assert response.status_code == 200, response.text
        return {t['tool_id'] for t in response.json()['supervisor']['tools']}
    assert await granted() == {'invoice_search'}
    db.job['subject'].update(purchase_order_id=po, user={'role': 'store_manager', 'store_ids': [store]})
    assert await granted() == tools - {'invoices'}
    db.job['subject']['user']['store_ids'] = [new_id('sto')]
    assert await granted() == {'invoice_search'}


async def test_three_way_match_without_a_linked_order_prefers_the_invoice_store(tool_http):
    # T16 history: a newer order of the same vendor and SKU at another store must not be matched.
    db, _, invoke, *_ = tool_http
    own, other, vendor, invoice = new_id("sto"), new_id("sto"), new_id("ven"), new_id("inv")
    own_po, other_po = new_id("po"), new_id("po")
    db.invoices = [dict(invoice_id=invoice, tenant_id=db.tenant, store_id=own, vendor_id=vendor, purchase_order_id=None)]

    def query(sql, params):
        if "FROM core.invoice_lines" in sql:
            return [dict(line_id=new_id("lin"), kind="goods_service", item_code={"text": "coffee"}, quantity="90")]
        if "FROM core.purchase_orders" in sql:
            return [dict(purchase_order_id=other_po, store_id=other, lines=[{"sku": "coffee", "quantity": "12"}]),
                    dict(purchase_order_id=own_po, store_id=own, lines=[{"sku": "coffee", "quantity": "90"}])]
        if "FROM core.goods_receipts" in sql:
            return []
        raise AssertionError(sql)

    db.query = query
    result = await invoke("three_way_match", stores=[own, other], requested=invoice)
    assert result["error"] is None and result["data"]["purchase_order_id"] == own_po


async def test_three_way_match_breaks_a_same_store_tie_by_the_invoice_quantity(tool_http):
    db, _, invoke, *_ = tool_http
    store, vendor, invoice, small, right = new_id("sto"), new_id("ven"), new_id("inv"), new_id("po"), new_id("po")
    db.invoices = [dict(invoice_id=invoice, tenant_id=db.tenant, store_id=store, vendor_id=vendor, purchase_order_id=None)]

    def query(sql, params):
        if "FROM core.invoice_lines" in sql:
            return [dict(line_id=new_id("lin"), kind="goods_service", item_code={"text": "coffee"}, quantity="90")]
        if "FROM core.purchase_orders" in sql:
            return [dict(purchase_order_id=small, store_id=store, lines=[{"sku": "coffee", "quantity": "10.000000"}]),
                    dict(purchase_order_id=right, store_id=store, lines=[{"sku": "coffee", "quantity": "90.000000"}])]
        if "FROM core.goods_receipts" in sql:
            return []
        raise AssertionError(sql)

    db.query = query
    result = await invoke("three_way_match", stores=[store], requested=invoice)
    assert result["data"]["purchase_order_id"] == right
