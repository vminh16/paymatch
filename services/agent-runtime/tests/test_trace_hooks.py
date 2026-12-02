"""Phase 2 A2 agent-runtime trace hook tests (parent-child hierarchy, local denials, 403/423, timeout, lease loss, aux failure)."""

from __future__ import annotations

import asyncio
import json

from paymatch_contracts.internal import (
    InvoiceType,
    Provenance,
    TaskType,
    ToolDefinition,
    TraceErrorCode,
    TraceEventPhase,
    TraceEventSource,
    TraceSpanKind,
    TraceSpanStatus,
)

from agent_runtime.adapters.internal_api_http import HttpInternalApiClient
from agent_runtime.domain.budgets import RuntimeConfig
from agent_runtime.domain.models import LLMResponse, LLMToolCall
from agent_runtime.llm import FakeLLM
from agent_runtime.session.worker import AgentWorker

from fake_internal_api import FakeInternalApiServer, JobFixture, make_ulid


def _green_finding_json() -> str:
    return json.dumps(
        {
            "severity_reported": "green",
            "reason_codes": ["OK"],
            "reason": "Hợp lệ.",
            "evidence": [],
            "provenance": "trusted",
            "proposed_channel": None,
            "proposed_pay_on": None,
        },
        ensure_ascii=False,
    )


def _brief_json() -> str:
    return json.dumps(
        {"lines": ["Hóa đơn đã hoàn tất đối chiếu."], "cited_evidence": []},
        ensure_ascii=False,
    )


def _make_worker(server: FakeInternalApiServer, llm: FakeLLM, *, bot_timeout_s: float = 5.0) -> tuple[AgentWorker, HttpInternalApiClient]:
    api = HttpInternalApiClient(
        base_url="http://internal-api.test",
        service_key=server.service_key,
        client=server.make_httpx_client(),
        tool_retries_5xx=0,
    )
    worker = AgentWorker(
        api=api,
        llm=llm,
        config=RuntimeConfig(
            worker_id="trace-worker-1",
            bot_timeout_s=bot_timeout_s,
            heartbeat_interval_s=30.0,
            trace_events_enabled=True,
        ),
    )
    return worker, api


def test_investigation_emits_parent_child_spans_headers_and_bot_identity() -> None:
    async def _run() -> None:
        server = FakeInternalApiServer()
        job_id = make_ulid("job", 901)
        server.enqueue_job(
            JobFixture(
                job_id=job_id,
                tenant_id=make_ulid("ten", 1),
                invoice_id=make_ulid("inv", 901),
                invoice_type=InvoiceType.goods,
                active_bot_ids=["procurement"],
                required_bot_ids=["procurement"],
                tool_outputs={
                    "invoices": {"invoice_id": make_ulid("inv", 901), "total_vnd": 1_000_000},
                    "vendor_contracts": {"contracts": []},
                },
            )
        )
        llm = FakeLLM(
            by_agent={
                "chief-accountant": [
                    LLMResponse(tool_calls=[LLMToolCall(id="c1", name="ask_procurement", arguments={})], model="gpt-6-luna"),
                    LLMResponse(content=_brief_json(), model="gpt-6-luna"),
                ],
                "procurement": [LLMResponse(content=_green_finding_json(), model="gpt-6-luna")],
            }
        )
        worker, api = _make_worker(server, llm)
        try:
            outcome = await worker.run_once()
        finally:
            await api.aclose()

        assert outcome is not None and outcome.status == "completed"
        events = [ev for jid, att, ev in server.trace_events if jid == job_id and att == 1]
        assert len(events) > 0

        sup_starts = [e for e in events if e.kind == TraceSpanKind.supervisor and e.phase == TraceEventPhase.start]
        sup_ends = [e for e in events if e.kind == TraceSpanKind.supervisor and e.phase == TraceEventPhase.end]
        assert len(sup_starts) == 1 and len(sup_ends) == 1
        assert sup_ends[0].status == TraceSpanStatus.ok
        assert sup_ends[0].model == "gpt-6-luna"
        assert sup_ends[0].prompt_hash and sup_ends[0].prompt_hash.startswith("sha256:")
        assert sup_ends[0].duration_ms is not None and sup_ends[0].duration_ms >= 0

        sup_span_id = sup_starts[0].span_id
        bot_ends = [e for e in events if e.kind == TraceSpanKind.bot and e.phase == TraceEventPhase.end]
        assert len(bot_ends) == 1
        assert bot_ends[0].parent_span_id == sup_span_id
        assert bot_ends[0].bot_id == "procurement"
        assert bot_ends[0].bot_version == 1
        assert bot_ends[0].prompt_hash and bot_ends[0].prompt_hash.startswith("sha256:")
        assert len(bot_ends[0].skills_used) >= 1
        assert bot_ends[0].status == TraceSpanStatus.ok

        bot_span_id = bot_ends[0].span_id
        tool_ends = [e for e in events if e.kind == TraceSpanKind.tool and e.phase == TraceEventPhase.end]
        assert len(tool_ends) >= 1
        assert all(te.parent_span_id == bot_span_id for te in tool_ends)
        assert all(te.tool_call_id is not None for te in tool_ends)

        # Tool HTTP requests carried X-Trace-Span-Id and X-Trace-Parent-Span-Id pointing to bot span
        assert server.tool_trace_headers
        assert all(span_id and parent == bot_span_id for _, _, span_id, parent in server.tool_trace_headers)

    asyncio.run(_run())


