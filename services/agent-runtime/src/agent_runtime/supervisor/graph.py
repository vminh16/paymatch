"""LangGraph supervisor graph for chief-accountant (docs/03-agents/agent-runtime.md §8)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.tools import StructuredTool
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import create_react_agent
from paymatch_contracts.internal import (
    AnswerSubmission,
    BotAnswerFactInput,
    BotSessionGrant,
    BriefSubmission,
    FindingForSupervisor,
    InvestigateSessionContext,
    JobProgressEventItem,
    JobSessionResponse,
    Provenance,
    QuestionSessionContext,
    TraceErrorCode,
    TraceSpanKind,
    TraceSpanName,
    TraceSpanStatus,
    Type as ProgressEventType,
)
from pydantic import ValidationError

from agent_runtime.bots.runner import BotRunner
from agent_runtime.domain.answers import (
    FinalAnswer,
    build_partial_answer,
    finalize_answer,
    supervisor_answer_json_schema,
)
from agent_runtime.domain.budgets import BOT_MAX_STEPS, BOT_TIMEOUT_S
from agent_runtime.domain.models import BotQueryInput, RecordedToolCall
from agent_runtime.domain.safety import (
    build_fallback_brief,
    compute_prompt_hash,
    filter_supervisor_tools,
    needs_recheck,
    parse_supervisor_brief_output,
    sanitize_finding_for_supervisor,
    validate_brief_grounding,
)
from agent_runtime.llm.langchain_adapter import PortChatModel
from agent_runtime.llm.port import LLM
from agent_runtime.plugins.professional_prompt import compose_professional_prompt
from agent_runtime.session.port import InternalApiClient, KillSwitchActiveError, LeaseLostError, ToolNotGrantedError
from agent_runtime.session.token_store import TokenStore
from agent_runtime.session.tracing import TraceEmitter
from agent_runtime.tools.registry import build_internal_tools

ProgressCallback = Callable[[JobProgressEventItem], Awaitable[None]]


class _SupervisorStepLimitError(RuntimeError):
    """Raised when chief-accountant reaches its exact configured session.budget.max_steps limit."""


def _session_prompt(session: JobSessionResponse, legacy: str, *, question: bool) -> tuple[str, str]:
    professional = session.professional_prompt
    if professional is None:
        return legacy, compute_prompt_hash(legacy)
    mode = professional.chief_accountant_question_md if question else professional.chief_accountant_md
    return compose_professional_prompt(
        professional.safety_frame_md.partition("\n## 4.")[0],
        professional.business_context_md,
        professional.chief_accountant_role_md,
        mode_instructions=mode,
    )


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def ask_tool_name(bot_id: str) -> str:
    """Tool identifier exposed to chief-accountant for a specialist bot (`ask_<bot_id>`)."""
    return f"ask_{bot_id}"


def _extract_last_ai_text(messages: list[Any]) -> str:
    for msg in reversed(messages):
        if isinstance(msg, AIMessage):
            content = msg.content
            return content if isinstance(content, str) else str(content)
    return ""


def _extract_last_ai_model(messages: list[Any], fallback: str) -> str:
    for msg in reversed(messages):
        if isinstance(msg, AIMessage):
            meta = getattr(msg, "response_metadata", None) or {}
            model = meta.get("model")
            if isinstance(model, str) and model and model != "unknown":
                return model
    return fallback


async def _emit_supervisor_local_denials(
    trace: TraceEmitter | None,
    *,
    messages: list[Any],
    advertised_names: set[str],
    parent_span_id: str | None,
) -> None:
    if trace is None:
        return
    for msg in messages:
        if not isinstance(msg, AIMessage):
            continue
        for tc in msg.tool_calls or []:
            name = str(tc.get("name", ""))
            if name and name not in advertised_names:
                is_skill = name == "load_skill"
                await trace.emit_local_denial(
                    parent_span_id=parent_span_id,
                    bot_id="chief-accountant",
                    bot_version=None,
                    tool_id=name,
                    error_code=(
                        TraceErrorCode.SKILL_NOT_GRANTED if is_skill else TraceErrorCode.TOOL_NOT_GRANTED_LOCAL
                    ),
                    kind=TraceSpanKind.load_skill if is_skill else TraceSpanKind.tool,
                    name=TraceSpanName.skill_load if is_skill else TraceSpanName.tool_local_denied,
                )


@dataclass(frozen=True)
class SupervisorRunResult:
    """Output of the supervisor LangGraph run for `investigate_invoice`."""

    brief: BriefSubmission
    findings: tuple[FindingForSupervisor, ...]
    steps_executed: int


@dataclass(frozen=True)
class QuestionRunResult:
    """Output of the supervisor run for a `question` job."""

    answer: AnswerSubmission
    steps_executed: int


_FINAL_TURN_NOTICE = (
    "Đây là lượt cuối của ngân sách: không gọi thêm tool. Trả lời ngay bằng JSON với dữ liệu đã có "
    "và nói rõ phần nào chưa đủ dữ liệu."
)


class _SupervisorGraphState(TypedDict, total=False):
    raw_brief_text: str
    brief_model: str
    steps_executed: int
    brief: BriefSubmission


class SupervisorRunner:
    """Runs the LangGraph supervisor graph: START -> supervisor -> finish -> END."""

    def __init__(
        self,
        *,
        api: InternalApiClient,
        llm: LLM,
        safety_frame: str,
        chief_accountant_prompt: str,
        brief_model_name: str,
        question_prompt: str = "",
        bot_question_prompt: str = "",
        bot_max_steps: int = BOT_MAX_STEPS,
        bot_timeout_s: float = BOT_TIMEOUT_S,
        on_progress: ProgressCallback | None = None,
        trace: TraceEmitter | None = None,
    ) -> None:
        self._api = api
        self._llm = llm
        self._safety_frame = safety_frame
        self._chief_prompt = chief_accountant_prompt
        self._question_prompt = question_prompt
        self._bot_question_prompt = bot_question_prompt
        self._brief_model_name = brief_model_name
        self._bot_max_steps = bot_max_steps
        self._bot_timeout_s = bot_timeout_s
        self._on_progress = on_progress
        self._trace = trace

    async def _emit(self, event: JobProgressEventItem) -> None:
        if self._on_progress is not None:
            await self._on_progress(event)

    async def run_investigation(
        self,
        *,
        job_id: str,
        session: JobSessionResponse,
        token_store: TokenStore,
    ) -> SupervisorRunResult:
        """Execute an `investigate_invoice` session via LangGraph supervisor + bot subgraphs."""
        if not isinstance(session.context, InvestigateSessionContext):
            raise TypeError(
                f"Expected InvestigateSessionContext, got {type(session.context).__name__}"
            )
        ctx = session.context
        chief_prompt, prompt_hash = _session_prompt(session, self._chief_prompt, question=False)

        sup_span = (
            await self._trace.start_span(
                kind=TraceSpanKind.supervisor,
                name=TraceSpanName.supervisor_run,
                bot_id="chief-accountant",
                model=self._brief_model_name,
                prompt_hash=prompt_hash,
            )
            if self._trace is not None
            else None
        )
        sup_span_id = sup_span.span_id if sup_span is not None else None
        sup_meta: dict[str, Any] = {
            "status": TraceSpanStatus.ok,
            "error_code": None,
            "model": self._brief_model_name,
        }

        findings_by_bot: dict[str, FindingForSupervisor] = {}
        supervisor_tool_calls: list[RecordedToolCall] = []

        bot_runner = BotRunner(
            api=self._api,
            llm=self._llm,
            token_store=token_store,
            safety_frame=self._safety_frame,
            job_id=job_id,
            max_steps=self._bot_max_steps,
            timeout_s=self._bot_timeout_s,
            on_progress=self._on_progress,
            trace=self._trace,
            professional_prompt=session.professional_prompt,
            memory_proposals_enabled=bool(session.memory_proposals_enabled),
        )

        # Build `ask_<bot_id>` tools (one per active bot in session, description from manifest)
        ask_tools: list[StructuredTool] = [
            self._make_ask_bot_tool(
                bot_grant=bot_grant,
                bot_runner=bot_runner,
                findings_by_bot=findings_by_bot,
                default_invoice_id=ctx.invoice_id,
                parent_span_id=sup_span_id,
            )
            for bot_grant in session.bots
        ]

        # Build trusted supervisor tools with strict supervisor_boundary=True
        # (strips forbidden tools and never forwards untrusted tool data or error.detail)
        safe_supervisor_defs = filter_supervisor_tools(session.supervisor.tools)
        trusted_tools = build_internal_tools(
            api=self._api,
            token_store=token_store,
            holder="supervisor",
            tool_definitions=safe_supervisor_defs,
            recorded_calls=supervisor_tool_calls,
            supervisor_boundary=True,
            trace=self._trace,
            parent_span_id=sup_span_id,
        )

        all_supervisor_tools: list[StructuredTool] = [*ask_tools, *trusted_tools]
        advertised_sup_names = {t.name for t in all_supervisor_tools}

        max_turns = session.budget.max_steps
        step_counter = {"count": 0}

        async def _pre_model_hook(state: dict[str, Any]) -> dict[str, Any]:
            del state
            if step_counter["count"] >= max_turns:
                raise _SupervisorStepLimitError(
                    f"Supervisor reached max_steps={max_turns}"
                )
            step_counter["count"] += 1
            await self._emit(
                JobProgressEventItem(
                    type=ProgressEventType.supervisor_step,
                    step=step_counter["count"],
                    at=_now_utc(),
                )
            )
            return {}

        react_agent = create_react_agent(
            model=PortChatModel(self._llm),
            tools=all_supervisor_tools,
            prompt=SystemMessage(content=chief_prompt),
            pre_model_hook=_pre_model_hook,
            name="chief-accountant",
        )

        async def _node_supervisor(state: _SupervisorGraphState) -> _SupervisorGraphState:
            del state
            active_bot_ids = [b.bot_id for b in session.bots]
            skipped_ids = [s.bot_id for s in session.skipped]
            user_payload = {
                "task_type": "investigate_invoice",
                "invoice_id": ctx.invoice_id,
                "invoice_type": ctx.invoice_type.value,
                "required_bot_ids": list(session.required_bot_ids),
                "active_bots": active_bot_ids,
                "skipped_bots": skipped_ids,
            }
            user_prompt = (
                "Điều tra hóa đơn theo ngữ cảnh có cấu trúc sau (không có nội dung untrusted):\n"
                + json.dumps(user_payload, ensure_ascii=False, sort_keys=True)
            )
            # Reserve enough LangGraph steps (3 per turn: hook + agent + tools) so our explicit
            # `step_counter` enforces the exact `session.budget.max_steps` model turn budget.
            recursion_limit = max(10, 4 * max_turns + 4)
            try:
                result_state = await asyncio.wait_for(
                    react_agent.ainvoke(
                        {"messages": [HumanMessage(content=user_prompt)]},
                        config={"recursion_limit": recursion_limit},
                    ),
                    timeout=float(session.budget.seconds),
                )
                msgs = list(result_state.get("messages", []))
                await _emit_supervisor_local_denials(
                    self._trace,
                    messages=msgs,
                    advertised_names=advertised_sup_names,
                    parent_span_id=sup_span_id,
                )
                model_used = _extract_last_ai_model(msgs, self._brief_model_name)
                sup_meta["model"] = model_used
                return {
                    "raw_brief_text": _extract_last_ai_text(msgs),
                    "brief_model": model_used,
                    "steps_executed": step_counter["count"],
                }
            except LeaseLostError:
                sup_meta["status"] = TraceSpanStatus.denied
                sup_meta["error_code"] = TraceErrorCode.LEASE_LOST
                raise
            except (TimeoutError, GraphRecursionError, _SupervisorStepLimitError):
                sup_meta["status"] = TraceSpanStatus.timeout
                sup_meta["error_code"] = TraceErrorCode.BOT_TIMEOUT
                return {
                    "raw_brief_text": "",
                    "brief_model": self._brief_model_name,
                    "steps_executed": step_counter["count"],
                }

        async def _node_review(state: _SupervisorGraphState) -> _SupervisorGraphState:
            # The chief accountant re-asks a bot once on a judgment red; core supersedes the first finding.
            grants = {b.bot_id: b for b in session.bots}
            for bot_id, finding in list(findings_by_bot.items()):
                if bot_id in grants and needs_recheck(finding):
                    findings_by_bot[bot_id] = await bot_runner.run(
                        grants[bot_id], BotQueryInput(invoice_id=ctx.invoice_id, focus=["recheck_red"]), recheck=True
                    )
            return {}

        async def _node_finish(state: _SupervisorGraphState) -> _SupervisorGraphState:
            raw_text = state.get("raw_brief_text", "")
            model_name = state.get("brief_model", self._brief_model_name)
            findings_list = list(findings_by_bot.values())
            try:
                parsed = parse_supervisor_brief_output(raw_text)
                grounded = validate_brief_grounding(
                    parsed,
                    findings=findings_list,
                    supervisor_tool_calls=supervisor_tool_calls,
                )
                brief = BriefSubmission(
                    lines=grounded.lines,
                    cited_evidence=grounded.cited_evidence,
                    model=model_name,
                    prompt_hash=prompt_hash,
                )
            except (ValueError, ValidationError):
                brief = build_fallback_brief(
                    invoice_id=ctx.invoice_id,
                    invoice_type=ctx.invoice_type.value,
                    findings=findings_list,
                    model=model_name,
                    prompt_hash=prompt_hash,
                )
            return {"brief": brief}

        graph = StateGraph(_SupervisorGraphState)
        graph.add_node("supervisor", _node_supervisor)
        graph.add_node("review", _node_review)
        graph.add_node("finish", _node_finish)
        graph.add_edge(START, "supervisor")
        graph.add_edge("supervisor", "review")
        graph.add_edge("review", "finish")
        graph.add_edge("finish", END)
        compiled = graph.compile()

        try:
            final_state = await compiled.ainvoke({})
        except LeaseLostError:
            if self._trace is not None and sup_span is not None:
                try:
                    await self._trace.end_span(
                        sup_span,
                        status=TraceSpanStatus.denied,
                        error_code=TraceErrorCode.LEASE_LOST,
                        model=sup_meta["model"],
                        prompt_hash=prompt_hash,
                    )
                except LeaseLostError:
                    pass
            raise
        except Exception:
            if self._trace is not None and sup_span is not None:
                await self._trace.end_span(
                    sup_span,
                    status=TraceSpanStatus.error,
                    error_code=TraceErrorCode.RUNTIME_ERROR,
                    model=sup_meta["model"],
                    prompt_hash=prompt_hash,
                )
            raise

        if self._trace is not None and sup_span is not None:
            await self._trace.end_span(
                sup_span,
                status=sup_meta["status"],
                error_code=sup_meta["error_code"],
                model=sup_meta["model"],
                prompt_hash=prompt_hash,
            )

        return SupervisorRunResult(
            brief=final_state["brief"],
            findings=tuple(findings_by_bot.values()),
            steps_executed=final_state.get("steps_executed", step_counter["count"]),
        )

    def _make_ask_bot_tool(
        self,
        *,
        bot_grant: BotSessionGrant,
        bot_runner: BotRunner,
        findings_by_bot: dict[str, FindingForSupervisor],
        default_invoice_id: str,
        parent_span_id: str | None = None,
    ) -> StructuredTool:
        tool_name = ask_tool_name(bot_grant.bot_id)
        description = bot_grant.description or bot_grant.manifest.description
        bound_grant = bot_grant

        async def _ask_bot(
            invoice_id: str | None = None,
            focus: list[str] | None = None,
            question_code: str | None = None,
        ) -> str:
            query = BotQueryInput(
                invoice_id=invoice_id or default_invoice_id,
                focus=focus,
                question_code=question_code,
            )
            try:
                finding_for_sup = await bot_runner.run(bound_grant, query, parent_span_id=parent_span_id)
            except (ToolNotGrantedError, KillSwitchActiveError) as exc:
                return json.dumps({"error": exc.code})
            findings_by_bot[bound_grant.bot_id] = finding_for_sup
            # Invariant #6: return ONLY FindingForSupervisor fields — strictly NO `reason`!
            clean_payload = sanitize_finding_for_supervisor(finding_for_sup)
            return json.dumps(clean_payload, ensure_ascii=False, sort_keys=True)

        return StructuredTool.from_function(
            coroutine=_ask_bot,
            name=tool_name,
            description=description,
            args_schema=BotQueryInput,
        )

    async def run_question(
        self,
        *,
        job_id: str,
        session: JobSessionResponse,
        token_store: TokenStore,
    ) -> QuestionRunResult:
        """Answer the last user turn of a `question` session with cited, read-only data.

        Same prebuilt ReAct agent as investigations: trusted statistics tools plus `ask_<bot_id>`
        for the session's bots only (a bot channel's session holds just that bot). Bots return
        core-verified facts, never text. Out of steps or time -> partial answer that says so.
        """
        if not isinstance(session.context, QuestionSessionContext):
            raise TypeError(f"Expected QuestionSessionContext, got {type(session.context).__name__}")
        ctx = session.context
        if ctx.resolution == "needs_clarification":
            return QuestionRunResult(
                answer=AnswerSubmission(text="", citations=[], proposed_actions=[]),
                steps_executed=0,
            )
        question_prompt, q_prompt_hash = _session_prompt(session, self._question_prompt, question=True)
        sup_span = (
            await self._trace.start_span(
                kind=TraceSpanKind.supervisor,
                name=TraceSpanName.supervisor_run,
                bot_id="chief-accountant",
                model=self._brief_model_name,
                prompt_hash=q_prompt_hash,
            )
            if self._trace is not None
            else None
        )
        sup_span_id = sup_span.span_id if sup_span is not None else None
        sup_meta: dict[str, Any] = {
            "status": TraceSpanStatus.ok,
            "error_code": None,
            "model": self._brief_model_name,
        }

        supervisor_tool_calls: list[RecordedToolCall] = []
        facts: list[BotAnswerFactInput] = []
        bot_runner = BotRunner(
            api=self._api,
            llm=self._llm,
            token_store=token_store,
            safety_frame=self._safety_frame,
            job_id=job_id,
            max_steps=self._bot_max_steps,
            timeout_s=self._bot_timeout_s,
            on_progress=self._on_progress,
            trace=self._trace,
            professional_prompt=session.professional_prompt,
        )
        tools: list[StructuredTool] = [
            self._make_ask_bot_question_tool(
                bot_grant=bot_grant, bot_runner=bot_runner, facts=facts,
                default_invoice_id=ctx.invoice_id, purchase_order_id=ctx.purchase_order_id,
                parent_span_id=sup_span_id,
            )
            for bot_grant in session.bots
        ]
        async def supervisor_tool_called(tool_id: str) -> None:
            await self._emit(JobProgressEventItem(
                type=ProgressEventType.supervisor_tool_called, tool_id=tool_id, at=_now_utc()
            ))

        tools += build_internal_tools(
            api=self._api,
            token_store=token_store,
            holder="supervisor",
            tool_definitions=filter_supervisor_tools(session.supervisor.tools),
            recorded_calls=supervisor_tool_calls,
            on_tool_called=supervisor_tool_called,
            supervisor_boundary=True,
            purchase_order_id=ctx.purchase_order_id,
            trace=self._trace,
            parent_span_id=sup_span_id,
        )
        advertised_sup_names = {t.name for t in tools}

        max_turns = session.budget.max_steps
        step_counter = {"count": 0}

        async def _pre_model_hook(state: dict[str, Any]) -> dict[str, Any]:
            if step_counter["count"] >= max_turns:
                raise _SupervisorStepLimitError(f"Supervisor reached max_steps={max_turns}")
            step_counter["count"] += 1
            await self._emit(
                JobProgressEventItem(
                    type=ProgressEventType.supervisor_step, step=step_counter["count"], at=_now_utc()
                )
            )
            if step_counter["count"] == max_turns:
                return {"llm_input_messages": [*state["messages"], HumanMessage(content=_FINAL_TURN_NOTICE)]}
            return {}

        react_agent = create_react_agent(
            model=PortChatModel(self._llm, output_schema=supervisor_answer_json_schema()),
            tools=tools,
            prompt=SystemMessage(content=question_prompt),
            pre_model_hook=_pre_model_hook,
            name="chief-accountant",
        )
        user_payload = {
            "task_type": "question",
            "today": ctx.today.isoformat(),
            "invoice_id": ctx.invoice_id,
            "user": ctx.user.model_dump(mode="json"),
            "active_bots": [b.bot_id for b in session.bots],
            "messages": [m.model_dump(mode="json", exclude_none=True) for m in ctx.messages],
        }
        if ctx.purchase_order_id:
            user_payload["purchase_order_id"] = ctx.purchase_order_id
        if ctx.resolution == "resolved":
            user_payload["resolution"] = ctx.resolution
        user_prompt = "Ngữ cảnh hỏi đáp có cấu trúc:\n" + json.dumps(user_payload, ensure_ascii=False, sort_keys=True)
        raw_text = ""
        try:
            result_state = await asyncio.wait_for(
                react_agent.ainvoke(
                    {"messages": [HumanMessage(content=user_prompt)]},
                    config={"recursion_limit": max(10, 4 * max_turns + 4)},
                ),
                timeout=float(session.budget.seconds),
            )
            msgs = list(result_state.get("messages", []))
            sup_meta["model"] = _extract_last_ai_model(msgs, self._brief_model_name)
            await _emit_supervisor_local_denials(
                self._trace,
                messages=msgs,
                advertised_names=advertised_sup_names,
                parent_span_id=sup_span_id,
            )
            last = msgs[-1:]
            # A final turn that still asks for tools is not an answer.
            if last and isinstance(last[0], AIMessage) and not last[0].tool_calls:
                raw_text = _extract_last_ai_text(last)
        except LeaseLostError:
            if self._trace is not None and sup_span is not None:
                try:
                    await self._trace.end_span(
                        sup_span,
                        status=TraceSpanStatus.denied,
                        error_code=TraceErrorCode.LEASE_LOST,
                        model=sup_meta["model"],
                        prompt_hash=q_prompt_hash,
                    )
                except LeaseLostError:
                    pass
            raise
        except (TimeoutError, GraphRecursionError, _SupervisorStepLimitError):
            sup_meta["status"] = TraceSpanStatus.timeout
            sup_meta["error_code"] = TraceErrorCode.BOT_TIMEOUT
            raw_text = ""
        except Exception:
            if self._trace is not None and sup_span is not None:
                await self._trace.end_span(
                    sup_span,
                    status=TraceSpanStatus.error,
                    error_code=TraceErrorCode.RUNTIME_ERROR,
                    model=sup_meta["model"],
                    prompt_hash=q_prompt_hash,
                )
            raise

        sources = _citation_sources(supervisor_tool_calls, facts)
        final: FinalAnswer = (
            finalize_answer(raw_text, sources) if raw_text.strip() else build_partial_answer(sources, facts)
        )
        if final.stream_text:
            await self._emit(
                JobProgressEventItem(type=ProgressEventType.answer_delta, text_delta=final.stream_text, at=_now_utc())
            )
        if self._trace is not None and sup_span is not None:
            await self._trace.end_span(
                sup_span,
                status=sup_meta["status"],
                error_code=sup_meta["error_code"],
                model=sup_meta["model"],
                prompt_hash=q_prompt_hash,
            )
        return QuestionRunResult(answer=final.submission, steps_executed=step_counter["count"])

    def _make_ask_bot_question_tool(
        self,
        *,
        bot_grant: BotSessionGrant,
        bot_runner: BotRunner,
        facts: list[BotAnswerFactInput],
        default_invoice_id: str | None,
        purchase_order_id: str | None = None,
        parent_span_id: str | None = None,
    ) -> StructuredTool:
        bound_grant = bot_grant

        async def _ask_bot(
            invoice_id: str | None = None,
            focus: list[str] | None = None,
            question_code: str | None = None,
        ) -> str:
            query = BotQueryInput(
                invoice_id=invoice_id or default_invoice_id, focus=focus, question_code=question_code
            )
            try:
                answer = await bot_runner.run_question(
                    bound_grant,
                    query,
                    question_prompt=self._bot_question_prompt,
                    purchase_order_id=purchase_order_id,
                    parent_span_id=parent_span_id,
                )
            except (ToolNotGrantedError, KillSwitchActiveError) as exc:
                return json.dumps({"error": exc.code})
            verified = [
                BotAnswerFactInput(key=f.key.value, value=f.value, tool_call_id=f.tool_call_id)
                for f in answer.facts
                if f.verified
            ]
            facts.extend(verified)
            # Dual LLM: only structured, core-verified facts and reason codes reach the supervisor.
            return json.dumps(
                {
                    "bot_id": answer.bot_id,
                    "facts": [f.model_dump(mode="json") for f in verified],
                    "reason_codes": [c.value for c in answer.reason_codes],
                },
                ensure_ascii=False,
                sort_keys=True,
            )

        return StructuredTool.from_function(
            coroutine=_ask_bot,
            name=ask_tool_name(bot_grant.bot_id),
            description=bot_grant.description or bot_grant.manifest.description,
            args_schema=BotQueryInput,
        )


def _citation_sources(
    supervisor_tool_calls: list[RecordedToolCall], facts: list[BotAnswerFactInput]
) -> dict[str, Any]:
    """What the supervisor actually received: projected trusted tool outputs and verified bot facts."""
    sources: dict[str, Any] = {
        call.tool_call_id: call.data
        for call in supervisor_tool_calls
        if call.tool_call_id and call.error_code is None and call.provenance == Provenance.trusted
    }
    for fact in facts:
        sources.setdefault(fact.tool_call_id, []).append(fact.value)
    return sources
