"""OpenAICompatLLM against a fake Chat Completions server (no network)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from paymatch_contracts.schemas.model_config_schema import ModelConfig

from agent_runtime.domain.models import LLMMessage, LLMToolCall, LLMToolSchema
from agent_runtime.llm.openai_compat import OpenAICompatLLM
from agent_runtime.llm.port import LLMError


def _llm(handler) -> OpenAICompatLLM:
    return OpenAICompatLLM(
        base_url="https://llm.test/v1/", api_key="k", model="m-1", max_tokens=99, timeout_s=5,
        transport=httpx.MockTransport(handler),
    )


def _reply(message: dict[str, Any]) -> httpx.Response:
    return httpx.Response(200, json={"model": "m-1-2026", "choices": [{"message": message}]})


def test_tool_round_trip_and_request_shape() -> None:
    seen: list[dict[str, Any]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        assert str(req.url) == "https://llm.test/v1/chat/completions"
        assert req.headers["authorization"] == "Bearer k"
        seen.append(json.loads(req.content))
        return _reply({"content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "price_check", "arguments": '{"sku": "COF-ROB-1KG"}'}}
        ]})

    history = [
        LLMMessage(role="system", content="sys"),
        LLMMessage(role="assistant", tool_calls=[LLMToolCall(id="c0", name="invoices", arguments={"q": "Cà phê"})]),
        LLMMessage(role="tool", tool_call_id="c0", content='{"ok": true}'),
    ]
    tool = LLMToolSchema(name="price_check", description="d", parameters={"type": "object", "properties": {}})
    resp = asyncio.run(_llm(handler).complete(history, tools=[tool]))

    assert resp.tool_calls == [LLMToolCall(id="c1", name="price_check", arguments={"sku": "COF-ROB-1KG"})]
    assert resp.model == "m-1-2026"
    body = seen[0]
    assert body["model"] == "m-1" and body["max_completion_tokens"] == 99
    assert body["tools"][0]["function"]["name"] == "price_check"
    assert body["messages"][1]["tool_calls"][0]["function"]["arguments"] == '{"q": "Cà phê"}'
    assert body["messages"][2] == {"role": "tool", "tool_call_id": "c0", "content": '{"ok": true}'}
    assert "response_format" not in body


def test_schema_sets_response_format_and_parses_json() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert json.loads(req.content)["response_format"]["type"] == "json_schema"
        return _reply({"content": '{"severity": "green"}'})

    resp = asyncio.run(_llm(handler).complete([LLMMessage(role="user", content="x")], schema={"type": "object"}))
    assert resp.parsed == {"severity": "green"}


def test_pinned_config_is_local_to_attempt() -> None:
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        seen.append((body["model"], body["max_completion_tokens"], req.extensions["timeout"]["read"]))
        return _reply({"content": "ok"})

    async def complete() -> None:
        original = _llm(handler)
        config = ModelConfig.model_validate({
            "purpose": "bot", "primary_model": "pinned", "fallback_model": "fallback",
            "max_tokens": 88, "timeout_s": 2, "etag": '"mcfg_bot:v2"',
        })
        try:
            await original.with_model_config(config).complete([])
            await original.complete([])
        finally:
            await original.aclose()

    asyncio.run(complete())
    assert seen == [("pinned", 88, 2), ("m-1", 99, 5)]


@pytest.mark.parametrize(
    "handler",
    [
        lambda req: httpx.Response(401, json={"error": "Missing API key"}),
        lambda req: httpx.Response(503, text="busy"),
        lambda req: httpx.Response(200, json={"choices": []}),
        lambda req: _reply({"tool_calls": [{"id": "c", "function": {"name": "t", "arguments": "{not json"}}]}),
        lambda req: (_ for _ in ()).throw(httpx.ConnectTimeout("slow")),
    ],
    ids=["401", "503", "no-choices", "bad-tool-args", "timeout"],
)
def test_provider_failures_raise_llm_error(handler) -> None:
    with pytest.raises(LLMError):
        asyncio.run(_llm(handler).complete([LLMMessage(role="user", content="x")]))


def test_missing_key_fails_fast() -> None:
    with pytest.raises(ValueError):
        OpenAICompatLLM(base_url="https://llm.test/v1", api_key="", model="m", max_tokens=1, timeout_s=1)
