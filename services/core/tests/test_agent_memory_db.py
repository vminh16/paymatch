from datetime import timedelta

import pytest
from paymatch_contracts import BotMemoryReference
from paymatch_contracts.merchant import MemoryProposalListResponse

from core.shared.ids import new_id

from conftest import OWNER_A, TENANT_A
from test_bot_memory_db import _auth_header, _build_client, _seed_ids
from test_conversations_http import MANAGER_A, MANAGER_STORE, _ask, _claim, _complete, _open, _session
from test_internal_api import AGENT_KEY, _ingest_demo, _make_client


AGENT = {"X-Service-Key": AGENT_KEY}
EXAMPLE_NOTE = "Đối chiếu thêm phiếu giao bù vào cuối tuần."


def _bot_token(session, bot_id="procurement"):
    return next(b["capability_token"] for b in session["bots"] if b["bot_id"] == bot_id)


def _invoke(client, token, tool, inputs):
    reply = client.post(f"/internal/tools/{tool}:invoke", json={"input": inputs}, headers={"Authorization": f"Bearer {token}"})
    assert reply.status_code == 200, reply.text
    return reply.json()


def _memory_headers(auth):
    return {**auth, "Idempotency-Key": new_id("req")}


@pytest.mark.db
def test_read_memory_is_scoped_and_untrusted(seeded_db, merchant_db, fixed_clock):
    merchant, identity = _build_client(merchant_db, clock=fixed_clock, memory_agent_enabled=True)
    internal, _ = _make_client(seeded_db, fixed_clock, memory_agent_enabled=True)
    roles = {
        "owner": _auth_header(merchant, identity, OWNER_A, TENANT_A),
        "store_manager": _auth_header(merchant, identity, MANAGER_A, TENANT_A),
    }
    vendor_id = _seed_ids(seeded_db)["vendor_a"]
    invoice_id, _ = _ingest_demo(seeded_db, "inbox/attachments/1C26TTN_00001425.xml", fixed_clock)
    with seeded_db.connect() as conn:
        conn.execute("UPDATE core.invoices SET vendor_id = %s, store_id = %s WHERE invoice_id = %s",
                     (vendor_id, MANAGER_STORE, invoice_id))
        conn.execute("INSERT INTO control.tool_grants (grant_id, tenant_id, tool_id) VALUES (%s,%s,'bot_memory')",
                     (new_id("grt"), TENANT_A))
    for bot, kind, subject, content in (
        ("procurement", "vendor", vendor_id, "Ghi chú nhà cung cấp. Kiểm tra phiếu giao."),
        ("procurement", "store", MANAGER_STORE, "28901"),
        ("accounts-payable", "store", MANAGER_STORE, "Ghi chú của bot khác."),
    ):
        note = merchant.post(f"/m/bots/{bot}/memories", headers=_memory_headers(roles["owner"]), json={
            "subject_type": kind, "subject_id": subject, "content": content, "ttl_days": 1,
        })
        assert note.status_code == 201, note.text
    chat = {"m": merchant, "i": internal, "h": roles}
    for role, expected in (("store_manager", {"store"}), ("owner", {"store", "vendor"})):
        conversation = _open(chat, role, {"context": {"invoice_id": invoice_id}})
        question = _ask(chat, role, conversation, "Bot có ghi nhớ nào về chứng từ này?")
        _claim(chat)
        session = _session(chat, question["job_id"])
        assert "bot_memory" not in [tool["tool_id"] for tool in session["supervisor"]["tools"]]
        sup_token = session["supervisor"]["capability_token"]
        denied = internal.post("/internal/tools/bot_memory:invoke", json={"input": {}}, headers={"Authorization": f"Bearer {sup_token}"})
        assert denied.status_code == 403
        token = _bot_token(session)
        tool_result = _invoke(internal, token, "bot_memory", {})
        notes = [BotMemoryReference.model_validate(ref) for ref in tool_result["data"]["memories"]]
        assert {note.subject_type for note in notes} == expected
        assert all(note.provenance == "untrusted" and note.bot_id == "procurement" for note in notes)
        cited = tool_result["evidence_ref"]
        response = internal.post(f"/internal/jobs/{question['job_id']}/bot-answers", headers={"Authorization": f"Bearer {token}"}, json={
            "bot_id": "procurement",
            "facts": [{"key": "invoice_total_vnd", "value": 28901, "tool_call_id": cited}],
            "reason_codes": [],
        })
        assert response.status_code == 201 and not response.json()["facts"], response.text
        done = _complete(chat, question["job_id"], {
            "text": "Số tiền là 28901 đồng.", "citations": [{"tool_call_id": cited, "values": ["28901"]}],
            "proposed_actions": [],
        })
        assert done.status_code == 200, done.text
        message = merchant.get(f"/m/conversations/{conversation}", headers=roles[role]).json()["messages"][-1]
        assert not message["citations"]
        assert "28901" not in message["text"]
        assert {ref["subject_type"] for ref in message["memory_references"]} == expected
    fixed_clock.advance(timedelta(days=2))
    assert not merchant.get(f"/m/conversations/{conversation}", headers=roles["owner"]).json()["messages"][-1].get("memory_references")


