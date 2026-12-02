"""Tests for sensitive-data redaction and live demo-environment safety guards."""

from __future__ import annotations

import httpx
import pytest
from paymatch_eval.guard import (
    DemoGuardError,
    validate_live_target_urls,
    verify_live_demo_stack,
)
from paymatch_eval.redaction import REDACTED, redact_data, redact_text


def test_redaction_scrubs_keys_jwts_tokens_passwords_and_env(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY_TEST_SECRET", "super-secret-env-key-987654")
    fake_jwt = "eyJhbGciOiJFZERTQSJ9.eyJzdWIiOiJ1c3JfMTIzNDUifQ.signature_part_abcdef1234"
    raw_text = (
        f"Authorization: Bearer tok_secret_value_123456 "
        f"jwt={fake_jwt} key=sk-proj-abcDEF1234567890 "
        f"LLM_API_KEY=my-raw-key-value super-secret-env-key-987654"
    )
    cleaned = redact_text(raw_text, extra_secrets=("demo1234_extra_secret",))
    assert "tok_secret_value_123456" not in cleaned
    assert fake_jwt not in cleaned
    assert "sk-proj-abcDEF1234567890" not in cleaned
    assert "my-raw-key-value" not in cleaned
    assert "super-secret-env-key-987654" not in cleaned
    assert REDACTED in cleaned

    nested = {
        "session_jwt": fake_jwt,
        "password": "demo1234",
        "X-Service-Key": "svc-secret",
        "token_count": 42,
        "max_tokens": 2048,
        "nested": {"note": f"Bearer {fake_jwt}", "demo_otp": "123456"},
    }
    redacted_nested = redact_data(nested)
    assert redacted_nested["session_jwt"] == REDACTED
    assert redacted_nested["password"] == REDACTED
    assert redacted_nested["X-Service-Key"] == REDACTED
    assert redacted_nested["nested"]["demo_otp"] == REDACTED
    assert fake_jwt not in redacted_nested["nested"]["note"]
    # Benign numeric token counts must remain intact
    assert redacted_nested["token_count"] == 42
    assert redacted_nested["max_tokens"] == 2048


def test_live_url_guard_blocks_unsafe_configurations():
    with pytest.raises(DemoGuardError) as exc_info:
        validate_live_target_urls(
            allow_live=False,
            merchant_url="http://127.0.0.1:18001",
            sim_url="http://127.0.0.1:18200",
        )
    assert exc_info.value.error_kind == "LIVE_NOT_ENABLED"

    with pytest.raises(DemoGuardError) as exc_info:
        validate_live_target_urls(allow_live=True, merchant_url=None, sim_url="http://127.0.0.1:18200")
    assert exc_info.value.error_kind == "MISSING_LIVE_URLS"

    with pytest.raises(DemoGuardError) as exc_info:
        validate_live_target_urls(
            allow_live=True,
            merchant_url="https://api.paymatch.prod.example.com",
            sim_url="http://127.0.0.1:18200",
        )
    assert exc_info.value.error_kind == "NON_LOOPBACK_HOST_BLOCKED"

    with pytest.raises(DemoGuardError) as exc_info:
        validate_live_target_urls(
            allow_live=True,
            merchant_url="http://127.0.0.1:18001",
            sim_url="http://127.0.0.1:18200",
            reset_demo=True,
            confirm_reset=False,
        )
    assert exc_info.value.error_kind == "DEMO_RESET_UNCONFIRMED"

    m_base, s_base = validate_live_target_urls(
        allow_live=True,
        merchant_url="http://127.0.0.1:18001",
        sim_url="http://127.0.0.1:18200/sim/",
    )
    assert m_base == "http://127.0.0.1:18001/m"
    assert s_base == "http://127.0.0.1:18200/sim"


def test_verify_live_demo_stack_rejects_non_demo_dataset_and_non_demo_tenant():
    def _make_client(sim_dataset: str, tenant_id: str, tax_id: str) -> httpx.Client:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/sim/readyz":
                return httpx.Response(200, json={"status": "ready", "dataset": sim_dataset})
            if request.url.path == "/m/readyz":
                return httpx.Response(200, json={"status": "ready"})
            if request.url.path == "/sim/identity/merchant-logins":
                return httpx.Response(200, json={"momo_token": "tok_momo_demo_12345"})
            if request.url.path == "/m/auth/session":
                return httpx.Response(200, json={"session_jwt": "eyJaaa.eyJbbb.cccddd12345"})
            if request.url.path == "/m/me":
                return httpx.Response(
                    200,
                    json={
                        "role": "owner",
                        "tenant": {"tenant_id": tenant_id, "tax_id": tax_id, "name": "Test"},
                    },
                )
            return httpx.Response(404)

        return httpx.Client(transport=httpx.MockTransport(handler))

    # Non-demo dataset rejected
    with _make_client("production", "ten_01M88D3C06B97Y4G0S9W8BVKNG", "0999000001") as c:
        with pytest.raises(DemoGuardError) as exc_info:
            verify_live_demo_stack(
                c,
                merchant_base="http://127.0.0.1:18001/m",
                sim_base="http://127.0.0.1:18200/sim",
                login_phone="0901000001",
                demo_password="demo1234",
            )
        assert exc_info.value.error_kind == "NON_DEMO_DATASET"

    # Non-demo tenant rejected
    with _make_client("demo", "ten_REAL_PROD_TENANT", "0312345678") as c:
        with pytest.raises(DemoGuardError) as exc_info:
            verify_live_demo_stack(
                c,
                merchant_base="http://127.0.0.1:18001/m",
                sim_base="http://127.0.0.1:18200/sim",
                login_phone="0901000001",
                demo_password="demo1234",
            )
        assert exc_info.value.error_kind == "NON_DEMO_TENANT"

    # Valid demo stack passes
    with _make_client("demo", "ten_01M88D3C06B97Y4G0S9W8BVKNG", "0999000001") as c:
        verified = verify_live_demo_stack(
            c,
            merchant_base="http://127.0.0.1:18001/m",
            sim_base="http://127.0.0.1:18200/sim",
            login_phone="0901000001",
            demo_password="demo1234",
        )
        assert verified["dataset"] == "demo"
        assert verified["tenant_id"] == "ten_01M88D3C06B97Y4G0S9W8BVKNG"
