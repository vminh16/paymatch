"""LLM adapter for an OpenAI-compatible Chat Completions endpoint (agent-runtime.md §7).

Base URL and key come from env; the model name, max tokens and timeout come from ModelConfig.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from copy import copy
from typing import Any

import httpx
from paymatch_contracts.schemas.model_config_schema import ModelConfig

from agent_runtime.domain.models import LLMMessage, LLMResponse, LLMToolCall, LLMToolSchema

from .port import LLMError


class OpenAICompatLLM:
    """Calls `POST {base_url}/chat/completions` with tools and an optional JSON-schema response format."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        max_tokens: int,
        timeout_s: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("OpenAICompatLLM needs an API key (LLM_API_KEY)")
        self._model = model
        self._max_tokens = max_tokens
        self._timeout_s = timeout_s
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout_s,
            transport=transport,
        )

    def with_model_config(self, config: ModelConfig) -> OpenAICompatLLM:
        session_adapter = copy(self)
        session_adapter._model = config.primary_model
        session_adapter._max_tokens = config.max_tokens
        session_adapter._timeout_s = config.timeout_s
        return session_adapter

    async def aclose(self) -> None:
        await self._client.aclose()

    async def complete(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[LLMToolSchema] | None = None,
        schema: dict[str, Any] | None = None,
    ) -> LLMResponse:
        body: dict[str, Any] = {
            "model": self._model,
            "messages": [_to_wire(m) for m in messages],
            "max_completion_tokens": self._max_tokens,
        }
        if tools:
            body["tools"] = [
                {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}
                for t in tools
            ]
        if schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "output", "schema": schema, "strict": True},
            }
        try:
            resp = await self._client.post("/chat/completions", json=body, timeout=self._timeout_s)
        except httpx.HTTPError as exc:
            raise LLMError(f"LLM request failed: {type(exc).__name__}: {exc}") from exc
        if resp.status_code >= 400:
            raise LLMError(f"LLM HTTP {resp.status_code}: {resp.text[:300]}")
        return _from_wire(resp.json(), parse_json=schema is not None)


def _to_wire(m: LLMMessage) -> dict[str, Any]:
    if m.role == "tool":
        return {"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content}
    wire: dict[str, Any] = {"role": m.role, "content": m.content}
    if m.tool_calls:
        wire["content"] = m.content or None
        wire["tool_calls"] = [
            {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.arguments, ensure_ascii=False)}}
            for c in m.tool_calls
        ]
    return wire


def _from_wire(data: dict[str, Any], *, parse_json: bool) -> LLMResponse:
    try:
        msg = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"LLM response has no choices[0].message: {str(data)[:300]}") from exc
    calls = []
    for c in msg.get("tool_calls") or []:
        try:
            args = json.loads(c["function"].get("arguments") or "{}")
        except json.JSONDecodeError as exc:
            raise LLMError(f"Tool call {c['function'].get('name')} has non-JSON arguments") from exc
        calls.append(LLMToolCall(id=c["id"], name=c["function"]["name"], arguments=args if isinstance(args, dict) else {}))
    content = msg.get("content")
    parsed = None
    if parse_json and content and not calls:
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            parsed = None  # caller validates and retries on its own (runner.py)
    return LLMResponse(content=content, tool_calls=calls, parsed=parsed, model=data.get("model") or "unknown")