def test_local_denials_unadvertised_tool_load_skill_and_denied_prefetch() -> None:
    async def _run() -> None:
        server = FakeInternalApiServer()
        job_id = make_ulid("job", 902)
        server.enqueue_job(
            JobFixture(
                job_id=job_id,
                tenant_id=make_ulid("ten", 1),
                invoice_id=make_ulid("inv", 902),
                invoice_type=InvoiceType.goods,
                active_bot_ids=["procurement", "tax"],
                required_bot_ids=["procurement", "tax"],
                # Strip mandatory prefetch `einvoice_portal` from tax token to trigger local prefetch denial
                bot_token_tools_override={"tax": ["tax_id_lookup"]},
                tool_outputs={
                    "invoices": {"invoice_id": make_ulid("inv", 902)},
                    "vendor_contracts": {"contracts": []},
                },
            )
        )
        llm = FakeLLM(
            by_agent={
                "chief-accountant": [
                    LLMResponse(
                        tool_calls=[
                            LLMToolCall(id="c1", name="ask_procurement", arguments={}),
                            LLMToolCall(id="c2", name="ask_tax", arguments={}),
                        ],
                        model="gpt-6-luna",
                    ),
                    LLMResponse(content=_brief_json(), model="gpt-6-luna"),
                ],
                "procurement": [
                    # Attempt to call unadvertised tool + ungranted load_skill
                    LLMResponse(
                        tool_calls=[
                            LLMToolCall(id="bad1", name="inbox", arguments={}),
                            LLMToolCall(id="bad2", name="load_skill", arguments={"skill_id": "secret"}),
                        ],
                        model="gpt-6-luna",
                    ),
                    LLMResponse(content=_green_finding_json(), model="gpt-6-luna"),
                ],
                "tax": [LLMResponse(content=_green_finding_json(), model="gpt-6-luna")],
            }
        )
        worker, api = _make_worker(server, llm)
        try:
            outcome = await worker.run_once()
        finally:
            await api.aclose()

        assert outcome is not None and outcome.status == "completed"
        local_denials = [
            ev
            for jid, _, ev in server.trace_events
            if jid == job_id and ev.source == TraceEventSource.runtime_local and ev.status == TraceSpanStatus.denied
        ]
        by_key = {(e.bot_id, e.tool_id, e.error_code) for e in local_denials}
        assert ("procurement", "inbox", TraceErrorCode.TOOL_NOT_GRANTED_LOCAL) in by_key
        assert ("procurement", "load_skill", TraceErrorCode.SKILL_NOT_GRANTED) in by_key
        assert ("tax", "einvoice_portal", TraceErrorCode.TOOL_NOT_GRANTED_LOCAL) in by_key

    asyncio.run(_run())


