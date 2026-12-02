"""Pure domain rules for Phase 2 E1 bot memory store (no I/O)."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import unicodedata
from datetime import datetime, timedelta

SUBJECT_PREFIX = {
    "vendor": "ven_",
    "store": "sto_",
}
_ULID_RE = re.compile(r"^(ven|sto)_[0-9A-HJKMNP-TV-Z]{26}$")
_BOT_ID_RE = re.compile(r"^[a-z0-9][a-zA-Z0-9_-]{0,63}$")


def normalize_memory_content(text: str) -> str:
    """Trim outer whitespace and normalize Unicode to NFC while preserving user phrasing."""
    return unicodedata.normalize("NFC", text).strip()


def memory_content_hash(text: str) -> str:
    """Stable SHA-256 hex hash of whitespace-collapsed, casefolded content for deduplication."""
    collapsed = re.sub(r"\s+", " ", normalize_memory_content(text)).casefold()
    return hashlib.sha256(collapsed.encode("utf-8")).hexdigest()


def validate_bot_id(bot_id: str) -> str:
    cleaned = bot_id.strip()
    if not cleaned or not _BOT_ID_RE.match(cleaned):
        raise ValueError("Mã bot không hợp lệ.")
    return cleaned


def validate_memory_content(text: str, *, max_chars: int) -> tuple[str, str]:
    normalized = normalize_memory_content(text)
    if not normalized:
        raise ValueError("Nội dung ghi nhớ không được để trống.")
    if len(normalized) > max_chars:
        raise ValueError(f"Nội dung ghi nhớ không vượt quá {max_chars} ký tự.")
    return normalized, memory_content_hash(normalized)


def validate_note(note: str | None, *, max_chars: int = 300) -> str | None:
    if note is None:
        return None
    cleaned = unicodedata.normalize("NFC", note).strip()
    if not cleaned:
        return None
    if len(cleaned) > max_chars:
        raise ValueError(f"Ghi chú không vượt quá {max_chars} ký tự.")
    return cleaned


def validate_ttl_days(ttl_days: int | None, *, default_days: int, max_days: int) -> int:
    resolved = min(default_days, max_days) if ttl_days is None else ttl_days
    if resolved < 1 or resolved > max_days:
        raise ValueError(f"Thời hạn ghi nhớ phải từ 1 đến {max_days} ngày.")
    return resolved


def validate_subject_pair(subject_type: str, subject_id: str) -> None:
    prefix = SUBJECT_PREFIX.get(subject_type)
    if prefix is None:
        raise ValueError("Loại đối tượng phải là vendor hoặc store.")
    if not _ULID_RE.match(subject_id) or not subject_id.startswith(prefix):
        raise ValueError("Mã đối tượng không khớp với loại đối tượng đã chọn.")


def compute_expires_at(now: datetime, ttl_days: int) -> datetime:
    return now + timedelta(days=ttl_days)


def effective_memory_status(db_status: str, expires_at: datetime, now: datetime) -> str:
    if db_status == "active" and expires_at <= now:
        return "expired"
    return db_status


def effective_proposal_status(db_status: str, expires_at: datetime, now: datetime) -> str:
    if db_status == "pending" and expires_at <= now:
        return "expired"
    return db_status


def format_etag(resource_id: str, version: int) -> str:
    return f'"{resource_id}:v{version}"'


def encode_cursor(seq: int) -> str:
    raw = json.dumps({"seq": int(seq)}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> int:
    if not cursor or len(cursor) > 128:
        raise ValueError("Con trỏ phân trang không hợp lệ.")
    pad = "=" * (-len(cursor) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(cursor + pad).decode("utf-8"))
    except Exception as exc:
        raise ValueError("Con trỏ phân trang không hợp lệ.") from exc
    if not isinstance(payload, dict) or set(payload.keys()) != {"seq"}:
        raise ValueError("Con trỏ phân trang không hợp lệ.")
    seq = payload["seq"]
    if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
        raise ValueError("Con trỏ phân trang không hợp lệ.")
    return seq
