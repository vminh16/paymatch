"""Thin LangChain tool wrappers around POST /internal/tools/{id}:invoke."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from langchain_core.tools import StructuredTool
from paymatch_contracts.internal import (
    Provenance,
    ToolDefinition,
    TraceErrorCode,
    TraceSpanKind,
    TraceSpanName,
    TraceSpanStatus,
)

from agent_runtime.domain.models import RecordedToolCall
from agent_runtime.domain.safety import (
    format_tool_result_block,
    project_supervisor_tool_output,
    sanitize_supervisor_error_code,
)
from agent_runtime.session.port import (
    InternalApiClient,
    InternalApiError,
    KillSwitchActiveError,
    LeaseLostError,
    ToolNotGrantedError,
)
from agent_runtime.session.token_store import TokenStore
from agent_runtime.session.tracing import TraceEmitter

ToolCalledCallback = Callable[[str], Awaitable[None]]

_RESERVED_REDIRECT_ARGS: frozenset[str] = frozenset({"_tid", "tool_id"})


def _supervisor_redacted_block(tool_id: str, code: str, evidence_ref: str = "error") -> str:
    """Supervisor boundary: never forward untrusted data or error.detail; map unknown codes to TOOL_ERROR."""
    safe_code = sanitize_supervisor_error_code(code)
    return format_tool_result_block(
        tool_id=tool_id,
        provenance=Provenance.trusted,
        evidence_ref=evidence_ref,
        payload={
            "code": safe_code,
            "severity": "yellow",
            "reason_codes": [],
        },
    )


async def invoke_internal_tool_safe(
    *,
    api: InternalApiClient,
    token_store: TokenStore,
    holder: str,
    tool_id: str,
    tool_input: dict[str, Any],
    recorded_calls: list[RecordedToolCall],
    on_tool_called: ToolCalledCallback | None = None,
    supervisor_boundary: bool = False,
    invoice_id: str | None = None,
    trace: TraceEmitter | None = None,
    parent_span_id: str | None = None,
    bot_version: int | None = None,
) -> str:
    """Invoke a single internal-api tool using holder's capability token.

    - Re-raises LeaseLostError immediately (worker must halt).
    - Surfaces 403 TOOL_NOT_GRANTED, 423 KILL_SWITCH_ACTIVE, and other tool errors as a
      provenance-labelled ToolResult error payload so the bot records yellow (never green).
    - When `supervisor_boundary=True`:
      * NEVER forwards data whose actual provenance is `untrusted` or any `error.detail` text.
      * Maps any error code outside the contract enum to safe constant `TOOL_ERROR`.
      * Projects trusted tool output through its contract `<ToolId>Output` schema, recursively
        dropping any nested `untrusted` fields/objects.
    """
    if on_tool_called is not None:
        await on_tool_called(tool_id)

    span = (
        await trace.start_span(
            kind=TraceSpanKind.tool,
            name=TraceSpanName.tool_invoke,
            parent_span_id=parent_span_id,
            bot_id=holder if holder != "supervisor" else "chief-accountant",
            bot_version=bot_version,
            tool_id=tool_id,
        )
        if trace is not None
        else None
    )

    try:
        result = await api.invoke_tool(
            tool_id,
            token_store.get(holder),
            tool_input,
            invoice_id=invoice_id,
            trace_span_id=span.span_id if span is not None else None,
            trace_parent_span_id=parent_span_id,
        )
    except LeaseLostError:
        if trace is not None and span is not None:
            try:
                await trace.end_span(span, status=TraceSpanStatus.denied, error_code=TraceErrorCode.LEASE_LOST)
            except LeaseLostError:
                pass
        raise
    except (ToolNotGrantedError, KillSwitchActiveError, InternalApiError) as exc:
        if trace is not None and span is not None:
            is_denied = isinstance(exc, (ToolNotGrantedError, KillSwitchActiveError)) or exc.status_code in {403, 423}
            await trace.end_span(
                span,
                status=TraceSpanStatus.denied if is_denied else TraceSpanStatus.error,
                error_code=exc.code,
            )
        recorded_calls.append(
            RecordedToolCall(
                tool_call_id=None,
                tool_id=tool_id,
                provenance=Provenance.trusted,
                data={},
                error_code=exc.code,
                error_detail=exc.detail,
            )
        )
        if supervisor_boundary:
            return _supervisor_redacted_block(tool_id, exc.code)
        return format_tool_result_block(
            tool_id=tool_id,
            provenance=Provenance.trusted,
            evidence_ref="error",
            payload={
                "data": {},
                "error": {"code": exc.code, "detail": exc.detail},
            },
        )

    prov = Provenance(result.provenance.value)
    err_code = result.error.code.value if result.error is not None else None
    err_detail = result.error.detail if result.error is not None else None

    if trace is not None and span is not None:
        await trace.end_span(
            span,
            status=TraceSpanStatus.error if err_code is not None else TraceSpanStatus.ok,
            error_code=err_code,
            tool_call_id=result.evidence_ref,
            provenance=prov,
        )

    if supervisor_boundary:
        if prov == Provenance.untrusted:
            recorded_calls.append(
                RecordedToolCall(
                    tool_call_id=result.evidence_ref,
                    tool_id=tool_id,
                    provenance=Provenance.untrusted,
                    data={},
                    error_code="UNTRUSTED_DATA_BLOCKED",
                    error_detail=None,
                )
            )
            return _supervisor_redacted_block(
                tool_id,
                "UNTRUSTED_DATA_BLOCKED",
                evidence_ref=result.evidence_ref,
            )
        if err_code is not None:
            safe_code = sanitize_supervisor_error_code(err_code)
            recorded_calls.append(
                RecordedToolCall(
                    tool_call_id=result.evidence_ref,
                    tool_id=tool_id,
                    provenance=prov,
                    data={},
                    error_code=safe_code,
                    error_detail=None,
                )
            )
            return _supervisor_redacted_block(
                tool_id,
                safe_code,
                evidence_ref=result.evidence_ref,
            )
        try:
            projected_data = project_supervisor_tool_output(tool_id, result.data)
        except ValueError:
            recorded_calls.append(
                RecordedToolCall(
                    tool_call_id=result.evidence_ref,
                    tool_id=tool_id,
                    provenance=prov,
                    data={},
                    error_code="TOOL_ERROR",
                    error_detail=None,
                )
            )
            return _supervisor_redacted_block(
                tool_id,
                "TOOL_ERROR",
                evidence_ref=result.evidence_ref,
            )
        recorded_calls.append(
            RecordedToolCall(
                tool_call_id=result.evidence_ref,
                tool_id=tool_id,
                provenance=Provenance.trusted,
                data=projected_data,
                error_code=None,
                error_detail=None,
            )
        )
        return format_tool_result_block(
            tool_id=tool_id,
            provenance=Provenance.trusted,
            evidence_ref=result.evidence_ref,
            payload={
                "data": projected_data,
                "evidence_ref": result.evidence_ref,
                "error": None,
            },
        )

    recorded_calls.append(
        RecordedToolCall(
            tool_call_id=result.evidence_ref,
            tool_id=tool_id,
            provenance=prov,
            data=result.data,
            error_code=err_code,
            error_detail=err_detail,
        )
    )
    payload: dict[str, Any] = {
        "data": result.data,
        "evidence_ref": result.evidence_ref,
        "error": (
            {"code": err_code, "detail": err_detail}
            if result.error is not None
            else None
        ),
    }
    return format_tool_result_block(
        tool_id=tool_id,
        provenance=prov,
        evidence_ref=result.evidence_ref,
        payload=payload,
    )


def _make_tool_coroutine(
    *,
    bound_tool_id: str,
    allowed_schema_keys: frozenset[str],
    api: InternalApiClient,
    token_store: TokenStore,
    holder: str,
    recorded_calls: list[RecordedToolCall],
    on_tool_called: ToolCalledCallback | None,
    supervisor_boundary: bool,
    invoice_id: str | None,
    purchase_order_id: str | None,
    trace: TraceEmitter | None = None,
    parent_span_id: str | None = None,
    bot_version: int | None = None,
) -> Callable[..., Awaitable[str]]:
    """Bind `bound_tool_id` strictly in a closure (never in tool kwargs) and reject redirect args."""
    forbidden_keys = _RESERVED_REDIRECT_ARGS - allowed_schema_keys

    async def _call_tool(**kwargs: Any) -> str:
        bad_keys = sorted(forbidden_keys & set(kwargs.keys()))
        if bad_keys:
            detail = f"Rejected forbidden argument(s): {', '.join(bad_keys)}"
            if trace is not None:
                await trace.emit_local_denial(
                    parent_span_id=parent_span_id,
                    bot_id=holder if holder != "supervisor" else "chief-accountant",
                    bot_version=bot_version,
                    tool_id=bound_tool_id,
                    error_code=TraceErrorCode.INVALID_INPUT,
                )
            recorded_calls.append(
                RecordedToolCall(
                    tool_call_id=None,
                    tool_id=bound_tool_id,
                    provenance=Provenance.trusted,
                    data={},
                    error_code="INVALID_INPUT",
                    error_detail=detail,
                )
            )
            if supervisor_boundary:
                return _supervisor_redacted_block(bound_tool_id, "INVALID_INPUT")
            return format_tool_result_block(
                tool_id=bound_tool_id,
                provenance=Provenance.trusted,
                evidence_ref="error",
                payload={"data": {}, "error": {"code": "INVALID_INPUT", "detail": detail}},
            )
        tool_input = dict(kwargs)
        if purchase_order_id and bound_tool_id in {"purchase_orders", "goods_receipts", "payables_ledger", "invoices"}:
            tool_input["purchase_order_id"] = purchase_order_id
        return await invoke_internal_tool_safe(
            api=api,
            token_store=token_store,
            holder=holder,
            tool_id=bound_tool_id,
            tool_input=tool_input,
            recorded_calls=recorded_calls,
            on_tool_called=on_tool_called,
            supervisor_boundary=supervisor_boundary,
            invoice_id=invoice_id,
            trace=trace,
            parent_span_id=parent_span_id,
            bot_version=bot_version,
        )

    return _call_tool


def build_internal_tools(
    *,
    api: InternalApiClient,
    token_store: TokenStore,
    holder: str,
    tool_definitions: Sequence[ToolDefinition],
    recorded_calls: list[RecordedToolCall],
    on_tool_called: ToolCalledCallback | None = None,
    supervisor_boundary: bool = False,
    invoice_id: str | None = None,
    purchase_order_id: str | None = None,
    trace: TraceEmitter | None = None,
    parent_span_id: str | None = None,
    bot_version: int | None = None,
) -> list[StructuredTool]:
    """Create thin LangChain StructuredTool wrappers for each granted ToolDefinition.

    `invoice_id` (question jobs) is fixed by code, never a model argument; core verifies it on every call.
    """
    lc_tools: list[StructuredTool] = []

    for tool_def in tool_definitions:
        tid = tool_def.tool_id
        schema = tool_def.input_schema or {"type": "object", "properties": {}}
        if "type" not in schema:
            schema = {"type": "object", **schema}
        props = schema.get("properties")
        allowed_keys = frozenset(props.keys()) if isinstance(props, dict) else frozenset()

        coro = _make_tool_coroutine(
            bound_tool_id=tid,
            allowed_schema_keys=allowed_keys,
            api=api,
            token_store=token_store,
            holder=holder,
            recorded_calls=recorded_calls,
            on_tool_called=on_tool_called,
            supervisor_boundary=supervisor_boundary,
            invoice_id=invoice_id,
            purchase_order_id=purchase_order_id,
            trace=trace,
            parent_span_id=parent_span_id,
            bot_version=bot_version,
        )
        lc_tools.append(
            StructuredTool.from_function(
                coroutine=coro,
                name=tid,
                description=tool_def.description,
                args_schema=schema,
            )
        )

    return lc_tools