def test_core_403_423_denials_timeout_invalid_output_lease_lost_and_aux_failure_isolation() -> None:
    async def _run() -> None:
        # 1. Core 403 & 423 denials + bot invalid output + aux trace failure isolation
        server = FakeInternalApiServer()
        job_id = make_ulid("job", 903)
        server.enqueue_job(
            JobFixture(
                job_id=job_id,
                tenant_id=make_ulid("ten", 1),
                invoice_id=make_ulid("inv", 903),
                invoice_type=InvoiceType.goods,
                active_bot_ids=["procurement", "fraud-control"],
                required_bot_ids=["procurement", "fraud-control"],
                invoke_tool_403_tools={"price_check"},
                kill_switched_tools={"official_fraud_list"},
                tool_outputs={
                    "invoices": {"invoice_id": make_ulid("inv", 903)},
                    "vendor_contracts": {"contracts": []},
                },
            )
        )
        llm = FakeLLM(
            by_agent={
                "chief-accountant": [
                    LLMResponse(
                        tool_calls=[
                            LLMToolCall(id="c1", name="ask_procurement", arguments={}),
                            LLMToolCall(id="c2", name="ask_fraud-control", arguments={}),
                        ],
                        model="gpt-6-luna",
                    ),
                    LLMResponse(content=_brief_json(), model="gpt-6-luna"),
                ],
                "procurement": [
                    LLMResponse(tool_calls=[LLMToolCall(id="p1", name="price_check", arguments={})]),
                    LLMResponse(content="not valid json at all"),
                    LLMResponse(content="still invalid json"),
                ],
                "fraud-control": [LLMResponse(content=_green_finding_json())],
            }
        )
        worker, api = _make_worker(server, llm)
        try:
            outcome = await worker.run_once()
        finally:
            await api.aclose()

        assert outcome is not None and outcome.status == "completed"
        evs = [ev for jid, _, ev in server.trace_events if jid == job_id]
        denied_tools = {
            (e.tool_id, e.error_code)
            for e in evs
            if e.kind == TraceSpanKind.tool and e.status == TraceSpanStatus.denied
        }
        assert ("price_check", TraceErrorCode.TOOL_NOT_GRANTED) in denied_tools
        assert ("official_fraud_list", TraceErrorCode.KILL_SWITCH_ACTIVE) in denied_tools

        proc_end = next(
            e for e in evs if e.kind == TraceSpanKind.bot and e.bot_id == "procurement" and e.phase == TraceEventPhase.end
        )
        assert proc_end.status == TraceSpanStatus.invalid_output
        assert proc_end.error_code == TraceErrorCode.BOT_INVALID_OUTPUT

        # 2. Bot timeout -> bot span closed with status=timeout & BOT_TIMEOUT
        server_to = FakeInternalApiServer()
        job_to = make_ulid("job", 904)
        server_to.enqueue_job(
            JobFixture(
                job_id=job_to,
                tenant_id=make_ulid("ten", 1),
                invoice_id=make_ulid("inv", 904),
                invoice_type=InvoiceType.goods,
                active_bot_ids=["procurement"],
                required_bot_ids=["procurement"],
                tool_delay_s={"invoices": 0.25},
            )
        )
        llm_to = FakeLLM(
            by_agent={
                "chief-accountant": [
                    LLMResponse(tool_calls=[LLMToolCall(id="c1", name="ask_procurement", arguments={})]),
                    LLMResponse(content=_brief_json()),
                ],
                "procurement": [LLMResponse(content=_green_finding_json())],
            }
        )
        w_to, api_to = _make_worker(server_to, llm_to, bot_timeout_s=0.05)
        try:
            out_to = await w_to.run_once()
        finally:
            await api_to.aclose()

        assert out_to is not None and out_to.status == "completed"
        to_end = next(
            e
            for jid, _, e in server_to.trace_events
            if jid == job_to and e.kind == TraceSpanKind.bot and e.phase == TraceEventPhase.end
        )
        assert to_end.status == TraceSpanStatus.timeout
        assert to_end.error_code == TraceErrorCode.BOT_TIMEOUT

        # 3. Worker LEASE_LOST -> exits cleanly with status="lease_lost"
        server_ll = FakeInternalApiServer()
        job_ll = make_ulid("job", 905)
        server_ll.fail_tool_on_409_lease_lost = True
        server_ll.enqueue_job(
            JobFixture(
                job_id=job_ll,
                tenant_id=make_ulid("ten", 1),
                invoice_id=make_ulid("inv", 905),
                invoice_type=InvoiceType.goods,
                active_bot_ids=["procurement"],
                required_bot_ids=["procurement"],
            )
        )
        llm_ll = FakeLLM(
            by_agent={
                "chief-accountant": [
                    LLMResponse(tool_calls=[LLMToolCall(id="c1", name="ask_procurement", arguments={})]),
                ],
                "procurement": [LLMResponse(content=_green_finding_json())],
            }
        )
        w_ll, api_ll = _make_worker(server_ll, llm_ll)
        try:
            out_ll = await w_ll.run_once()
        finally:
            await api_ll.aclose()

        assert out_ll is not None and out_ll.status == "lease_lost"
        assert out_ll.error_code == "LEASE_LOST"

        # 4. Auxiliary trace endpoint 503 failure MUST NOT break or alter job outcome!
        server_aux = FakeInternalApiServer()
        server_aux.fail_trace_events_503 = True
        job_aux = make_ulid("job", 906)
        server_aux.enqueue_job(
            JobFixture(
                job_id=job_aux,
                tenant_id=make_ulid("ten", 1),
                invoice_id=make_ulid("inv", 906),
                invoice_type=InvoiceType.goods,
                active_bot_ids=["procurement"],
                required_bot_ids=["procurement"],
                tool_outputs={
                    "invoices": {"invoice_id": make_ulid("inv", 906)},
                    "vendor_contracts": {"contracts": []},
                },
            )
        )
        llm_aux = FakeLLM(
            by_agent={
                "chief-accountant": [
                    LLMResponse(tool_calls=[LLMToolCall(id="c1", name="ask_procurement", arguments={})]),
                    LLMResponse(content=_brief_json()),
                ],
                "procurement": [LLMResponse(content=_green_finding_json())],
            }
        )
        w_aux, api_aux = _make_worker(server_aux, llm_aux)
        try:
            out_aux = await w_aux.run_once()
        finally:
            await api_aux.aclose()

        assert out_aux is not None and out_aux.status == "completed"
        assert server_aux.trace_events == []  # 503 failed, job still completed!

    asyncio.run(_run())


