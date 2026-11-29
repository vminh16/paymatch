"""Question-job tools through internal-api on real Postgres: truthful statistics and invoice binding (T10d2)."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from core.persistence.db import Database
from core.shared.clock import FixedClock
from core.shared.ids import new_id
from test_internal_api import AGENT_KEY, TENANT_A, FakeGate, _ingest_demo, _make_client

MANAGER_STORE = "sto_01M8890N9Y7RRHWTHDZPHWM785"
OTHER_STORE = "sto_01M88AH796F0YZQY7N8M0G9WEQ"
OWNER = {"role": "owner", "store_ids": []}
MANAGER = {"role": "store_manager", "store_ids": [MANAGER_STORE]}


def _question_session(
    db: Database,
    client: TestClient,
    clock: FixedClock,
    *,
    user: dict[str, Any],
    invoice_id: str | None = None,
) -> dict[str, Any]:
    job_id = new_id("job")
    subject = {
        "conversation_id": new_id("cnv"),
        "message_id": new_id("cmg"),
        "messages": [{"role": "user", "text_trusted": "Câu hỏi"}],
        "user": user,
    }
    if invoice_id:
        subject["invoice_id"] = invoice_id
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO core.jobs (job_id, tenant_id, task_type, subject, status, attempt, created_at, updated_at)
            VALUES (%s, %s, 'question', %s, 'queued', 0, %s, %s)
            """,
            (job_id, TENANT_A, Jsonb(subject), clock.now(), clock.now()),
        )
    agent = {"X-Service-Key": AGENT_KEY}
    claimed = client.post(
        "/internal/jobs:claim",
        json={"worker_id": "w1", "task_types": ["question"]},
        headers=agent,
    )
    assert claimed.json()["job_id"] == job_id
    session = client.post(
        f"/internal/jobs/{job_id}/session",
        json={"worker_id": "w1", "attempt": 1},
        headers=agent,
    )
    assert session.status_code == 200, session.text
    return {**session.json(), "job_id": job_id}


def _bearer(session: dict[str, Any], holder: str) -> dict[str, str]:
    if holder == "supervisor":
        return {"Authorization": f"Bearer {session['supervisor']['capability_token']}"}
    token = next(
        b["capability_token"] for b in session["bots"] if b["bot_id"] == holder
    )
    return {"Authorization": f"Bearer {token}"}


