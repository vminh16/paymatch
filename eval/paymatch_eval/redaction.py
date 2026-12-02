"""Recursive sensitive-value redaction for eval reports, snapshots, and errors."""

from __future__ import annotations

import os
import re
from typing import Any

REDACTED = "[REDACTED]"

SENSITIVE_KEY_MARKERS: tuple[str, ...] = (
    "api_key",
    "apikey",
    "secret",
    "token",
    "authorization",
    "password",
    "passwd",
    "jwt",
    "service_key",
    "x-service-key",
    "x_service_key",
    "auth_proof",
    "demo_otp",
    "otp",
    "cookie",
    "credential",
    "private_key",
)

# Patterns matching common bearer tokens, JWTs, API keys, and inline secret assignments.
_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # JWT: three base64url segments separated by dots (header.payload.signature)
    (
        re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
        REDACTED,
    ),
    # Authorization: Bearer <value>
    (
        re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}"),
        r"\1" + REDACTED,
    ),
    # Common API key prefixes (OpenAI / Anthropic / Google / generic sk-*)
    (
        re.compile(r"\b(?:sk|rk|pk|ak)-(?:proj-|live-|test-)?[A-Za-z0-9_-]{12,}\b"),
        REDACTED,
    ),
    (
        re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
        REDACTED,
    ),
    # Inline key=value or key: value for sensitive env/header names
    (
        re.compile(
            r"(?i)\b((?:LLM_API_KEY(?:_[A-Z0-9]+)?|X-Service-Key|SERVICE_KEY|"
            r"SESSION_JWT|MOMO_TOKEN|AUTH_PROOF|PASSWORD|DEMO_OTP)\s*[:=]\s*)"
            r"([^\s,;\"'&}]+)"
        ),
        r"\1" + REDACTED,
    ),
)

_SENSITIVE_ENV_PREFIXES: tuple[str, ...] = (
    "LLM_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "SERVICE_KEY",
    "INTERNAL_SERVICE_KEY",
    "SIM_SERVICE_KEY",
    "GATE_SERVICE_KEY",
    "PAYMATCH_SECRET",
    "DATABASE_URL",
)


def _runtime_secret_literals() -> tuple[str, ...]:
    """Collect non-empty sensitive env var values present in the process so they never leak."""
    values: list[str] = []
    for k, v in os.environ.items():
        if not v or len(v) < 6:
            continue
        ku = k.upper()
        if any(ku.startswith(p) or p in ku for p in _SENSITIVE_ENV_PREFIXES):
            values.append(v)
    return tuple(values)


def _is_sensitive_key(key: str) -> bool:
    norm = key.strip().lower().replace("-", "_")
    # Allow benign metric/count field names like "token_count", "max_tokens", "prompt_tokens"
    if norm in {"token_count", "max_tokens", "prompt_tokens", "completion_tokens", "total_tokens"}:
        return False
    return any(marker in norm for marker in SENSITIVE_KEY_MARKERS)


def redact_text(text: str, extra_secrets: tuple[str, ...] = ()) -> str:
    """Scrub secrets, JWTs, API keys, and sensitive env values from a string."""
    out = text
    for secret in (*_runtime_secret_literals(), *extra_secrets):
        if secret and len(secret) >= 6:
            out = out.replace(secret, REDACTED)
    for pattern, replacement in _SECRET_PATTERNS:
        out = pattern.sub(replacement, out)
    return out


def redact_data(value: Any, extra_secrets: tuple[str, ...] = ()) -> Any:
    """Recursively scrub sensitive keys and values from any JSON-compatible structure."""
    if isinstance(value, str):
        return redact_text(value, extra_secrets=extra_secrets)
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if _is_sensitive_key(key_str):
                cleaned[key_str] = REDACTED
            else:
                cleaned[key_str] = redact_data(v, extra_secrets=extra_secrets)
        return cleaned
    if isinstance(value, list):
        return [redact_data(item, extra_secrets=extra_secrets) for item in value]
    if isinstance(value, tuple):
        return [redact_data(item, extra_secrets=extra_secrets) for item in value]
    return value
