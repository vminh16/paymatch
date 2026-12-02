"""Safety guards preventing live eval from accidentally targeting non-demo environments."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import httpx

from .catalog import load_demo_manifest, load_demo_tenants
from .redaction import redact_text
from .runners.base import RunnerExecutionError

LOOPBACK_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1"})


class DemoGuardError(RunnerExecutionError):
    """Raised when a live eval target fails demo-environment verification."""

    def __init__(self, error_kind: str, message: str) -> None:
        super().__init__(error_kind, redact_text(message))


def normalize_api_base(url: str, suffix: str) -> str:
    """Normalize a base URL so it ends with the expected API prefix (e.g. '/m' or '/sim')."""
    cleaned = url.strip().rstrip("/")
    if not cleaned:
        raise DemoGuardError("INVALID_LIVE_URL", f"Missing required URL for {suffix}")
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise DemoGuardError(
            "INVALID_LIVE_URL",
            f"URL must include http(s) scheme and host: {cleaned!r}",
        )
    if cleaned.endswith(suffix):
        return cleaned
    return f"{cleaned}{suffix}"


def validate_live_target_urls(
    *,
    allow_live: bool,
    merchant_url: str | None,
    sim_url: str | None,
    allow_remote_demo: bool = False,
    reset_demo: bool = False,
    confirm_reset: bool = False,
) -> tuple[str, str]:
    """Validate explicit live opt-in, URL format, host allowlist, and reset confirmation."""
    if not allow_live:
        raise DemoGuardError(
            "LIVE_NOT_ENABLED",
            "Live eval requires explicit --allow-live (or EVAL_ALLOW_LIVE=1) so a running demo stack is never called accidentally.",
        )
    if not merchant_url or not sim_url:
        raise DemoGuardError(
            "MISSING_LIVE_URLS",
            "Live eval requires both --merchant-url and --sim-url pointing to a dedicated demo stack.",
        )

    merchant_base = normalize_api_base(merchant_url, "/m")
    sim_base = normalize_api_base(sim_url, "/sim")

    if not allow_remote_demo:
        for label, url in (("merchant_url", merchant_base), ("sim_url", sim_base)):
            host = (urlparse(url).hostname or "").lower()
            if host not in LOOPBACK_HOSTS:
                raise DemoGuardError(
                    "NON_LOOPBACK_HOST_BLOCKED",
                    f"{label} host {host!r} is not loopback ({sorted(LOOPBACK_HOSTS)}). "
                    "Pass --allow-remote-demo only for a verified remote demo stack.",
                )

    if reset_demo and not confirm_reset:
        raise DemoGuardError(
            "DEMO_RESET_UNCONFIRMED",
            "--reset-demo requires explicit --confirm-reset to avoid wiping an active stack.",
        )

    return merchant_base, sim_base


def load_demo_tenant_allowlist() -> tuple[set[str], set[str]]:
    """Load allowed demo tenant IDs and tax IDs from services/sim-world/data/demo/."""
    manifest = load_demo_manifest()
    tenants_data = load_demo_tenants()
    tenant_ids = {
        str(manifest["primary_tenant_id"]),
        str(manifest["secondary_tenant_id"]),
    }
    tax_ids: set[str] = set()
    for t in tenants_data.get("tenants", []):
        if t.get("tenant_id"):
            tenant_ids.add(str(t["tenant_id"]))
        if t.get("tax_id"):
            tax_ids.add(str(t["tax_id"]))
    return tenant_ids, tax_ids


def verify_live_demo_stack(
    client: httpx.Client,
    *,
    merchant_base: str,
    sim_base: str,
    login_phone: str,
    demo_password: str,
    demo_tenant_ids: set[str] | None = None,
    demo_tax_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Verify the target stack is a ready demo-dataset PayMatch instance before running cases."""
    allowed_tenants, allowed_tax_ids = (
        (demo_tenant_ids, demo_tax_ids)
        if demo_tenant_ids is not None and demo_tax_ids is not None
        else load_demo_tenant_allowlist()
    )

    # 1. sim-world readiness + dataset == "demo"
    try:
        sim_ready = client.get(f"{sim_base}/readyz")
    except httpx.HTTPError as exc:
        raise DemoGuardError("SIM_UNREACHABLE", f"Cannot reach sim-world /readyz: {exc}") from exc
    if sim_ready.status_code != 200:
        raise DemoGuardError(
            "SIM_NOT_READY",
            f"sim-world /readyz returned HTTP {sim_ready.status_code}",
        )
    try:
        sim_body = sim_ready.json()
    except ValueError as exc:
        raise DemoGuardError("SIM_INVALID_RESPONSE", "sim-world /readyz returned non-JSON body") from exc
    if sim_body.get("status") != "ready" or sim_body.get("dataset") != "demo":
        raise DemoGuardError(
            "NON_DEMO_DATASET",
            f"Refusing to run against non-demo sim-world dataset={sim_body.get('dataset')!r}, status={sim_body.get('status')!r}",
        )

    # 2. merchant-api readiness
    try:
        m_ready = client.get(f"{merchant_base}/readyz")
    except httpx.HTTPError as exc:
        raise DemoGuardError("MERCHANT_UNREACHABLE", f"Cannot reach merchant-api /readyz: {exc}") from exc
    if m_ready.status_code != 200:
        raise DemoGuardError(
            "MERCHANT_NOT_READY",
            f"merchant-api /readyz returned HTTP {m_ready.status_code}",
        )
    try:
        m_ready_body = m_ready.json()
    except ValueError as exc:
        raise DemoGuardError("MERCHANT_INVALID_RESPONSE", "merchant-api /readyz returned non-JSON body") from exc
    if m_ready_body.get("status") != "ready":
        raise DemoGuardError(
            "MERCHANT_NOT_READY",
            f"merchant-api /readyz status={m_ready_body.get('status')!r}",
        )

    # 3. Authenticate with demo login and verify tenant matches demo manifest
    try:
        login_res = client.post(
            f"{sim_base}/identity/merchant-logins",
            json={"phone": login_phone, "password": demo_password},
        )
    except httpx.HTTPError as exc:
        raise DemoGuardError("SIM_LOGIN_ERROR", f"sim-world login request failed: {exc}") from exc
    if login_res.status_code != 200:
        raise DemoGuardError(
            "DEMO_LOGIN_FAILED",
            f"sim-world demo login returned HTTP {login_res.status_code}",
        )
    momo_token = login_res.json().get("momo_token")
    if not momo_token:
        raise DemoGuardError("DEMO_LOGIN_FAILED", "sim-world demo login response lacked token")

    try:
        sess_res = client.post(
            f"{merchant_base}/auth/session",
            json={"momo_token": momo_token},
        )
    except httpx.HTTPError as exc:
        raise DemoGuardError("MERCHANT_AUTH_ERROR", f"merchant-api /auth/session failed: {exc}") from exc
    if sess_res.status_code != 200:
        raise DemoGuardError(
            "MERCHANT_AUTH_FAILED",
            f"merchant-api /auth/session returned HTTP {sess_res.status_code}",
        )
    session_jwt = sess_res.json().get("session_jwt")
    if not session_jwt:
        raise DemoGuardError("MERCHANT_AUTH_FAILED", "merchant-api /auth/session response lacked session token")

    try:
        me_res = client.get(
            f"{merchant_base}/me",
            headers={"Authorization": f"Bearer {session_jwt}"},
        )
    except httpx.HTTPError as exc:
        raise DemoGuardError("MERCHANT_ME_ERROR", f"merchant-api /me failed: {exc}") from exc
    if me_res.status_code != 200:
        raise DemoGuardError("MERCHANT_ME_FAILED", f"merchant-api /me returned HTTP {me_res.status_code}")

    me_body = me_res.json()
    tenant = me_body.get("tenant") or {}
    tenant_id = str(tenant.get("tenant_id") or "")
    tax_id = str(tenant.get("tax_id") or "")
    if tenant_id not in allowed_tenants or tax_id not in allowed_tax_ids:
        raise DemoGuardError(
            "NON_DEMO_TENANT",
            f"Refusing to run against unrecognized tenant_id={tenant_id!r}, tax_id={tax_id!r} (not in demo manifest).",
        )

    return {
        "dataset": sim_body.get("dataset"),
        "tenant_id": tenant_id,
        "tenant_name": tenant.get("name"),
        "user_role": me_body.get("role"),
        "session_jwt": session_jwt,
    }