@pytest.mark.db
def test_effective_finding_proposes_memory_only_on_completion(seeded_db, merchant_db, fixed_clock):
    merchant, identity = _build_client(merchant_db, clock=fixed_clock, memory_agent_enabled=True)
    auth = _auth_header(merchant, identity, OWNER_A, TENANT_A)
    client, _ = _make_client(seeded_db, fixed_clock, memory_agent_enabled=True)
    invoice_id, job_id = _ingest_demo(seeded_db, "inbox/attachments/1C26TTN_00001425.xml", fixed_clock)
    claim = client.post("/internal/jobs:claim", json={"worker_id": "w1", "task_types": ["investigate_invoice"]}, headers=AGENT)
    assert claim.status_code == 200 and claim.json()["job_id"] == job_id, claim.text
    lease = {"worker_id": "w1", "attempt": claim.json()["attempt"]}
    opened = client.post(f"/internal/jobs/{job_id}/session", json=lease, headers=AGENT)
    assert opened.status_code == 200, opened.text
    session = opened.json()
    assert session["memory_proposals_enabled"]
    token = _bot_token(session)
    source = _invoke(client, token, "invoices", {})
    _invoke(client, token, "vendor_contracts", {})
    evidence = source["evidence_ref"]
    path = "/m/bots/procurement/memory-proposals"
    for text in ("Đề xuất cũ từ Finding bị thay thế.", EXAMPLE_NOTE):
        finding = client.post(f"/internal/jobs/{job_id}/findings", headers={"Authorization": f"Bearer {token}"}, json={
            "bot_id": "procurement", "bot_version": 1, "skill_version": 1, "prompt_hash": "sha256:memory",
            "severity_reported": "green", "reason_codes": ["OK"], "reason": "Đã kiểm tra.",
            "evidence": [{"kind": "tool_call", "ref_id": evidence, "tool_call_id": evidence}],
            "provenance": "untrusted",
            "memory_proposals": [
                {"subject_type": "store", "content": text, "tool_call_ids": [evidence]},
                {"subject_type": "store", "content": "TK 1234567890", "tool_call_ids": [evidence]},
                {"subject_type": "store", "content": "Tài liệu chưa xác minh", "tool_call_ids": [new_id("tcl")]},
            ],
        })
        assert finding.status_code == 201, finding.text
    assert merchant.get(path, headers=auth).json()["items"] == []
    done = client.post(f"/internal/jobs/{job_id}:complete", headers=AGENT, json={**lease, "result": {
        "brief": {"lines": ["Đã đối chiếu."], "cited_evidence": [], "model": "fake", "prompt_hash": "sha256:answer"},
    }})
    assert done.status_code == 200, done.text
    queue = MemoryProposalListResponse.model_validate(merchant.get(path, headers=auth).json()).items
    assert len(queue) == 1 and queue[0].content == EXAMPLE_NOTE and queue[0].source_attempt == 1
    assert queue[0].source_evidence_refs[0].tool_call_id == evidence
    approved = merchant.post(f"{path}/{queue[0].proposal_id}:approve", json={},
                             headers={**_memory_headers(auth), "If-Match": queue[0].etag})
    assert approved.status_code == 200, approved.text
    findings = merchant.get(f"/m/invoices/{invoice_id}/findings", headers=auth).json()
    procurement = next(item for item in findings if item["bot_id"] == "procurement")
    assert procurement["memory_references"][0]["content"] == EXAMPLE_NOTE
    assert done.json()["final_severity"] == merchant.get(f"/m/invoices/{invoice_id}", headers=auth).json()["severity"]