def test_question_job_emits_supervisor_and_tool_spans() -> None:
    async def _run() -> None:
        server = FakeInternalApiServer()
        job_id = make_ulid("job", 907)
        server.enqueue_job(
            JobFixture(
                job_id=job_id,
                tenant_id=make_ulid("ten", 1),
                invoice_id=make_ulid("inv", 907),
                invoice_type=InvoiceType.goods,
                task_type=TaskType.question,
                active_bot_ids=[],
                required_bot_ids=[],
                supervisor_tools=[
                    ToolDefinition(
                        tool_id="queue_status",
                        description="Tình trạng hàng chờ",
                        input_schema={"type": "object", "properties": {}},
                        output_schema={"type": "object", "properties": {}},
                        default_provenance=Provenance.trusted,
                        scope="tenant",
                    )
                ],
                tool_outputs={"queue_status": {"pending_approval_count": 2, "pending_approval_total_vnd": 5000000}},
                question_context={
                    "messages": [{"role": "user", "text_trusted": "Có bao nhiêu hóa đơn chờ duyệt?"}],
                    "user": {"role": "owner", "store_ids": []},
                    "today": "2026-11-26",
                    "invoice_id": None,
                },
            )
        )
        llm = FakeLLM(
            by_agent={
                "chief-accountant": [
                    LLMResponse(tool_calls=[LLMToolCall(id="q1", name="queue_status", arguments={})], model="gpt-6-luna"),
                    LLMResponse(
                        content=json.dumps(
                            {
                                "text": "Hiện có 2 hóa đơn chờ duyệt.",
                                "citations": [],
                                "proposed_actions": [],
                            },
                            ensure_ascii=False,
                        ),
                        model="gpt-6-luna",
                    ),
                ]
            }
        )
        worker, api = _make_worker(server, llm)
        try:
            outcome = await worker.run_once()
        finally:
            await api.aclose()

        assert outcome is not None and outcome.status == "completed"
        evs = [ev for jid, _, ev in server.trace_events if jid == job_id]
        sup_end = next(e for e in evs if e.kind == TraceSpanKind.supervisor and e.phase == TraceEventPhase.end)
        tool_end = next(e for e in evs if e.kind == TraceSpanKind.tool and e.phase == TraceEventPhase.end)
        assert sup_end.status == TraceSpanStatus.ok
        assert tool_end.parent_span_id == sup_end.span_id
        assert tool_end.tool_id == "queue_status"
        assert tool_end.status == TraceSpanStatus.ok

    asyncio.run(_run())
