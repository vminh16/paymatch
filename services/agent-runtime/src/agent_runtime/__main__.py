"""CLI entrypoint for agent-worker (reads all configuration from environment variables)."""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import socket
from collections.abc import Mapping
from dataclasses import replace

from agent_runtime.adapters.internal_api_http import HttpInternalApiClient
from agent_runtime.domain.budgets import (
    BOT_MAX_STEPS,
    BOT_TIMEOUT_S,
    HEARTBEAT_INTERVAL_S,
    TOOL_INVOKE_MAX_RETRIES_5XX,
    TOOL_INVOKE_TIMEOUT_S,
    RuntimeConfig,
)
from agent_runtime.llm.openai_compat import OpenAICompatLLM
from agent_runtime.llm.port import LLM
from agent_runtime.llm.replay import ReplayLLM
from agent_runtime.session.worker import AgentWorker
from paymatch_contracts.internal import TaskType

logger = logging.getLogger(__name__)


def build_config_from_env() -> RuntimeConfig:
    """Build RuntimeConfig from environment variables (no hard-coded URLs/keys/models)."""
    return RuntimeConfig(
        worker_id=os.environ.get("WORKER_ID", f"agent-worker-{socket.gethostname()}"),
        bot_max_steps=int(os.environ.get("BOT_MAX_STEPS", str(BOT_MAX_STEPS))),
        bot_timeout_s=float(os.environ.get("BOT_TIMEOUT_S", str(BOT_TIMEOUT_S))),
        heartbeat_interval_s=float(
            os.environ.get("HEARTBEAT_INTERVAL_S", str(HEARTBEAT_INTERVAL_S))
        ),
        tool_invoke_timeout_s=float(
            os.environ.get("TOOL_INVOKE_TIMEOUT_S", str(TOOL_INVOKE_TIMEOUT_S))
        ),
        tool_invoke_max_retries_5xx=int(
            os.environ.get("TOOL_INVOKE_MAX_RETRIES_5XX", str(TOOL_INVOKE_MAX_RETRIES_5XX))
        ),
        default_brief_model=os.environ.get("DEFAULT_BRIEF_MODEL", "unconfigured-brief-model"),
        poll_interval_s=float(os.environ.get("POLL_INTERVAL_S", "1.0")),
        trace_events_enabled=os.environ.get("TRACE_EVENTS_ENABLED", "false").strip().lower()
        in {"1", "true", "yes", "on"},
        trace_events_timeout_s=float(os.environ.get("TRACE_EVENTS_TIMEOUT_S", "1")),
    )


async def _run_main() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
    internal_url = os.environ["CORE_INTERNAL_URL"]
    service_key = os.environ["AGENT_SERVICE_KEY"]
    llm_mode = os.environ.get("LLM_MODE", "replay")
    if llm_mode not in ("replay", "live", "record"):
        raise RuntimeError(f"Unsupported LLM_MODE={llm_mode!r}; use replay, live or record.")

    config = build_config_from_env()
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)

    async with HttpInternalApiClient(
        base_url=internal_url,
        service_key=service_key,
        tool_timeout_s=config.tool_invoke_timeout_s,
        tool_retries_5xx=config.tool_invoke_max_retries_5xx,
    ) as api:
        llm = await _build_llm(llm_mode, api)
        workers = build_workers(api=api, llm=llm, config=config, llm_mode=llm_mode, env=os.environ)
        logger.info("Starting %d agent worker slots", len(workers))
        await asyncio.gather(*(w.run_forever(stop_event=stop_event) for w in workers))


def build_workers(
    *, api: HttpInternalApiClient, llm: LLM, config: RuntimeConfig, llm_mode: str, env: Mapping[str, str]
) -> list[AgentWorker]:
    """Slots that claim jobs concurrently: some take any job, some only questions.

    The question-only slots keep chat answers fast while a batch of invoices is being investigated.
    Each slot has its own worker_id because job leases are fenced by it. Record mode writes one
    cassette file, so it runs a single slot. Keep the total below the core's per-tenant job cap.
    """
    if llm_mode == "record":
        return [AgentWorker(api=api, llm=llm, config=config)]
    general = max(1, int(env.get("AGENT_WORKER_SLOTS", "10")))
    questions = max(0, int(env.get("AGENT_QUESTION_SLOTS", "1")))

    def slot(index: int, task_types: list[TaskType] | None = None) -> AgentWorker:
        own = replace(config, worker_id=f"{config.worker_id}-{index}")
        return AgentWorker(api=api, llm=llm, config=own, task_types=task_types)

    return [slot(i) for i in range(general)] + [slot(general + i, [TaskType.question]) for i in range(questions)]


async def _build_llm(mode: str, api: HttpInternalApiClient) -> LLM:
    """replay: cassette only; live: provider; record: provider, every answer saved to the cassette."""
    if mode == "replay":
        return ReplayLLM.from_file(os.environ["LLM_CASSETTE_PATH"])
    # shortcut: one model (purpose=bot) and one key for every bot and the brief; per-bot keys and
    # fallback_model are not wired yet. Upgrade when bots need different models or quotas.
    configs = {c.purpose.value: c for c in await api.list_model_configs()}
    cfg = configs.get("bot") or configs["brief"]
    live = OpenAICompatLLM(
        base_url=os.environ["LLM_BASE_URL"],
        api_key=os.environ.get("LLM_API_KEY", ""),
        model=cfg.primary_model,
        max_tokens=cfg.max_tokens,
        timeout_s=float(cfg.timeout_s),
    )
    if mode == "record":
        return ReplayLLM.record_to_file(os.environ["LLM_CASSETTE_PATH"], upstream=live)
    return live


def main() -> None:
    asyncio.run(_run_main())


if __name__ == "__main__":
    main()
