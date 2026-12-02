"""Pure unit tests for core.merchant.domain.memory (no I/O)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.merchant.domain.memory import (
    compute_expires_at,
    decode_cursor,
    effective_memory_status,
    effective_proposal_status,
    encode_cursor,
    format_etag,
    memory_content_hash,
    normalize_memory_content,
    validate_bot_id,
    validate_memory_content,
    validate_note,
    validate_subject_pair,
    validate_ttl_days,
)

VN_TZ = timezone(timedelta(hours=7))


def test_content_normalization_and_dedup_hash() -> None:
    assert normalize_memory_content("  NCC sữa giao thiếu  \n") == "NCC sữa giao thiếu"
    assert memory_content_hash("NCC  Sữa\n giao thiếu") == memory_content_hash("ncc sữa giao thiếu")
    assert memory_content_hash("NCC A") != memory_content_hash("NCC B")

    clean, digest = validate_memory_content("  Ghi chú mới  ", max_chars=50)
    assert clean == "Ghi chú mới"
    assert len(digest) == 64

    with pytest.raises(ValueError):
        validate_memory_content("   ", max_chars=50)
    with pytest.raises(ValueError):
        validate_memory_content("a" * 51, max_chars=50)


def test_ttl_note_subject_and_bot_validation() -> None:
    assert validate_ttl_days(None, default_days=180, max_days=365) == 180
    assert validate_ttl_days(30, default_days=180, max_days=365) == 30
    with pytest.raises(ValueError):
        validate_ttl_days(0, default_days=180, max_days=365)
    with pytest.raises(ValueError):
        validate_ttl_days(366, default_days=180, max_days=365)

    assert validate_note("   ") is None
    assert validate_note("  Lý do hợp lệ ") == "Lý do hợp lệ"
    with pytest.raises(ValueError):
        validate_note("x" * 301)

    validate_subject_pair("vendor", "ven_" + "1" * 26)
    validate_subject_pair("store", "sto_" + "2" * 26)
    with pytest.raises(ValueError):
        validate_subject_pair("vendor", "sto_" + "1" * 26)
    with pytest.raises(ValueError):
        validate_subject_pair("store", "ven_" + "1" * 26)
    with pytest.raises(ValueError):
        validate_subject_pair("invoice", "inv_" + "1" * 26)

    assert validate_bot_id("procurement") == "procurement"
    with pytest.raises(ValueError):
        validate_bot_id("bad bot id!")


def test_effective_status_ttl_etag_and_cursor() -> None:
    now = datetime(2026, 11, 26, 9, 0, tzinfo=VN_TZ)
    exp = compute_expires_at(now, 10)
    assert effective_memory_status("active", exp, now + timedelta(days=9)) == "active"
    assert effective_memory_status("active", exp, now + timedelta(days=10)) == "expired"
    assert effective_memory_status("revoked", exp, now + timedelta(days=10)) == "revoked"
    assert effective_memory_status("superseded", exp, now + timedelta(days=10)) == "superseded"

    assert effective_proposal_status("pending", exp, now + timedelta(days=9)) == "pending"
    assert effective_proposal_status("pending", exp, now + timedelta(days=10)) == "expired"
    assert effective_proposal_status("approved", exp, now + timedelta(days=10)) == "approved"
    assert effective_proposal_status("rejected", exp, now + timedelta(days=10)) == "rejected"

    assert format_etag("mem_01", 3) == '"mem_01:v3"'

    tok = encode_cursor(42)
    assert decode_cursor(tok) == 42
    for bad in ("", "not-base64!", "e30", "eyJzZXEiOjB9", "eyJzZXEiOnRydWV9"):
        with pytest.raises(ValueError):
            decode_cursor(bad)