def _invoke(
    client: TestClient,
    session: dict[str, Any],
    holder: str,
    tool_id: str,
    body: dict[str, Any],
) -> dict[str, Any]:
    response = client.post(
        f"/internal/tools/{tool_id}:invoke", json=body, headers=_bearer(session, holder)
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def two_store_invoices(seeded_db: Database, fixed_clock: FixedClock) -> dict[str, Any]:
    own, _ = _ingest_demo(
        seeded_db, "inbox/attachments/1C26TTN_00001425.xml", fixed_clock
    )
    other, _ = _ingest_demo(
        seeded_db, "inbox/attachments/1C26TNX_00000744.xml", fixed_clock
    )
    with seeded_db.connect() as conn:
        for invoice_id, store_id in ((own, MANAGER_STORE), (other, OTHER_STORE)):
            conn.execute(
                "UPDATE core.invoices SET store_id = %s WHERE invoice_id = %s",
                (store_id, invoice_id),
            )
    client, _ = _make_client(seeded_db, fixed_clock)
    return {"client": client, "own": own, "other": other}


# ---- item 5: invoice-bound tools in question jobs ----


@pytest.mark.db
@pytest.mark.parametrize(
    ("bot_id", "tool_id"),
    [
        ("accounts-payable", "three_way_match"),
        ("accounts-payable", "invoices"),
        ("accounts-payable", "goods_receipts"),
        ("procurement", "vendor_contracts"),
        ("procurement", "price_check"),
        ("branch-operations", "utility_baseline"),
        ("treasury", "payment_policy_preview"),
        ("treasury", "payables_ledger"),
    ],
)
def test_invoice_bound_tool_without_invoice_returns_a_tool_error_not_an_empty_finding(
    seeded_db: Database,
    fixed_clock: FixedClock,
    two_store_invoices: dict[str, Any],
    bot_id: str,
    tool_id: str,
) -> None:
    client = two_store_invoices["client"]
    session = _question_session(seeded_db, client, fixed_clock, user=OWNER)
    body: dict[str, Any] = (
        {
            "input": {
                "mappings": [{"line_id": "lin_01M88D3C06B97Y4G0S9W8BVKNG", "sku": "X"}]
            }
        }
        if (tool_id == "price_check")
        else {"input": {}}
    )

    result = _invoke(client, session, bot_id, tool_id, body)

    assert result["error"] is not None
    assert result["error"]["code"] in {"INVALID_INPUT", "NOT_FOUND"}
    assert result["data"] == {}


@pytest.mark.db
def test_question_bot_tool_works_on_the_invoice_core_verified_for_the_call(
    seeded_db: Database, fixed_clock: FixedClock, two_store_invoices: dict[str, Any]
) -> None:
    client, own = two_store_invoices["client"], two_store_invoices["own"]
    session = _question_session(seeded_db, client, fixed_clock, user=MANAGER)

    result = _invoke(
        client,
        session,
        "accounts-payable",
        "three_way_match",
        {"input": {}, "invoice_id": own},
    )

    assert result["error"] is None
    assert result["data"][
        "lines"
    ], "three_way_match must read the lines of the bound invoice"


@pytest.mark.db
def test_question_bot_tool_refuses_an_invoice_of_another_store(
    seeded_db: Database, fixed_clock: FixedClock, two_store_invoices: dict[str, Any]
) -> None:
    client, other = two_store_invoices["client"], two_store_invoices["other"]
    session = _question_session(seeded_db, client, fixed_clock, user=MANAGER)

    result = _invoke(
        client,
        session,
        "accounts-payable",
        "three_way_match",
        {"input": {}, "invoice_id": other},
    )

    assert result["error"] == {
        "code": "NOT_FOUND",
        "detail": "Invoice not found or not visible to this user.",
    }
    assert result["data"] == {}


@pytest.mark.db
def test_investigation_token_cannot_be_redirected_to_another_invoice(
    seeded_db: Database, fixed_clock: FixedClock, two_store_invoices: dict[str, Any]
) -> None:
    client, own = two_store_invoices["client"], two_store_invoices["own"]
    agent = {"X-Service-Key": AGENT_KEY}
    claimed = client.post(
        "/internal/jobs:claim", json={"worker_id": "w1"}, headers=agent
    ).json()
    session = client.post(
        f"/internal/jobs/{claimed['job_id']}/session",
        json={"worker_id": "w1", "attempt": 1},
        headers=agent,
    ).json()
    bound = session["context"]["invoice_id"]
    elsewhere = own if bound != own else two_store_invoices["other"]

    result = _invoke(
        client,
        session,
        "accounts-payable",
        "three_way_match",
        {"input": {}, "invoice_id": elsewhere},
    )

    assert result["error"]["code"] == "NOT_FOUND"


def _set_invoice(db: Database, invoice_id: str, **fields: Any) -> None:
    assignments = ", ".join(f"{name} = %s" for name in fields)
    with db.connect() as conn:
        conn.execute(
            f"UPDATE core.invoices SET {assignments} WHERE invoice_id = %s",
            (*fields.values(), invoice_id),
        )


# ---- item 3: queue_status keeps blocked apart from pending approval ----


@pytest.mark.db
def test_queue_status_reports_blocked_separately_from_pending_approval(
    seeded_db: Database, fixed_clock: FixedClock, two_store_invoices: dict[str, Any]
) -> None:
    client, own, other = (
        two_store_invoices["client"],
        two_store_invoices["own"],
        two_store_invoices["other"],
    )
    _set_invoice(
        seeded_db,
        own,
        status="pending_approval",
        total_vnd=26_500_000,
        due_on="2026-12-03",
    )
    _set_invoice(
        seeded_db, other, status="blocked", total_vnd=7_333_333, due_on="2026-11-27"
    )
    session = _question_session(seeded_db, client, fixed_clock, user=OWNER)

    data = _invoke(client, session, "supervisor", "queue_status", {"input": {}})["data"]

    assert (data["pending_approval_count"], data["pending_approval_total_vnd"]) == (
        1,
        26_500_000,
    )
    assert (data["blocked_count"], data["blocked_total_vnd"]) == (1, 7_333_333)
    assert data["nearest_due_on"] == "2026-12-03"


@pytest.mark.db
def test_queue_status_for_a_store_manager_counts_only_assigned_stores(
    seeded_db: Database, fixed_clock: FixedClock, two_store_invoices: dict[str, Any]
) -> None:
    client, own, other = (
        two_store_invoices["client"],
        two_store_invoices["own"],
        two_store_invoices["other"],
    )
    _set_invoice(seeded_db, own, status="blocked", total_vnd=1_000_000)
    _set_invoice(seeded_db, other, status="pending_approval", total_vnd=9_000_000)
    session = _question_session(seeded_db, client, fixed_clock, user=MANAGER)

    data = _invoke(client, session, "supervisor", "queue_status", {"input": {}})["data"]

    assert (data["pending_approval_count"], data["pending_approval_total_vnd"]) == (
        0,
        0,
    )
    assert (data["blocked_count"], data["blocked_total_vnd"]) == (1, 1_000_000)
    assert data["nearest_due_on"] is None


# ---- item 4: invoice_search by due date, unpaid only, totals for the whole match ----


@pytest.fixture
def due_week(
    seeded_db: Database, fixed_clock: FixedClock, two_store_invoices: dict[str, Any]
) -> dict[str, Any]:
    third, _ = _ingest_demo(
        seeded_db, "inbox/attachments/1C26TTN_00001430.xml", fixed_clock
    )
    fourth, _ = _ingest_demo(
        seeded_db, "inbox/attachments/1C26TDM_00000312.xml", fixed_clock
    )
    own, other = two_store_invoices["own"], two_store_invoices["other"]
    _set_invoice(
        seeded_db,
        own,
        status="pending_approval",
        total_vnd=10_000_000,
        due_on="2026-11-30",
    )
    _set_invoice(
        seeded_db, other, status="approved", total_vnd=2_000_000, due_on="2026-12-06"
    )
    _set_invoice(
        seeded_db,
        third,
        status="pending_approval",
        total_vnd=300_000,
        due_on="2026-12-07",
        store_id=MANAGER_STORE,
    )
    _set_invoice(
        seeded_db,
        fourth,
        status="paid",
        total_vnd=40_000,
        due_on="2026-12-01",
        store_id=MANAGER_STORE,
    )
    return {**two_store_invoices, "third": third, "fourth": fourth}


WEEK = {"due_from": "2026-11-30", "due_to": "2026-12-06", "unpaid_only": True}


@pytest.mark.db
def test_invoice_search_lists_what_must_be_paid_this_week_with_totals_for_the_whole_match(
    seeded_db: Database, fixed_clock: FixedClock, due_week: dict[str, Any]
) -> None:
    client = due_week["client"]
    session = _question_session(seeded_db, client, fixed_clock, user=OWNER)

    data = _invoke(
        client, session, "supervisor", "invoice_search", {"input": {**WEEK, "limit": 1}}
    )["data"]

    assert len(data["items"]) == 1
    assert data["items"][0]["due_on"] in {"2026-11-30", "2026-12-06"}
    assert (data["total_count"], data["total_vnd"]) == (2, 12_000_000)
    assert data["by_status"] == [
        {"status": "approved", "count": 1, "total_vnd": 2_000_000},
        {"status": "pending_approval", "count": 1, "total_vnd": 10_000_000},
    ]


@pytest.mark.db
def test_invoice_search_due_bounds_are_inclusive_dates(
    seeded_db: Database, fixed_clock: FixedClock, due_week: dict[str, Any]
) -> None:
    client = due_week["client"]
    session = _question_session(seeded_db, client, fixed_clock, user=OWNER)

    first_day = _invoke(
        client,
        session,
        "supervisor",
        "invoice_search",
        {"input": {"due_from": "2026-11-30", "due_to": "2026-11-30"}},
    )["data"]
    last_day_on = _invoke(
        client,
        session,
        "supervisor",
        "invoice_search",
        {"input": {"due_from": "2026-12-06", "due_to": "2026-12-06"}},
    )["data"]

    assert [i["invoice_id"] for i in first_day["items"]] == [due_week["own"]]
    assert [i["invoice_id"] for i in last_day_on["items"]] == [due_week["other"]]


@pytest.mark.db
def test_invoice_search_for_a_store_manager_totals_only_assigned_stores(
    seeded_db: Database, fixed_clock: FixedClock, due_week: dict[str, Any]
) -> None:
    client = due_week["client"]
    session = _question_session(seeded_db, client, fixed_clock, user=MANAGER)

    data = _invoke(client, session, "supervisor", "invoice_search", {"input": WEEK})[
        "data"
    ]

    assert [i["invoice_id"] for i in data["items"]] == [due_week["own"]]
    assert (data["total_count"], data["total_vnd"]) == (1, 10_000_000)


@pytest.mark.db
def test_question_session_today_is_the_vietnam_date(
    seeded_db: Database, two_store_invoices: dict[str, Any]
) -> None:
    from datetime import datetime, timezone

    late_utc = FixedClock(
        datetime(2026, 11, 29, 17, 30, tzinfo=timezone.utc)
    )  # 00:30 on 30/11 in Vietnam
    client, _ = _make_client(seeded_db, late_utc)

    session = _question_session(seeded_db, client, late_utc, user=OWNER)

    assert session["context"]["today"] == "2026-11-30"


# ---- item 4: price_trend per vendor and contract base unit ----

COFFEE = "COF-ROB-1KG"
COFFEE_VENDOR = "ven_01M88CGAPGH0KRTMDHYVB4JF3C"  # contract 272633.744444 per kg
OTHER_VENDOR = "ven_01M889PXQCH8DZNQQAHM3HBRH4"


def _price_line(
    db: Database, invoice_id: str, *, vendor_id: str, issued_on: str, unit_price: str
) -> None:
    _set_invoice(db, invoice_id, vendor_id=vendor_id, issued_on=issued_on)
    with db.connect() as conn:
        conn.execute(
            """
            UPDATE core.invoice_lines SET item_code = %s, name = %s, unit = %s, quantity = '1', unit_price = %s,
                   kind = 'goods_service'
            WHERE line_id = (SELECT line_id FROM core.invoice_lines WHERE invoice_id = %s ORDER BY position LIMIT 1)
            """,
            (
                Jsonb({"text": COFFEE}),
                Jsonb({"text": "Cà phê hạt Robusta rang mộc"}),
                Jsonb({"text": "kg"}),
                unit_price,
                invoice_id,
            ),
        )


@pytest.fixture
def coffee_prices(
    seeded_db: Database, fixed_clock: FixedClock, due_week: dict[str, Any]
) -> dict[str, Any]:
    with seeded_db.connect() as conn:
        contract_id = new_id("ctr")
        conn.execute(
            "INSERT INTO core.vendor_contracts (contract_id, vendor_id, tenant_id, status, valid_from) "
            "VALUES (%s, %s, %s, 'active', '2026-01-01')",
            (contract_id, OTHER_VENDOR, TENANT_A),
        )
        conn.execute(
            "INSERT INTO core.contract_items (item_id, contract_id, tenant_id, sku, name, base_unit, pack_spec, pack_qty,"
            " unit_price, vat_rate) VALUES (%s, %s, %s, %s, 'Cà phê', 'kg', 'gói 1kg', '1.000000', '250000', '8%%')",
            (new_id("itm"), contract_id, TENANT_A, COFFEE),
        )
    _price_line(
        seeded_db,
        due_week["own"],
        vendor_id=COFFEE_VENDOR,
        issued_on="2026-10-15",
        unit_price="272633.744444",
    )
    _price_line(
        seeded_db,
        due_week["other"],
        vendor_id=COFFEE_VENDOR,
        issued_on="2026-11-10",
        unit_price="300000",
    )
    _price_line(
        seeded_db,
        due_week["third"],
        vendor_id=OTHER_VENDOR,
        issued_on="2026-11-12",
        unit_price="400000",
    )
    _set_invoice(seeded_db, due_week["third"], store_id=OTHER_STORE)
    return due_week


def _series(data: dict[str, Any], vendor_id: str) -> dict[str, Any]:
    return next(s for s in data["series"] if s["vendor_id"] == vendor_id)


@pytest.mark.db
def test_price_trend_compares_monthly_unit_price_per_vendor_against_its_contract(
    seeded_db: Database, fixed_clock: FixedClock, coffee_prices: dict[str, Any]
) -> None:
    client = coffee_prices["client"]
    session = _question_session(seeded_db, client, fixed_clock, user=OWNER)

    data = _invoke(
        client, session, "supervisor", "price_trend", {"input": {"sku": COFFEE}}
    )["data"]

    assert (data["from_month"], data["to_month"]) == ("2026-06", "2026-11")
    assert data["from"] == "2026-06-01"
    assert data["comparable_count"] == 1
    coffee = _series(data, COFFEE_VENDOR)
    assert coffee["contract_unit_price"] == "272633.744444"
    assert [
        (p["month"], p["line_count"], p["avg_unit_price"], p["delta_vs_contract_pct"])
        for p in coffee["points"]
    ] == [
        ("2026-10", 1, "272633.744444", "0.000000"),
        ("2026-11", 1, "300000.000000", "10.037736"),
    ]
    assert (coffee["previous_month"], coffee["latest_month"]) == ("2026-10", "2026-11")
    assert (coffee["change_vs_previous_pct"], coffee["latest_vs_contract_pct"]) == (
        "10.037736",
        "10.037736",
    )
    assert (coffee["went_up"], coffee["above_contract"]) == (True, True)
    other = _series(data, OTHER_VENDOR)
    assert [p["avg_unit_price"] for p in other["points"]] == ["400000.000000"]
    assert (
        other["previous_month"],
        other["change_vs_previous_pct"],
        other["went_up"],
    ) == (None, None, False)
    assert (other["latest_vs_contract_pct"], other["above_contract"]) == (
        "60.000000",
        True,
    )


@pytest.mark.db
def test_price_trend_without_sku_lists_only_items_that_went_up_or_sit_above_contract(
    seeded_db: Database, fixed_clock: FixedClock, coffee_prices: dict[str, Any]
) -> None:
    client = coffee_prices["client"]
    session = _question_session(seeded_db, client, fixed_clock, user=OWNER)

    data = _invoke(client, session, "supervisor", "price_trend", {"input": {}})["data"]

    assert {(s["sku"], s["vendor_id"]) for s in data["series"]} == {
        (COFFEE, COFFEE_VENDOR),
        (COFFEE, OTHER_VENDOR),
    }
    assert (
        data["with_history_count"] == 3
    )  # the SUG-LIQ-25KG line of 1C26TDM_00000312 has history but did not rise
    assert data["series_count"] > 3


@pytest.mark.db
def test_price_trend_with_no_history_says_so_instead_of_a_trend(
    seeded_db: Database, fixed_clock: FixedClock, two_store_invoices: dict[str, Any]
) -> None:
    client = two_store_invoices["client"]
    session = _question_session(seeded_db, client, fixed_clock, user=OWNER)

    data = _invoke(
        client, session, "supervisor", "price_trend", {"input": {"sku": "COF-ARA-1KG"}}
    )["data"]

    [cups] = data["series"]
    assert (cups["has_history"], cups["points"], cups["latest_month"]) == (
        False,
        [],
        None,
    )
    assert (
        cups["went_up"],
        cups["above_contract"],
        cups["latest_vs_contract_pct"],
    ) == (False, False, None)
    assert data["comparable_count"] == 0
    assert "Chưa đủ lịch sử" in data["comparison_note"]
    assert data["with_history_count"] == 0


@pytest.mark.db
def test_price_trend_for_a_store_manager_reads_only_assigned_store_lines(
    seeded_db: Database, fixed_clock: FixedClock, coffee_prices: dict[str, Any]
) -> None:
    client = coffee_prices["client"]
    session = _question_session(seeded_db, client, fixed_clock, user=MANAGER)

    data = _invoke(
        client, session, "supervisor", "price_trend", {"input": {"sku": COFFEE}}
    )["data"]

    assert [p["month"] for p in _series(data, COFFEE_VENDOR)["points"]] == ["2026-10"]
    assert _series(data, OTHER_VENDOR)["has_history"] is False


# ---- item 8: the remaining daily auto-pay limit is a code-computed, citable fact ----


class _BusyGate(FakeGate):
    def __init__(self, used: int, reserved: int, limit: int) -> None:
        self.budget = {
            "auto_pay_used_vnd": used,
            "auto_pay_reserved_vnd": reserved,
            "auto_pay_limit_vnd": limit,
        }

    def get_daily_budget(self, *, tenant_id: str, date_str: str) -> dict[str, Any]:
        return {"date": date_str, **self.budget, "total_paid_vnd": 18_015_088}


@pytest.mark.db
@pytest.mark.parametrize(
    ("used", "reserved", "remaining"),
    [(12_000_000, 3_000_000, 35_000_000), (48_000_000, 5_000_000, 0)],
)
def test_spending_limits_gives_the_remaining_daily_limit_and_treasury_can_report_it(
    seeded_db: Database,
    fixed_clock: FixedClock,
    used: int,
    reserved: int,
    remaining: int,
) -> None:
    client, _ = _make_client(
        seeded_db, fixed_clock, gate=_BusyGate(used, reserved, 50_000_000)
    )
    session = _question_session(seeded_db, client, fixed_clock, user=OWNER)

    result = _invoke(client, session, "treasury", "spending_limits", {"input": {}})
    answer = client.post(
        f"/internal/jobs/{session['job_id']}/bot-answers",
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
        headers=_bearer(session, "treasury"),
    )

    assert result["data"]["daily_budget"]["auto_pay_remaining_vnd"] == remaining
    assert answer.status_code == 201, answer.text
    assert answer.json()["facts"] == [
        {
            "key": "auto_pay_remaining_vnd",
            "value": remaining,
            "tool_call_id": result["evidence_ref"],
            "verified": True,
        }
    ]


@pytest.mark.db
def test_payment_history_and_summary_agree_on_both_paid_sources_and_vietnam_dates(
    seeded_db: Database, fixed_clock: FixedClock, two_store_invoices: dict[str, Any]
) -> None:
    class PaidGate(FakeGate):
        def list_settled_payments(self, *, tenant_id: str) -> list[dict[str, Any]]:
            assert tenant_id == TENANT_A
            return [
                dict(
                    payment_id=new_id("led"),
                    payment_intent_id=new_id("pi"),
                    invoice_id=two_store_invoices["own"],
                    amount_vnd=100,
                    channel="bank_transfer",
                    settled_at="2026-11-29T17:00:00Z",
                )
            ]

    own, other = two_store_invoices["own"], two_store_invoices["other"]
    with seeded_db.connect() as conn:
        vendor = conn.execute(
            "SELECT vendor_id FROM core.invoices WHERE invoice_id = %s", (own,)
        ).fetchone()["vendor_id"]
        conn.execute("DELETE FROM core.payables WHERE tenant_id = %s", (TENANT_A,))
        for invoice_id, amount in [(own, 100), (new_id("inv"), 200)]:
            conn.execute(
                """INSERT INTO core.payables(invoice_id,tenant_id,vendor_id,symbol,number,amount_vnd,status,paid_at)
                VALUES (%s,%s,%s,'1C26ABC','00001',%s,'paid','2026-11-30T00:00:00+07:00')""",
                (invoice_id, TENANT_A, vendor, amount),
            )
        conn.execute(
            "UPDATE core.invoices SET status = 'rejected', total_vnd = 999999 WHERE invoice_id = %s",
            (other,),
        )
    client, _ = _make_client(seeded_db, fixed_clock, gate=PaidGate())
    session = _question_session(seeded_db, client, fixed_clock, user=OWNER)
    bounds = {"from": "2026-11-30", "to": "2026-11-30"}
    history = _invoke(
        client, session, "supervisor", "payment_history", {"input": bounds}
    )["data"]
    summary = _invoke(
        client,
        session,
        "supervisor",
        "spending_summary",
        {"input": dict(bounds, group_by="month")},
    )["data"]
    assert history["from"] == summary["from"] == "2026-11-30"
    assert history["to"] == summary["to"] == "2026-11-30"
    assert history["total_vnd"] == summary["total_vnd"] == 300
    assert history["invoice_count"] == summary["invoice_count"] == 2
    assert (
        summary["gate_total_vnd"] == 100 and summary["prior_payables_total_vnd"] == 200
    )
    manager = _question_session(seeded_db, client, fixed_clock, user=MANAGER)
    scoped = _invoke(
        client, manager, "supervisor", "payment_history", {"input": bounds}
    )["data"]
    assert scoped["total_vnd"] == 100 and "công nợ" in scoped["scope_note"]
    yesterday = _invoke(
        client,
        session,
        "supervisor",
        "payment_history",
        {"input": {"from": "2026-11-29", "to": "2026-11-29"}},
    )["data"]
    assert yesterday["total_vnd"] == 0


@pytest.mark.db
def test_goods_invoice_cannot_supply_utility_usage(
    seeded_db: Database, fixed_clock: FixedClock, two_store_invoices: dict[str, Any]
) -> None:
    client = two_store_invoices["client"]
    session = _question_session(seeded_db, client, fixed_clock, user=OWNER)
    result = _invoke(client, session, "branch-operations", "utility_baseline",
                     {"invoice_id": two_store_invoices["own"], "input": {}})
    assert result["data"] == {} and result["error"]["code"] == "INVALID_INPUT"


@pytest.mark.db
def test_empty_due_period_names_the_next_unpaid_invoice_in_store_scope(
    seeded_db: Database, fixed_clock: FixedClock, due_week: dict[str, Any]
) -> None:
    client = due_week["client"]
    session = _question_session(seeded_db, client, fixed_clock, user=MANAGER)
    data = _invoke(client, session, "supervisor", "invoice_search", {"input": {
        "due_from": "2026-12-02", "due_to": "2026-12-06", "unpaid_only": True,
    }})["data"]
    assert data["total_count"] == 0
    assert "Không có hóa đơn chưa thanh toán đến hạn trong kỳ" in data["summary"]
    assert data["next_due_invoice"]["invoice_id"] == due_week["third"]
    assert data["next_due_invoice"]["total_vnd"] == 300000
    assert data["next_due_invoice"]["due_on"] == "2026-12-07"


@pytest.mark.db
def test_utility_current_month_counts_include_stores_without_readings(
    seeded_db: Database, fixed_clock: FixedClock, two_store_invoices: dict[str, Any]
) -> None:
    client = two_store_invoices["client"]
    session = _question_session(seeded_db, client, fixed_clock, user=MANAGER)
    data = _invoke(client, session, "supervisor", "utility_summary", {"input": {"months": 1}})["data"]
    with seeded_db.connect() as conn:
        with conn.transaction():
            conn.execute("DELETE FROM core.utility_readings WHERE tenant_id = %s AND store_id = %s", (TENANT_A, MANAGER_STORE))
    empty = _invoke(client, session, "supervisor", "utility_summary", {"input": {"months": 1}})["data"]
    assert empty["stores_with_current_data_count"] == 0
    assert empty["stores_without_current_data_count"] == 1
    assert empty["readings_with_current_data_count"] == 0
    assert empty["compared_readings_count"] == empty["not_comparable_readings_count"] == 0
    assert data["current_month"] == empty["current_month"]
