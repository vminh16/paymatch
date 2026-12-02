"""Conversations end to end over HTTP: merchant-api asks, a worker answers through internal-api (real Postgres)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from paymatch_contracts import Job
from paymatch_contracts import internal as internal_models
from paymatch_contracts import merchant as merchant_models
from psycopg.types.json import Jsonb

from core.entrypoints.merchant_api import create_merchant_app
from core.persistence.db import Database
from core.persistence.seeder import load_core_seed
from core.shared.config import CoreSettings
from core.shared.ids import new_id
from core.shared.jwt_tokens import StaticJwksVerifier
from conftest import ACCOUNTANT_A, DEMO_SEED_DIR, OWNER_A, TENANT_A
from test_internal_api import AGENT_KEY, _ingest_demo, _make_client
from test_merchant_api import FakeIdentityProvider, StubGate, StubSim

MANAGER_A = "usr_01M88BVWTZ09DV2B3NQ42AG038"
MANAGER_STORE = "sto_01M8890N9Y7RRHWTHDZPHWM785"
OTHER_STORE = "sto_01M88AH796F0YZQY7N8M0G9WEQ"
AGENT = {"X-Service-Key": AGENT_KEY}


@pytest.fixture
def chat(seeded_db, merchant_db, fixed_clock, request):
    identity = FakeIdentityProvider()
    merchant = TestClient(create_merchant_app(
        CoreSettings(database_url=merchant_db.dsn, question_context_enabled=getattr(request, "param", False)),
        db=merchant_db, sim_world=StubSim(),
        gate_client=StubGate(db=seeded_db), jwks_verifier=StaticJwksVerifier(identity.jwks()), clock=fixed_clock,
    ))
    internal, _ = _make_client(seeded_db, fixed_clock)
    headers = {}
    for role, user_id in (("owner", OWNER_A), ("accountant", ACCOUNTANT_A), ("store_manager", MANAGER_A)):
        session = merchant.post("/m/auth/session", json={"momo_token": identity.issue_momo_token(user_id, TENANT_A)})
        assert session.status_code == 200, session.text
        headers[role] = {"Authorization": f"Bearer {session.json()['session_jwt']}"}
    own_invoice, _ = _ingest_demo(seeded_db, "inbox/attachments/1C26TTN_00001425.xml", fixed_clock)
    other_invoice, _ = _ingest_demo(seeded_db, "inbox/attachments/1C26TNX_00000744.xml", fixed_clock)
    with seeded_db.connect() as conn:
        for invoice_id, store_id in ((own_invoice, MANAGER_STORE), (other_invoice, OTHER_STORE)):
            conn.execute("UPDATE core.invoices SET store_id = %s WHERE invoice_id = %s", (store_id, invoice_id))
        vendor_id = conn.execute(
            "SELECT vendor_id FROM core.vendors WHERE tenant_id = %s LIMIT 1", (TENANT_A,)
        ).fetchone()["vendor_id"]
    return {
        "m": merchant, "i": internal, "h": headers, "db": seeded_db,
        "own_invoice": own_invoice, "other_invoice": other_invoice, "vendor_id": vendor_id,
    }


def _post(chat, path, body, role, key=None):
    return chat["m"].post(path, json=body, headers={**chat["h"][role], "Idempotency-Key": key or new_id("req")})


def _open(chat, role, body=None):
    response = _post(chat, "/m/conversations", body or {}, role)
    assert response.status_code == 201, response.text
    return response.json()["conversation_id"]


def _ask(chat, role, conversation_id, text, key=None):
    response = _post(chat, f"/m/conversations/{conversation_id}/messages", {"text": text}, role, key)
    assert response.status_code == 202, response.text
    return response.json()


def _claim(chat):
    claimed = chat["i"].post("/internal/jobs:claim", json={"worker_id": "w1", "task_types": ["question"]}, headers=AGENT)
    assert claimed.status_code == 200, claimed.text
    internal_models.ClaimedJobResponse.model_validate(claimed.json())
    return claimed.json()


def _session(chat, job_id, attempt=1):
    response = chat["i"].post(f"/internal/jobs/{job_id}/session", json={"worker_id": "w1", "attempt": attempt}, headers=AGENT)
    assert response.status_code == 200, response.text
    return response.json()


def _tool_call(chat, job_id, output, *, attempt=1):
    tool_call_id = new_id("tcl")
    with chat["db"].connect() as conn:
        conn.execute(
            """
            INSERT INTO core.tool_calls (tool_call_id, tenant_id, job_id, attempt, bot_id, tool_id, input, output, provenance)
            VALUES (%s, %s, %s, %s, 'supervisor', 'spending_summary', '{}'::jsonb, %s, 'trusted')
            """,
            (tool_call_id, TENANT_A, job_id, attempt, Jsonb(output)),
        )
    return tool_call_id


def _complete(chat, job_id, answer, attempt=1):
    return chat["i"].post(
        f"/internal/jobs/{job_id}:complete",
        json={"worker_id": "w1", "attempt": attempt, "result": {"answer": answer}}, headers=AGENT,
    )


def _detail(chat, role, conversation_id):
    response = chat["m"].get(f"/m/conversations/{conversation_id}", headers=chat["h"][role])
    assert response.status_code == 200, response.text
    return merchant_models.ConversationDetail.model_validate(response.json())


def _invoke(chat, session, tool_id, inputs):
    token = session["supervisor"]["capability_token"]
    return chat["i"].post(
        f"/internal/tools/{tool_id}:invoke",
        json={"input": inputs}, headers={"Authorization": f"Bearer {token}"},
    )


@pytest.mark.db
@pytest.mark.parametrize("chat", [True], indirect=True)
def test_follow_up_reloads_and_rechecks_scope_and_tool_evidence(chat):
    role = "store_manager"
    conversation = _open(chat, role)
    first = _ask(chat, role, conversation, "Tra hóa đơn của quán tôi")
    _claim(chat)
    session = _session(chat, first["job_id"])
    assert session["context"]["resolution"] == "as_is"
    result = _invoke(chat, session, "invoice_search", {})
    assert result.status_code == 200 and result.json()["error"] is None, result.text
    search = result.json()
    assert [item["invoice_id"] for item in search["data"]["items"]] == [chat["own_invoice"]]
    assert _complete(chat, first["job_id"], {
        "text": "Đã tìm thấy hóa đơn.",
        "citations": [{"tool_call_id": search["evidence_ref"], "values": [chat["own_invoice"]]}],
        "proposed_actions": [],
    }).status_code == 200
    assert _detail(chat, role, conversation).messages[-1].citations
    next_turn = _ask(chat, role, conversation, "Vậy hóa đơn đó còn thiếu gì?")
    _claim(chat)
    session = _session(chat, next_turn["job_id"])
    context = internal_models.QuestionSessionContext.model_validate(session["context"])
    assert context.resolution == "resolved" and context.invoice_id == chat["own_invoice"]
    assert context.messages[-2].turn_refs[0].id == chat["own_invoice"]
    result = _invoke(chat, session, "invoice_explain", {"invoice_id": chat["own_invoice"]})
    assert result.status_code == 200 and result.json()["error"] is None, result.text
    assert result.json()["evidence_ref"] != search["evidence_ref"]
    assert _invoke(chat, session, "invoice_explain", {"invoice_id": chat["other_invoice"]}).json()["error"]["code"] == "NOT_FOUND"

    with chat["db"].connect() as conn:
        conn.execute("UPDATE core.users SET store_ids = %s WHERE user_id = %s", ([OTHER_STORE], MANAGER_A))
    stale = _invoke(chat, session, "invoice_explain", {"invoice_id": chat["own_invoice"]})
    assert stale.status_code == 403
    assert _session(chat, next_turn["job_id"])["context"]["resolution"] == "needs_clarification"
    completed = _complete(chat, next_turn["job_id"], {
        "text": "Không được phát dữ liệu này.",
        "citations": [{"tool_call_id": result.json()["evidence_ref"], "values": [chat["own_invoice"]]}],
        "proposed_actions": [],
    })
    assert completed.status_code == 200, completed.text
    messages = _detail(chat, role, conversation).messages
    assert not messages[1].citations and not messages[-1].citations
    assert "Không được phát" not in messages[-1].text
    assert chat["m"].get(f"/m/jobs/{next_turn['job_id']}/events", headers=chat["h"][role]).status_code == 404


@pytest.mark.db
def test_conversations_are_private_and_context_is_validated(chat):
    m, h = chat["m"], chat["h"]
    own = _post(chat, "/m/conversations", {"title": "Chi tháng 11", "context": {"invoice_id": chat["own_invoice"]}},
                "store_manager")
    assert own.status_code == 201, own.text
    conversation = merchant_models.Conversation.model_validate(own.json())
    assert (conversation.user_id, conversation.status) == (MANAGER_A, "open")

    other_store = _post(chat, "/m/conversations", {"context": {"invoice_id": chat["other_invoice"]}}, "store_manager")
    assert other_store.status_code == 400
    assert other_store.json()["errors"][0]["field"] == "context.invoice_id"
    assert _post(chat, "/m/conversations", {"context": {"invoice_id": chat["other_invoice"]}}, "owner").status_code == 201
    for bot_id in ("no-such-bot", "chief-accountant"):
        bad_bot = _post(chat, "/m/conversations", {"context": {"bot_id": bot_id}}, "accountant")
        assert bad_bot.status_code == 400
        assert bad_bot.json()["errors"][0]["field"] == "context.bot_id"
    assert _post(chat, "/m/conversations", {"context": {"bot_id": "treasury"}}, "accountant").status_code == 201
    assert m.post("/m/conversations", json={}, headers=h["owner"]).status_code == 400  # Idempotency-Key required

    path = f"/m/conversations/{conversation.conversation_id}"
    assert m.get(path, headers=h["accountant"]).status_code == 404
    assert _post(chat, f"{path}/messages", {"text": "Hỏi"}, "owner").status_code == 404
    assert _post(chat, f"{path}:archive", {}, "owner").status_code == 404
    listed = m.get("/m/conversations", headers=h["accountant"]).json()
    assert {c["user_id"] for c in listed["items"]} == {ACCOUNTANT_A}
    assert len(listed["items"]) == 1

    for text in ("", "x" * 2001):
        assert _post(chat, f"{path}/messages", {"text": text}, "store_manager").status_code == 400
    assert _post(chat, f"{path}/messages", {"text": "x" * 2000}, "store_manager").status_code == 202

    archived = _post(chat, f"{path}:archive", {}, "store_manager")
    assert archived.status_code == 200 and archived.json()["status"] == "archived"


@pytest.mark.db
def test_message_idempotency_pending_guard_and_history_reach_the_session(chat):
    key = "same-create"
    first = _post(chat, "/m/conversations", {"title": "A"}, "owner", key)
    assert _post(chat, "/m/conversations", {"title": "A"}, "owner", key).json() == first.json()
    assert _post(chat, "/m/conversations", {"title": "A"}, "accountant", key).status_code == 409
    conversation_id = first.json()["conversation_id"]

    asked = _ask(chat, "owner", conversation_id, "Tháng này chi bao nhiêu?", key="ask-1")
    assert _ask(chat, "owner", conversation_id, "Tháng này chi bao nhiêu?", key="ask-1") == asked
    reused = _post(chat, f"/m/conversations/{conversation_id}/messages", {"text": "khác"}, "owner", "ask-1")
    assert reused.status_code == 409 and reused.json()["code"] == "IDEMPOTENCY_KEY_REUSED"
    pending = _post(chat, f"/m/conversations/{conversation_id}/messages", {"text": "Câu hai"}, "owner")
    assert pending.status_code == 409 and pending.json()["code"] == "INVALID_STATE"
    with chat["db"].connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM core.jobs WHERE task_type = 'question'").fetchone()["n"] == 1

    claimed = _claim(chat)
    assert claimed["job_id"] == asked["job_id"]
    assert claimed["subject"] == {"conversation_id": conversation_id, "message_id": asked["reply_message_id"]}
    context = _session(chat, asked["job_id"])["context"]
    assert context["messages"] == [{"role": "user", "text_trusted": "Tháng này chi bao nhiêu?"}]
    assert context["user"]["role"] == "owner"

    tool_call_id = _tool_call(chat, asked["job_id"], {"total_vnd": 125400000})
    done = _complete(chat, asked["job_id"], {
        "text": "Đã chi 125.400.000đ.", "citations": [{"tool_call_id": tool_call_id, "values": ["125400000"]}],
        "proposed_actions": [],
    })
    assert done.status_code == 200, done.text

    second = _ask(chat, "owner", conversation_id, "So với tháng trước?")
    assert _claim(chat)["job_id"] == second["job_id"]
    assert _session(chat, second["job_id"])["context"]["messages"] == [
        {"role": "user", "text_trusted": "Tháng này chi bao nhiêu?"},
        {"role": "assistant", "message_id": asked["reply_message_id"],
         "citations": [{"tool_call_id": tool_call_id, "values": ["125400000"]}]},
        {"role": "user", "text_trusted": "So với tháng trước?"},
    ]
    # The fixed clock gives every message the same timestamp; turns still come back in order.
    messages = _detail(chat, "owner", conversation_id).messages
    assert [(msg.role, msg.status) for msg in messages] == [
        ("user", None), ("assistant", "completed"), ("user", None), ("assistant", "pending"),
    ]


@pytest.mark.db
def test_session_carries_today_and_the_conversation_invoice_while_the_asker_can_see_it(chat):
    conversation_id = _open(chat, "store_manager", {"context": {"invoice_id": chat["own_invoice"]}})
    asked = _ask(chat, "store_manager", conversation_id, "Vì sao hóa đơn này vàng?")
    claimed = _claim(chat)
    assert claimed["subject"] == {"conversation_id": conversation_id, "message_id": asked["reply_message_id"]}
    context = _session(chat, asked["job_id"])["context"]
    internal_models.QuestionSessionContext.model_validate(context)
    assert (context["today"], context["invoice_id"]) == ("2026-11-26", chat["own_invoice"])
    _complete(chat, asked["job_id"], {"text": "Xong.", "citations": [], "proposed_actions": []})

    # The store is reassigned after the conversation opened: the next turn no longer names the invoice.
    with chat["db"].connect() as conn:
        conn.execute("UPDATE core.invoices SET store_id = %s WHERE invoice_id = %s", (OTHER_STORE, chat["own_invoice"]))
    second = _ask(chat, "store_manager", conversation_id, "Còn hóa đơn đó?")
    _claim(chat)
    assert "invoice_id" not in _session(chat, second["job_id"])["context"]


@pytest.mark.db
def test_completion_removes_untraced_numbers_and_filters_actions_for_the_asker(chat):
    m, h = chat["m"], chat["h"]
    conversation_id = _open(chat, "store_manager")
    asked = _ask(chat, "store_manager", conversation_id, "Quán tôi còn bao nhiêu hóa đơn chờ?")
    _claim(chat)
    session = _session(chat, asked["job_id"])
    assert session["context"]["user"] == {"role": "store_manager", "store_ids": [MANAGER_STORE]}

    delta = chat["i"].post(f"/internal/jobs/{asked['job_id']}/progress", json={
        "worker_id": "w1", "attempt": 1,
        "events": [{"type": "answer.delta", "text_delta": "Còn 3 hóa đơn", "at": "2026-11-26T09:00:01+07:00"}],
    }, headers=AGENT)
    assert delta.status_code == 204
    job_path = f"/m/jobs/{asked['job_id']}"
    for role in ("owner", "accountant"):
        assert m.get(job_path, headers=h[role]).status_code == 404
        assert m.get(f"{job_path}/events", headers=h[role]).status_code == 404

    tool_call_id = _tool_call(chat, asked["job_id"], {"pending_count": 3, "total_vnd": 26500000})
    stale_attempt = _tool_call(chat, asked["job_id"], {"pending_count": 7}, attempt=2)
    answer = {
        "text": "Còn 3 hóa đơn chờ, tổng 26.500.000đ, hạn trong 5 ngày; tuần trước 7 hóa đơn.",
        "citations": [{"tool_call_id": tool_call_id, "values": ["3", "26500000"]},
                      {"tool_call_id": stale_attempt, "values": ["7"]}],
        "tables": [{"title": "Hóa đơn chờ", "columns": ["Số", "Tổng"], "rows": [[3, 26500000], [4, "9.000"]],
                    "tool_call_id": tool_call_id},
                   {"title": None, "columns": ["x"], "rows": [[7]], "tool_call_id": stale_attempt}],
        "proposed_actions": [
            {"kind": "open_invoice", "target_ids": [chat["own_invoice"]], "label": "BẤM VÀO ĐÂY"},
            {"kind": "open_invoice", "target_ids": [chat["other_invoice"]], "label": "x"},
            {"kind": "open_invoice", "target_ids": [new_id("inv")], "label": "x"},
            {"kind": "open_vendor", "target_ids": [chat["vendor_id"]], "label": "x"},
            {"kind": "open_approval_queue", "target_ids": [], "label": "x"},
        ],
    }
    done = _complete(chat, asked["job_id"], answer)
    assert done.status_code == 200, done.text
    assert done.json()["unverified_values"] == ["5", "7", "4", "9.000"]

    reply = _detail(chat, "store_manager", conversation_id).messages[-1]
    assert reply.status == "completed"
    assert reply.text == "Còn 3 hóa đơn chờ, tổng 26.500.000đ, hạn trong [?] ngày; tuần trước [?] hóa đơn."
    assert [c.model_dump() for c in reply.citations] == [{"tool_call_id": tool_call_id, "values": ["3", "26500000"], "source": {"label": "Theo thống kê chi tiêu", "open": None}}]
    assert [t.model_dump() for t in reply.tables] == [
        {"title": "Hóa đơn chờ", "columns": ["Số", "Tổng"], "rows": [[3, 26500000], ["[?]", "[?]"]],
         "tool_call_id": tool_call_id},
    ]
    assert [a.model_dump(mode="json") for a in reply.proposed_actions] == [
        {"kind": "open_invoice", "target_ids": [chat["own_invoice"]], "label": "Mở hóa đơn"},
    ]

    job = m.get(job_path, headers=h["store_manager"])
    assert job.status_code == 200, job.text
    assert Job.model_validate(job.json()).status == "completed"
    assert job.json()["subject"] == {"conversation_id": conversation_id, "message_id": asked["reply_message_id"]}
    stream = m.get(f"{job_path}/events", headers=h["store_manager"])
    assert "event: answer.delta" in stream.text and "event: job.completed" in stream.text
    with chat["db"].connect() as conn:
        event = conn.execute("SELECT data FROM core.outbox WHERE type = 'message.completed'").fetchone()
    assert event["data"] == {"conversation_id": conversation_id, "message_id": asked["reply_message_id"],
                             "job_id": asked["job_id"], "status": "completed"}


@pytest.mark.db
def test_exhausted_question_job_fails_the_reply_instead_of_leaving_it_pending(chat):
    conversation_id = _open(chat, "accountant")
    asked = _ask(chat, "accountant", conversation_id, "Số dư ví?")
    for attempt, will_retry in ((1, True), (2, False)):
        assert _claim(chat)["attempt"] == attempt
        failed = chat["i"].post(f"/internal/jobs/{asked['job_id']}:fail", json={
            "worker_id": "w1", "attempt": attempt, "error_code": "LLM_DOWN", "detail": "timeout",
        }, headers=AGENT)
        assert failed.json() == {"will_retry": will_retry}

    reply = _detail(chat, "accountant", conversation_id).messages[-1]
    assert (reply.status, reply.text) == ("failed", "Chưa trả lời được.")
    assert chat["m"].get(f"/m/jobs/{asked['job_id']}", headers=chat["h"]["accountant"]).json()["status"] == "failed"
    assert "event: job.completed" in chat["m"].get(f"/m/jobs/{asked['job_id']}/events", headers=chat["h"]["accountant"]).text
    with chat["db"].connect() as conn:
        event = conn.execute("SELECT data FROM core.outbox WHERE type = 'message.completed'").fetchone()
    assert event["data"]["status"] == "failed"
    # The conversation takes the next question once the failed reply is settled.
    assert _post(chat, f"/m/conversations/{conversation_id}/messages", {"text": "Thử lại"}, "accountant").status_code == 202


@pytest.mark.db
def test_demo_reset_clears_conversations(chat, demo_reset_db: Database):
    _ask(chat, "owner", _open(chat, "owner"), "Câu hỏi")
    with demo_reset_db.connect() as conn:
        load_core_seed(conn, seed_dir=DEMO_SEED_DIR, reset=True)
    with chat["db"].connect() as conn:
        counts = conn.execute(
            "SELECT (SELECT count(*) FROM core.conversations) AS c, (SELECT count(*) FROM core.conversation_messages) AS m"
        ).fetchone()
    assert (counts["c"], counts["m"]) == (0, 0)


@pytest.mark.db
def test_order_conversation_visibility_persistence_and_subject(chat):
    with chat['db'].connect() as conn:
        order = conn.execute(
            'SELECT p.purchase_order_id FROM core.purchase_orders p JOIN core.invoices i '
            'ON i.tenant_id = p.tenant_id AND i.vendor_id = p.vendor_id '
            'WHERE p.tenant_id = %s AND i.invoice_id = %s LIMIT 1',
            (TENANT_A, chat['own_invoice']),
        ).fetchone()['purchase_order_id']
        conn.execute('UPDATE core.purchase_orders SET store_id = %s WHERE tenant_id = %s AND purchase_order_id = %s', (MANAGER_STORE, TENANT_A, order))
        conn.execute('UPDATE core.invoices SET purchase_order_id = %s WHERE tenant_id = %s AND invoice_id = %s', (order, TENANT_A, chat['own_invoice']))
    context = {'purchase_order_id': order, 'bot_id': 'accounts-payable'}
    cid = _open(chat, 'store_manager', {'context': context})
    assert _detail(chat, 'store_manager', cid).context.model_dump(exclude_none=True) == context
    both = _post(chat, '/m/conversations', {'context': {**context, 'invoice_id': chat['own_invoice']}}, 'store_manager')
    assert both.status_code == 400 and both.json()['errors'][0]['field'] == 'context.purchase_order_id'
    asked = _ask(chat, 'store_manager', cid, 'tình trạng đơn này thế nào')
    claimed = _claim(chat)
    assert claimed['subject'] == {'conversation_id': cid, 'message_id': asked['reply_message_id']}
    session = _session(chat, asked['job_id'])
    assert session['context']['purchase_order_id'] == order
    assert [bot['bot_id'] for bot in session['bots']] == ['accounts-payable']
    assert {'purchase_orders', 'goods_receipts', 'payables_ledger'} <= {tool['tool_id'] for tool in session['supervisor']['tools']}
    token = session['bots'][0]['capability_token']
    for tool in ('purchase_orders', 'goods_receipts', 'payables_ledger', 'invoices'):
        result = chat['i'].post(f'/internal/tools/{tool}:invoke', json={'input': {'purchase_order_id': order}}, headers={'Authorization': f'Bearer {token}'})
        assert result.status_code == 200 and result.json()['error'] is None, result.text
        if tool == 'purchase_orders':
            assert result.json()['data']['purchase_orders'][0]['purchase_order_id'] == order
        if tool == 'invoices':
            assert chat['own_invoice'] in {i['invoice_id'] for i in result.json()['data']['invoices']}
        if tool == 'payables_ledger':
            assert chat['own_invoice'] in {i['invoice_id'] for i in result.json()['data']['entries']}
    with chat['db'].connect() as conn:
        conn.execute('UPDATE core.purchase_orders SET store_id = %s WHERE tenant_id = %s AND purchase_order_id = %s', (OTHER_STORE, TENANT_A, order))
    denied = _post(chat, '/m/conversations', {'context': context}, 'store_manager')
    assert denied.status_code == 400 and denied.json()['errors'][0]['field'] == 'context.purchase_order_id'
    assert _post(chat, '/m/conversations', {'context': context}, 'owner').status_code == 201
    assert 'purchase_order_id' not in _session(chat, asked['job_id'])['context']
    revoked = chat['i'].post('/internal/tools/purchase_orders:invoke', json={'input': {'purchase_order_id': order}}, headers={'Authorization': f'Bearer {token}'})
    assert revoked.json()['error']['code'] == 'NOT_FOUND'
