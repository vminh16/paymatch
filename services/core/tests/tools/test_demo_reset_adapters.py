"""HTTP adapters used by POST /m/demo:reset send the contract body and treat anything else as failure."""

import json

import httpx
import pytest

from core.tools.adapters.http_gate import HttpGateAdapter
from core.tools.adapters.http_sim_world import HttpSimWorldAdapter
from core.tools.ports import UpstreamToolError


def test_gate_reset_demo_posts_with_service_key_and_requires_204() -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, request.headers.get("X-Service-Key")))
        return httpx.Response({1: 204, 2: 409}.get(len(seen), 404))

    gate = HttpGateAdapter("http://gate.test/gate", "mkey", client=httpx.Client(transport=httpx.MockTransport(handler)))
    gate.reset_demo()
    assert seen == [("POST", "/gate/demo:reset", "mkey")]
    with pytest.raises(UpstreamToolError) as busy:
        gate.reset_demo()
    assert busy.value.code == "INVALID_STATE"
    with pytest.raises(UpstreamToolError) as other:
        gate.reset_demo()
    assert other.value.code == "UPSTREAM_UNAVAILABLE"


def test_sim_reset_sends_empty_inbox_flag() -> None:
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"loaded_at": "2026-11-26T08:00:00+07:00", "counts": {"scenarios": 49}})

    sim = HttpSimWorldAdapter("http://sim.test/sim", "k", client=httpx.Client(transport=httpx.MockTransport(handler)))
    sim.reset_scenario(dataset="demo", seed=42, empty_inbox=True)
    assert bodies == [{"dataset": "demo", "seed": 42, "empty_inbox": True}]


def test_sim_living_reset_explicitly_opts_in_without_changing_default_request() -> None:
    import httpx
    from core.tools.adapters.http_sim_world import HttpSimWorldAdapter

    bodies = []
    def respond(request):
        import json
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={'counts': {'living_documents': 18}})
    sim = HttpSimWorldAdapter('http://sim.test/sim', 'key', client=httpx.Client(transport=httpx.MockTransport(respond)))
    sim.reset_scenario(empty_inbox=True, living_demo=True)
    assert bodies == [{'dataset': 'demo', 'seed': 42, 'empty_inbox': True, 'living_demo': True}]
