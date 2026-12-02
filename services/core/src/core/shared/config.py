"""Environment-driven settings for core processes (no hard-coded URLs/keys/limits)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_SEED_DIR = (
    Path(__file__).resolve().parents[5] / "services" / "sim-world" / "data" / "demo" / "core_seed"
)


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class CoreSettings:
    database_url: str = ""
    demo_reset_database_url: str | None = None
    sim_url: str = "http://localhost:8200/sim"
    gate_url: str = "http://localhost:8100/gate"
    demo_mode: bool = False
    # Demo reset waits this long for a table lock held by core-worker before retrying (DEMO_RESET_LOCK_TIMEOUT_MS).
    demo_reset_lock_timeout_ms: int = 5000
    demo_reset_core_attempts: int = 4
    sim_core_service_key: str = ""
    gate_core_service_key: str = ""
    internal_agent_service_key: str = ""
    internal_sim_webhook_key: str = ""
    tenant_ref_hmac_secret: str = "dev-tenant-ref-hmac-secret"
    identity_jwt_issuer: str = "sim-world"
    seed_dir: Path = DEFAULT_SEED_DIR
    capability_signing_key_pem: str | None = None
    session_signing_key_pem: str | None = None
    merchant_port: int = 8001
    console_port: int = 8002
    console_metrics_window_days: int = 30
    internal_port: int = 8003
    worker_poll_interval_s: float = 2.0
    job_lease_seconds: int = 120
    # Wall-clock budget per agent task (seconds); real LLM calls take 5-20 s each (decision 28/11/2026).
    task_budget_seconds: dict[str, int] = field(default_factory=lambda: {"investigate_invoice": 300, "question": 120, "report": 180})
    max_concurrent_jobs_per_tenant: int = 12
    session_ttl_seconds: int = 43200  # 12h
    sse_replay_window_seconds: int = 600  # 10 min
    sse_poll_interval_s: float = 0.25
    sse_keepalive_interval_s: float = 15.0
    sse_max_idle_seconds: float | None = 300.0
    max_invoice_bytes: int = 5 * 1024 * 1024  # 5 MiB
    max_xml_elements: int = 10_000
    utility_outlier_ratio: str = "1.5"
    money_max_range_days: int = 366
    default_due_days: int = 7
    approval_preview_ttl_seconds: int = 300
    gate_eval_budget_seconds: float = 3.5
    gate_eval_max_concurrency: int = 8
    sim_source_max_pages: int = 100
    trace_metadata_retention_days: int = 30
    trace_read_audit_retention_days: int = 90
    trace_retention_batch_size: int = 500
    trace_max_events_per_batch: int = 100
    professional_prompt_enabled: bool = False
    professional_prompt_max_skills: int = 5
    question_context_enabled: bool = False
    question_history_max_messages: int = 12
    question_history_max_chars: int = 8000
    question_max_turn_refs: int = 10
    memory_enabled: bool = False
    memory_default_ttl_days: int = 180
    memory_max_ttl_days: int = 365
    memory_proposal_ttl_days: int = 30
    memory_max_content_chars: int = 500
    memory_list_default_limit: int = 50
    memory_list_max_limit: int = 200
    memory_agent_enabled: bool = False
    memory_max_references: int = 5

    @classmethod
    def from_env(cls) -> CoreSettings:
        db_url = os.getenv("DATABASE_URL", "").strip()
        if not db_url:
            raise RuntimeError(
                "DATABASE_URL must be explicitly configured with a least-privilege role DSN (no bootstrap default)."
            )
        demo_mode = _parse_bool(os.getenv("DEMO_MODE"), default=False)
        # I7: never load demo_reset credentials when DEMO_MODE is false
        demo_reset_dsn = (os.getenv("DEMO_RESET_DATABASE_URL") or "").strip() or None if demo_mode else None
        seed_raw = os.getenv("CORE_SEED_DIR")
        seed_dir = Path(seed_raw).resolve() if seed_raw else DEFAULT_SEED_DIR
        sse_max_raw = os.getenv("SSE_MAX_IDLE_SECONDS")
        return cls(
            database_url=db_url,
            console_metrics_window_days=max(1, int(os.getenv("CONSOLE_METRICS_WINDOW_DAYS", "30"))),
            demo_reset_database_url=demo_reset_dsn,
            sim_url=os.getenv("SIM_URL", "http://localhost:8200/sim").rstrip("/"),
            gate_url=os.getenv("GATE_URL", "http://localhost:8100/gate").rstrip("/"),
            demo_mode=demo_mode,
            demo_reset_lock_timeout_ms=int(os.getenv("DEMO_RESET_LOCK_TIMEOUT_MS", "5000")),
            demo_reset_core_attempts=int(os.getenv("DEMO_RESET_CORE_ATTEMPTS", "4")),
            sim_core_service_key=os.getenv("SIM_CORE_SERVICE_KEY", ""),
            gate_core_service_key=os.getenv("GATE_CORE_SERVICE_KEY", ""),
            internal_agent_service_key=os.getenv("INTERNAL_AGENT_SERVICE_KEY", ""),
            internal_sim_webhook_key=os.getenv("SIM_WEBHOOK_SERVICE_KEY", ""),
            tenant_ref_hmac_secret=os.getenv("TENANT_REF_HMAC_SECRET", "dev-tenant-ref-hmac-secret"),
            identity_jwt_issuer=os.getenv("IDENTITY_JWT_ISSUER", "sim-world"),
            seed_dir=seed_dir,
            capability_signing_key_pem=os.getenv("CAPABILITY_SIGNING_KEY_PEM") or None,
            session_signing_key_pem=os.getenv("SESSION_SIGNING_KEY_PEM") or None,
            merchant_port=int(os.getenv("MERCHANT_PORT", "8001")),
            console_port=int(os.getenv("CONSOLE_PORT", "8002")),
            internal_port=int(os.getenv("INTERNAL_PORT", "8003")),
            worker_poll_interval_s=float(os.getenv("WORKER_POLL_INTERVAL_S", "2.0")),
            job_lease_seconds=int(os.getenv("JOB_LEASE_SECONDS", "120")),
            task_budget_seconds={
                "investigate_invoice": int(os.getenv("BUDGET_INVESTIGATE_INVOICE_SECONDS", "300")),
                "question": int(os.getenv("BUDGET_QUESTION_SECONDS", "120")),
                "report": int(os.getenv("BUDGET_REPORT_SECONDS", "180")),
            },
            max_concurrent_jobs_per_tenant=int(os.getenv("MAX_CONCURRENT_JOBS_PER_TENANT", "12")),
            session_ttl_seconds=int(os.getenv("SESSION_TTL_SECONDS", "43200")),
            sse_replay_window_seconds=int(os.getenv("SSE_REPLAY_WINDOW_SECONDS", "600")),
            sse_poll_interval_s=float(os.getenv("SSE_POLL_INTERVAL_S", "0.25")),
            sse_keepalive_interval_s=float(os.getenv("SSE_KEEPALIVE_INTERVAL_S", "15.0")),
            sse_max_idle_seconds=float(sse_max_raw) if sse_max_raw else 300.0,
            max_invoice_bytes=int(os.getenv("MAX_INVOICE_BYTES", str(5 * 1024 * 1024))),
            max_xml_elements=int(os.getenv("MAX_XML_ELEMENTS", "10000")),
            utility_outlier_ratio=os.getenv("UTILITY_OUTLIER_RATIO", "1.5"),
            money_max_range_days=int(os.getenv("MONEY_MAX_RANGE_DAYS", "366")),
            default_due_days=int(os.getenv("DEFAULT_DUE_DAYS", "7")),
            approval_preview_ttl_seconds=int(os.getenv("APPROVAL_PREVIEW_TTL_SECONDS", "300")),
            gate_eval_budget_seconds=float(os.getenv("GATE_EVAL_BUDGET_SECONDS", "3.5")),
            gate_eval_max_concurrency=max(1, int(os.getenv("GATE_EVAL_MAX_CONCURRENCY", "8"))),
            sim_source_max_pages=max(1, int(os.getenv("SIM_SOURCE_MAX_PAGES", "100"))),
            trace_metadata_retention_days=max(1, int(os.getenv("TRACE_METADATA_RETENTION_DAYS", "30"))),
            trace_read_audit_retention_days=max(1, int(os.getenv("TRACE_READ_AUDIT_RETENTION_DAYS", "90"))),
            trace_retention_batch_size=max(1, int(os.getenv("TRACE_RETENTION_BATCH_SIZE", "500"))),
            trace_max_events_per_batch=max(1, int(os.getenv("TRACE_MAX_EVENTS_PER_BATCH", "100"))),
            professional_prompt_enabled=_parse_bool(os.getenv("PROFESSIONAL_PROMPT_ENABLED")),
            professional_prompt_max_skills=min(32, max(1, int(os.getenv("PROFESSIONAL_PROMPT_MAX_SKILLS", "5")))),
            question_context_enabled=_parse_bool(os.getenv("QUESTION_CONTEXT_ENABLED")),
            question_history_max_messages=max(2, int(os.getenv("QUESTION_HISTORY_MAX_MESSAGES", "12"))),
            question_history_max_chars=max(2000, int(os.getenv("QUESTION_HISTORY_MAX_CHARS", "8000"))),
            question_max_turn_refs=max(2, int(os.getenv("QUESTION_MAX_TURN_REFS", "10"))),
            memory_enabled=_parse_bool(os.getenv("MEMORY_ENABLED")),
            memory_default_ttl_days=max(1, int(os.getenv("MEMORY_DEFAULT_TTL_DAYS", "180"))),
            memory_max_ttl_days=max(1, int(os.getenv("MEMORY_MAX_TTL_DAYS", "365"))),
            memory_proposal_ttl_days=max(1, int(os.getenv("MEMORY_PROPOSAL_TTL_DAYS", "30"))),
            memory_max_content_chars=min(500, max(1, int(os.getenv("MEMORY_MAX_CONTENT_CHARS", "500")))),
            memory_list_default_limit=max(1, int(os.getenv("MEMORY_LIST_DEFAULT_LIMIT", "50"))),
            memory_list_max_limit=max(1, int(os.getenv("MEMORY_LIST_MAX_LIMIT", "200"))),
            memory_agent_enabled=_parse_bool(os.getenv("MEMORY_AGENT_ENABLED")),
            memory_max_references=min(20, max(1, int(os.getenv("MEMORY_MAX_REFERENCES", "5")))),
        )
