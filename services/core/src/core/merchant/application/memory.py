"""Application use cases for Phase 2 E1 bot memory store and proposal approval."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from core.merchant.application.serializers import fmt_ts
from core.merchant.domain.memory import (
    compute_expires_at,
    decode_cursor,
    effective_memory_status,
    effective_proposal_status,
    encode_cursor,
    format_etag,
    validate_bot_id,
    validate_memory_content,
    validate_note,
    validate_subject_pair,
    validate_ttl_days,
)
from core.shared.config import CoreSettings
from core.shared.errors import ProblemError
from core.shared.ids import new_id

_MEMORY_SELECT = """
SELECT
    m.*,
    CASE
        WHEN m.subject_type = 'vendor' THEN (
            SELECT v.name FROM core.vendors v
            WHERE v.tenant_id = m.tenant_id AND v.vendor_id = m.subject_id
        )
        ELSE (
            SELECT st.name FROM core.stores st
            WHERE st.tenant_id = m.tenant_id AND st.store_id = m.subject_id
        )
    END AS subject_name,
    COALESCE(
        (SELECT u.name FROM core.users u WHERE u.tenant_id = m.tenant_id AND u.user_id = m.created_by),
        m.created_by
    ) AS created_by_name,
    COALESCE(
        (SELECT u.name FROM core.users u WHERE u.tenant_id = m.tenant_id AND u.user_id = m.approved_by),
        m.approved_by
    ) AS approved_by_name,
    COALESCE(
        (SELECT u.name FROM core.users u WHERE u.tenant_id = m.tenant_id AND u.user_id = m.updated_by),
        m.updated_by
    ) AS updated_by_name,
    CASE
        WHEN m.revoked_by IS NULL THEN NULL
        ELSE COALESCE(
            (SELECT u.name FROM core.users u WHERE u.tenant_id = m.tenant_id AND u.user_id = m.revoked_by),
            m.revoked_by
        )
    END AS revoked_by_name
FROM core.bot_memories m
"""

_PROPOSAL_SELECT = """
SELECT
    p.*,
    CASE
        WHEN p.subject_type = 'vendor' THEN (
            SELECT v.name FROM core.vendors v
            WHERE v.tenant_id = p.tenant_id AND v.vendor_id = p.subject_id
        )
        ELSE (
            SELECT st.name FROM core.stores st
            WHERE st.tenant_id = p.tenant_id AND st.store_id = p.subject_id
        )
    END AS subject_name,
    CASE
        WHEN p.proposed_by_type = 'user' THEN COALESCE(
            (SELECT u.name FROM core.users u WHERE u.tenant_id = p.tenant_id AND u.user_id = p.proposed_by_id),
            p.proposed_by_id
        )
        ELSE p.proposed_by_id
    END AS proposed_by_name,
    CASE
        WHEN p.reviewed_by IS NULL THEN NULL
        ELSE COALESCE(
            (SELECT u.name FROM core.users u WHERE u.tenant_id = p.tenant_id AND u.user_id = p.reviewed_by),
            p.reviewed_by
        )
    END AS reviewed_by_name
FROM core.memory_proposals p
"""


def _validation_error(field: str, detail: str, code: str = "invalid") -> ProblemError:
    return ProblemError(
        400,
        "VALIDATION_FAILED",
        "Validation failed",
        detail,
        errors=[{"field": field, "code": code, "detail": detail}],
    )


def _require_bot(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    bot_id: str,
    allow_archived: bool,
) -> dict[str, Any]:
    try:
        cleaned = validate_bot_id(bot_id)
    except ValueError as exc:
        raise _validation_error("bot_id", str(exc)) from exc
    if cleaned == "chief-accountant":
        raise ProblemError(404, "NOT_FOUND", "Bot not found", "Không tìm thấy bot chuyên môn.")
    row = conn.execute(
        """
        SELECT bot_id, tenant_id, scope, enabled, archived, active_version
        FROM control.bot_definitions
        WHERE bot_id = %s AND (tenant_id = '' OR tenant_id = %s)
        ORDER BY CASE WHEN tenant_id = %s THEN 0 ELSE 1 END
        LIMIT 1
        """,
        (cleaned, tenant_id, tenant_id),
    ).fetchone()
    if row is None:
        raise ProblemError(404, "NOT_FOUND", "Bot not found", "Không tìm thấy bot trong danh mục của doanh nghiệp.")
    if row["archived"] and not allow_archived:
        raise ProblemError(
            409,
            "INVALID_STATE",
            "Bot is archived",
            "Bot đã lưu trữ, không thể tạo hoặc duyệt thêm ghi nhớ mới.",
            current_status="archived",
        )
    return dict(row)


def _require_subject(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    subject_type: str,
    subject_id: str,
) -> str:
    try:
        validate_subject_pair(subject_type, subject_id)
    except ValueError as exc:
        raise _validation_error("subject_id", str(exc)) from exc
    if subject_type == "vendor":
        row = conn.execute(
            "SELECT name FROM core.vendors WHERE tenant_id = %s AND vendor_id = %s",
            (tenant_id, subject_id),
        ).fetchone()
        if row is None:
            raise ProblemError(404, "NOT_FOUND", "Vendor not found", "Không tìm thấy nhà cung cấp thuộc doanh nghiệp.")
        return str(row["name"])
    row = conn.execute(
        "SELECT name FROM core.stores WHERE tenant_id = %s AND store_id = %s",
        (tenant_id, subject_id),
    ).fetchone()
    if row is None:
        raise ProblemError(404, "NOT_FOUND", "Store not found", "Không tìm thấy cửa hàng thuộc doanh nghiệp.")
    return str(row["name"])


def _resolve_supersedes_target(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    bot_id: str,
    subject_type: str,
    subject_id: str,
    supersedes_memory_id: str | None,
    now: datetime,
    lock: bool,
) -> dict[str, Any] | None:
    if supersedes_memory_id is None:
        return None
    suffix = " FOR UPDATE" if lock else ""
    row = conn.execute(
        f"""
        SELECT * FROM core.bot_memories
        WHERE tenant_id = %s AND bot_id = %s AND memory_id = %s{suffix}
        """,
        (tenant_id, bot_id, supersedes_memory_id),
    ).fetchone()
    if row is None:
        raise ProblemError(
            404,
            "NOT_FOUND",
            "Superseded memory not found",
            "Không tìm thấy ghi nhớ cần thay thế.",
        )
    if row["subject_type"] != subject_type or row["subject_id"] != subject_id:
        raise _validation_error(
            "supersedes_memory_id",
            "Ghi nhớ thay thế phải thuộc cùng nhà cung cấp hoặc cửa hàng.",
        )
    status = effective_memory_status(row["status"], row["expires_at"], now)
    if status != "active":
        raise ProblemError(
            409,
            "INVALID_STATE",
            "Memory cannot be superseded",
            "Chỉ có thể thay thế ghi nhớ đang có hiệu lực.",
            current_status=status,
        )
    return dict(row)


def _ensure_no_duplicate_active_memory(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    bot_id: str,
    subject_type: str,
    subject_id: str,
    content_hash: str,
    now: datetime,
    exclude_memory_id: str | None = None,
) -> None:
    params: list[Any] = [tenant_id, bot_id, subject_type, subject_id, content_hash, now]
    extra = ""
    if exclude_memory_id is not None:
        extra = " AND memory_id <> %s"
        params.append(exclude_memory_id)
    dup = conn.execute(
        f"""
        SELECT memory_id FROM core.bot_memories
        WHERE tenant_id = %s
          AND bot_id = %s
          AND subject_type = %s
          AND subject_id = %s
          AND content_hash = %s
          AND status = 'active'
          AND expires_at > %s{extra}
        LIMIT 1
        """,
        tuple(params),
    ).fetchone()
    if dup is not None:
        raise ProblemError(
            409,
            "INVALID_STATE",
            "Duplicate active memory",
            "Đã tồn tại ghi nhớ đang hiệu lực có cùng nội dung cho đối tượng này.",
            current_status="active",
            errors=[{"field": "content", "code": "DUPLICATE_ACTIVE_MEMORY"}],
        )


def _insert_revision(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    memory_id: str,
    version: int,
    action: str,
    content: str,
    content_hash: str,
    expires_at: datetime,
    actor_id: str,
    note: str | None,
    now: datetime,
) -> None:
    conn.execute(
        """
        INSERT INTO core.bot_memory_revisions (
            revision_id, tenant_id, memory_id, version, action,
            content, content_hash, expires_at, actor_id, note, created_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            new_id("mrv"),
            tenant_id,
            memory_id,
            version,
            action,
            content,
            content_hash,
            expires_at,
            actor_id,
            note,
            now,
        ),
    )


def _write_audit(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    actor_id: str,
    action: str,
    resource_type: str,
    resource_id: str,
    data: dict[str, Any],
    now: datetime,
) -> None:
    conn.execute(
        """
        INSERT INTO core.audit_events (
            audit_id, tenant_id, actor_type, actor_id, action,
            resource_type, resource_id, data, created_at
        )
        VALUES (%s, %s, 'user', %s, %s, %s, %s, %s, %s)
        """,
        (new_id("aud"), tenant_id, actor_id, action, resource_type, resource_id, Jsonb(data), now),
    )


def _mark_memory_superseded(
    conn: psycopg.Connection,
    *,
    old_memory: dict[str, Any],
    new_memory_id: str,
    actor_id: str,
    now: datetime,
) -> None:
    next_version = int(old_memory["version"]) + 1
    conn.execute(
        """
        UPDATE core.bot_memories
        SET status = 'superseded',
            version = %s,
            superseded_by_memory_id = %s,
            updated_by = %s,
            updated_at = %s
        WHERE tenant_id = %s AND memory_id = %s
        """,
        (next_version, new_memory_id, actor_id, now, old_memory["tenant_id"], old_memory["memory_id"]),
    )
    _insert_revision(
        conn,
        tenant_id=old_memory["tenant_id"],
        memory_id=old_memory["memory_id"],
        version=next_version,
        action="superseded",
        content=old_memory["content"],
        content_hash=old_memory["content_hash"],
        expires_at=old_memory["expires_at"],
        actor_id=actor_id,
        note=f"Thay thế bởi {new_memory_id}",
        now=now,
    )
    _write_audit(
        conn,
        tenant_id=old_memory["tenant_id"],
        actor_id=actor_id,
        action="bot_memory.superseded",
        resource_type="bot_memory",
        resource_id=old_memory["memory_id"],
        data={
            "bot_id": old_memory["bot_id"],
            "superseded_by_memory_id": new_memory_id,
            "version": next_version,
        },
        now=now,
    )


def _serialize_memory(row: dict[str, Any], now: datetime) -> dict[str, Any]:
    eff_status = effective_memory_status(row["status"], row["expires_at"], now)
    version = int(row["version"])
    return {
        "memory_id": row["memory_id"],
        "bot_id": row["bot_id"],
        "subject_type": row["subject_type"],
        "subject_id": row["subject_id"],
        "subject_name": row["subject_name"] or row["subject_id"],
        "content": row["content"],
        "provenance": row["provenance"],
        "source_kind": row["source_kind"],
        "source_finding_id": row["source_finding_id"],
        "source_proposal_id": row["source_proposal_id"],
        "source_evidence_refs": list(row["source_evidence_refs"] or []),
        "status": eff_status,
        "version": version,
        "etag": format_etag(row["memory_id"], version),
        "supersedes_memory_id": row["supersedes_memory_id"],
        "superseded_by_memory_id": row["superseded_by_memory_id"],
        "created_by": row["created_by"],
        "created_by_name": row["created_by_name"] or row["created_by"],
        "approved_by": row["approved_by"],
        "approved_by_name": row["approved_by_name"] or row["approved_by"],
        "approved_at": fmt_ts(row["approved_at"]),
        "updated_by": row["updated_by"],
        "updated_by_name": row["updated_by_name"] or row["updated_by"],
        "revoked_by": row["revoked_by"],
        "revoked_by_name": row["revoked_by_name"],
        "revoked_at": fmt_ts(row["revoked_at"]),
        "revoke_reason": row["revoke_reason"],
        "expires_at": fmt_ts(row["expires_at"]),
        "created_at": fmt_ts(row["created_at"]),
        "updated_at": fmt_ts(row["updated_at"]),
    }


def _serialize_revision(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "revision_id": row["revision_id"],
        "memory_id": row["memory_id"],
        "version": int(row["version"]),
        "action": row["action"],
        "content": row["content"],
        "expires_at": fmt_ts(row["expires_at"]),
        "actor_id": row["actor_id"],
        "actor_name": row["actor_name"] or row["actor_id"],
        "note": row["note"],
        "created_at": fmt_ts(row["created_at"]),
    }


def _serialize_proposal(row: dict[str, Any], now: datetime) -> dict[str, Any]:
    eff_status = effective_proposal_status(row["status"], row["expires_at"], now)
    version = int(row["version"])
    return {
        "proposal_id": row["proposal_id"],
        "bot_id": row["bot_id"],
        "subject_type": row["subject_type"],
        "subject_id": row["subject_id"],
        "subject_name": row["subject_name"] or row["subject_id"],
        "content": row["content"],
        "provenance": row["provenance"],
        "source_kind": row["source_kind"],
        "source_finding_id": row["source_finding_id"],
        "source_job_id": row["source_job_id"],
        "source_attempt": row["source_attempt"],
        "source_evidence_refs": list(row["source_evidence_refs"] or []),
        "supersedes_memory_id": row["supersedes_memory_id"],
        "proposed_ttl_days": row["proposed_ttl_days"],
        "status": eff_status,
        "version": version,
        "etag": format_etag(row["proposal_id"], version),
        "proposed_by_type": row["proposed_by_type"],
        "proposed_by_id": row["proposed_by_id"],
        "proposed_by_name": row["proposed_by_name"] or row["proposed_by_id"],
        "reviewed_by": row["reviewed_by"],
        "reviewed_by_name": row["reviewed_by_name"],
        "reviewed_at": fmt_ts(row["reviewed_at"]),
        "decision_note": row["decision_note"],
        "approved_memory_id": row["approved_memory_id"],
        "expires_at": fmt_ts(row["expires_at"]),
        "created_at": fmt_ts(row["created_at"]),
        "updated_at": fmt_ts(row["updated_at"]),
    }


def _load_memory_row(
    conn: psycopg.Connection, *, tenant_id: str, bot_id: str, memory_id: str
) -> dict[str, Any] | None:
    row = conn.execute(
        f"{_MEMORY_SELECT} WHERE m.tenant_id = %s AND m.bot_id = %s AND m.memory_id = %s",
        (tenant_id, bot_id, memory_id),
    ).fetchone()
    return dict(row) if row is not None else None


def _load_revisions(
    conn: psycopg.Connection, *, tenant_id: str, memory_id: str
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT r.*,
            COALESCE(
                (SELECT u.name FROM core.users u WHERE u.tenant_id = r.tenant_id AND u.user_id = r.actor_id),
                r.actor_id
            ) AS actor_name
        FROM core.bot_memory_revisions r
        WHERE r.tenant_id = %s AND r.memory_id = %s
        ORDER BY r.version DESC
        """,
        (tenant_id, memory_id),
    ).fetchall()
    return [_serialize_revision(dict(r)) for r in rows]


def _load_proposal_row(
    conn: psycopg.Connection, *, tenant_id: str, bot_id: str, proposal_id: str
) -> dict[str, Any] | None:
    row = conn.execute(
        f"{_PROPOSAL_SELECT} WHERE p.tenant_id = %s AND p.bot_id = %s AND p.proposal_id = %s",
        (tenant_id, bot_id, proposal_id),
    ).fetchone()
    return dict(row) if row is not None else None


def _resolve_limit(limit: int | None, settings: CoreSettings) -> int:
    resolved = min(settings.memory_list_default_limit, settings.memory_list_max_limit) if limit is None else limit
    if resolved < 1 or resolved > settings.memory_list_max_limit:
        raise _validation_error(
            "limit",
            f"Giới hạn trang phải từ 1 đến {settings.memory_list_max_limit}.",
            code="out_of_range",
        )
    return resolved


def list_bot_memories(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    bot_id: str,
    now: datetime,
    settings: CoreSettings,
    status: str | None = None,
    subject_type: str | None = None,
    subject_id: str | None = None,
    limit: int | None = None,
    cursor: str | None = None,
) -> dict[str, Any]:
    bot = _require_bot(conn, tenant_id=tenant_id, bot_id=bot_id, allow_archived=True)
    page_limit = _resolve_limit(limit, settings)
    clauses = ["m.tenant_id = %s", "m.bot_id = %s"]
    params: list[Any] = [tenant_id, bot["bot_id"]]

    if status == "active":
        clauses.append("m.status = 'active' AND m.expires_at > %s")
        params.append(now)
    elif status == "expired":
        clauses.append("m.status = 'active' AND m.expires_at <= %s")
        params.append(now)
    elif status in {"superseded", "revoked"}:
        clauses.append("m.status = %s")
        params.append(status)
    elif status is not None:
        raise _validation_error("status", "Trạng thái lọc ghi nhớ không hợp lệ.")

    if subject_type is not None:
        if subject_type not in {"vendor", "store"}:
            raise _validation_error("subject_type", "Loại đối tượng phải là vendor hoặc store.")
        clauses.append("m.subject_type = %s")
        params.append(subject_type)

    if subject_id is not None:
        if subject_type is not None:
            try:
                validate_subject_pair(subject_type, subject_id)
            except ValueError as exc:
                raise _validation_error("subject_id", str(exc)) from exc
        clauses.append("m.subject_id = %s")
        params.append(subject_id)

    if cursor is not None:
        try:
            cursor_seq = decode_cursor(cursor)
        except ValueError as exc:
            raise _validation_error("cursor", str(exc)) from exc
        clauses.append("m.seq < %s")
        params.append(cursor_seq)

    params.append(page_limit + 1)
    rows = conn.execute(
        f"{_MEMORY_SELECT} WHERE {' AND '.join(clauses)} ORDER BY m.seq DESC LIMIT %s",
        tuple(params),
    ).fetchall()
    has_more = len(rows) > page_limit
    page_rows = rows[:page_limit]
    next_cursor = encode_cursor(int(page_rows[-1]["seq"])) if has_more and page_rows else None
    return {
        "items": [_serialize_memory(dict(r), now) for r in page_rows],
        "next_cursor": next_cursor,
    }


def get_bot_memory_detail(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    bot_id: str,
    memory_id: str,
    now: datetime,
) -> dict[str, Any]:
    bot = _require_bot(conn, tenant_id=tenant_id, bot_id=bot_id, allow_archived=True)
    row = _load_memory_row(conn, tenant_id=tenant_id, bot_id=bot["bot_id"], memory_id=memory_id)
    if row is None:
        raise ProblemError(404, "NOT_FOUND", "Memory not found", "Không tìm thấy ghi nhớ.")
    result = _serialize_memory(row, now)
    result["revisions"] = _load_revisions(conn, tenant_id=tenant_id, memory_id=memory_id)
    return result


def create_bot_memory(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    bot_id: str,
    actor_user_id: str,
    subject_type: str,
    subject_id: str,
    content: str,
    ttl_days: int | None,
    supersedes_memory_id: str | None,
    now: datetime,
    settings: CoreSettings,
) -> dict[str, Any]:
    bot = _require_bot(conn, tenant_id=tenant_id, bot_id=bot_id, allow_archived=False)
    try:
        clean_content, content_hash = validate_memory_content(content, max_chars=settings.memory_max_content_chars)
    except ValueError as exc:
        raise _validation_error("content", str(exc)) from exc
    try:
        resolved_ttl = validate_ttl_days(
            ttl_days,
            default_days=settings.memory_default_ttl_days,
            max_days=settings.memory_max_ttl_days,
        )
    except ValueError as exc:
        raise _validation_error("ttl_days", str(exc)) from exc
    _require_subject(conn, tenant_id=tenant_id, subject_type=subject_type, subject_id=subject_id)
    old_memory = _resolve_supersedes_target(
        conn,
        tenant_id=tenant_id,
        bot_id=bot["bot_id"],
        subject_type=subject_type,
        subject_id=subject_id,
        supersedes_memory_id=supersedes_memory_id,
        now=now,
        lock=True,
    )
    _ensure_no_duplicate_active_memory(
        conn,
        tenant_id=tenant_id,
        bot_id=bot["bot_id"],
        subject_type=subject_type,
        subject_id=subject_id,
        content_hash=content_hash,
        now=now,
    )

    memory_id = new_id("mem")
    expires_at = compute_expires_at(now, resolved_ttl)
    vendor_id = subject_id if subject_type == "vendor" else None
    store_id = subject_id if subject_type == "store" else None

    conn.execute(
        """
        INSERT INTO core.bot_memories (
            memory_id, tenant_id, bot_id, subject_type, subject_id, vendor_id, store_id,
            content, content_hash, provenance, source_kind, source_finding_id,
            source_proposal_id, source_evidence_refs, status, version,
            supersedes_memory_id, created_by, approved_by, approved_at,
            updated_by, expires_at, created_at, updated_at
        )
        VALUES (
            %s, %s, %s, %s, %s, %s, %s,
            %s, %s, 'trusted', 'merchant_note', NULL,
            NULL, '[]'::jsonb, 'active', 1,
            %s, %s, %s, %s,
            %s, %s, %s, %s
        )
        """,
        (
            memory_id,
            tenant_id,
            bot["bot_id"],
            subject_type,
            subject_id,
            vendor_id,
            store_id,
            clean_content,
            content_hash,
            supersedes_memory_id,
            actor_user_id,
            actor_user_id,
            now,
            actor_user_id,
            expires_at,
            now,
            now,
        ),
    )
    _insert_revision(
        conn,
        tenant_id=tenant_id,
        memory_id=memory_id,
        version=1,
        action="created",
        content=clean_content,
        content_hash=content_hash,
        expires_at=expires_at,
        actor_id=actor_user_id,
        note=None,
        now=now,
    )
    if old_memory is not None:
        _mark_memory_superseded(
            conn,
            old_memory=old_memory,
            new_memory_id=memory_id,
            actor_id=actor_user_id,
            now=now,
        )
    _write_audit(
        conn,
        tenant_id=tenant_id,
        actor_id=actor_user_id,
        action="bot_memory.created",
        resource_type="bot_memory",
        resource_id=memory_id,
        data={
            "bot_id": bot["bot_id"],
            "subject_type": subject_type,
            "subject_id": subject_id,
            "version": 1,
            "provenance": "trusted",
            "source_kind": "merchant_note",
            "supersedes_memory_id": supersedes_memory_id,
            "expires_at": fmt_ts(expires_at),
        },
        now=now,
    )
    created = _load_memory_row(conn, tenant_id=tenant_id, bot_id=bot["bot_id"], memory_id=memory_id)
    assert created is not None
    return _serialize_memory(created, now)


def update_bot_memory(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    bot_id: str,
    memory_id: str,
    actor_user_id: str,
    if_match: str | None,
    content: str,
    ttl_days: int | None,
    note: str | None,
    now: datetime,
    settings: CoreSettings,
) -> dict[str, Any]:
    bot = _require_bot(conn, tenant_id=tenant_id, bot_id=bot_id, allow_archived=False)
    try:
        clean_content, content_hash = validate_memory_content(content, max_chars=settings.memory_max_content_chars)
    except ValueError as exc:
        raise _validation_error("content", str(exc)) from exc
    try:
        clean_note = validate_note(note)
    except ValueError as exc:
        raise _validation_error("note", str(exc)) from exc
    new_ttl_days: int | None = None
    if ttl_days is not None:
        try:
            new_ttl_days = validate_ttl_days(
                ttl_days,
                default_days=settings.memory_default_ttl_days,
                max_days=settings.memory_max_ttl_days,
            )
        except ValueError as exc:
            raise _validation_error("ttl_days", str(exc)) from exc

    row = conn.execute(
        """
        SELECT * FROM core.bot_memories
        WHERE tenant_id = %s AND bot_id = %s AND memory_id = %s
        FOR UPDATE
        """,
        (tenant_id, bot["bot_id"], memory_id),
    ).fetchone()
    if row is None:
        raise ProblemError(404, "NOT_FOUND", "Memory not found", "Không tìm thấy ghi nhớ.")
    expected_etag = format_etag(memory_id, int(row["version"]))
    if if_match != expected_etag:
        raise ProblemError(
            412,
            "PRECONDITION_FAILED",
            "Memory changed",
            "Ghi nhớ đã thay đổi ở phiên bản mới hơn. Vui lòng tải lại trước khi lưu.",
        )
    eff_status = effective_memory_status(row["status"], row["expires_at"], now)
    if eff_status != "active":
        raise ProblemError(
            409,
            "INVALID_STATE",
            "Memory cannot be edited",
            "Chỉ có thể sửa ghi nhớ đang còn hiệu lực.",
            current_status=eff_status,
        )
    _ensure_no_duplicate_active_memory(
        conn,
        tenant_id=tenant_id,
        bot_id=bot["bot_id"],
        subject_type=row["subject_type"],
        subject_id=row["subject_id"],
        content_hash=content_hash,
        now=now,
        exclude_memory_id=memory_id,
    )

    from_version = int(row["version"])
    next_version = from_version + 1
    next_expires_at = compute_expires_at(now, new_ttl_days) if new_ttl_days is not None else row["expires_at"]
    conn.execute(
        """
        UPDATE core.bot_memories
        SET content = %s,
            content_hash = %s,
            version = %s,
            expires_at = %s,
            updated_by = %s,
            updated_at = %s
        WHERE tenant_id = %s AND memory_id = %s
        """,
        (clean_content, content_hash, next_version, next_expires_at, actor_user_id, now, tenant_id, memory_id),
    )
    _insert_revision(
        conn,
        tenant_id=tenant_id,
        memory_id=memory_id,
        version=next_version,
        action="edited",
        content=clean_content,
        content_hash=content_hash,
        expires_at=next_expires_at,
        actor_id=actor_user_id,
        note=clean_note,
        now=now,
    )
    _write_audit(
        conn,
        tenant_id=tenant_id,
        actor_id=actor_user_id,
        action="bot_memory.edited",
        resource_type="bot_memory",
        resource_id=memory_id,
        data={
            "bot_id": bot["bot_id"],
            "subject_type": row["subject_type"],
            "subject_id": row["subject_id"],
            "from_version": from_version,
            "to_version": next_version,
            "before_content_hash": row["content_hash"],
            "after_content_hash": content_hash,
            "expires_at": fmt_ts(next_expires_at),
            "note": clean_note,
        },
        now=now,
    )
    updated = _load_memory_row(conn, tenant_id=tenant_id, bot_id=bot["bot_id"], memory_id=memory_id)
    assert updated is not None
    result = _serialize_memory(updated, now)
    result["revisions"] = _load_revisions(conn, tenant_id=tenant_id, memory_id=memory_id)
    return result


def revoke_bot_memory(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    bot_id: str,
    memory_id: str,
    actor_user_id: str,
    if_match: str | None,
    reason: str | None,
    now: datetime,
) -> dict[str, Any]:
    bot = _require_bot(conn, tenant_id=tenant_id, bot_id=bot_id, allow_archived=True)
    try:
        clean_reason = validate_note(reason)
    except ValueError as exc:
        raise _validation_error("reason", str(exc)) from exc

    row = conn.execute(
        """
        SELECT * FROM core.bot_memories
        WHERE tenant_id = %s AND bot_id = %s AND memory_id = %s
        FOR UPDATE
        """,
        (tenant_id, bot["bot_id"], memory_id),
    ).fetchone()
    if row is None:
        raise ProblemError(404, "NOT_FOUND", "Memory not found", "Không tìm thấy ghi nhớ.")
    expected_etag = format_etag(memory_id, int(row["version"]))
    if if_match != expected_etag:
        raise ProblemError(
            412,
            "PRECONDITION_FAILED",
            "Memory changed",
            "Ghi nhớ đã thay đổi ở phiên bản mới hơn. Vui lòng tải lại trước khi thu hồi.",
        )
    eff_status = effective_memory_status(row["status"], row["expires_at"], now)
    if eff_status != "active":
        raise ProblemError(
            409,
            "INVALID_STATE",
            "Memory cannot be revoked",
            "Chỉ có thể thu hồi ghi nhớ đang còn hiệu lực.",
            current_status=eff_status,
        )

    next_version = int(row["version"]) + 1
    conn.execute(
        """
        UPDATE core.bot_memories
        SET status = 'revoked',
            version = %s,
            revoked_by = %s,
            revoked_at = %s,
            revoke_reason = %s,
            updated_by = %s,
            updated_at = %s
        WHERE tenant_id = %s AND memory_id = %s
        """,
        (next_version, actor_user_id, now, clean_reason, actor_user_id, now, tenant_id, memory_id),
    )
    _insert_revision(
        conn,
        tenant_id=tenant_id,
        memory_id=memory_id,
        version=next_version,
        action="revoked",
        content=row["content"],
        content_hash=row["content_hash"],
        expires_at=row["expires_at"],
        actor_id=actor_user_id,
        note=clean_reason,
        now=now,
    )
    _write_audit(
        conn,
        tenant_id=tenant_id,
        actor_id=actor_user_id,
        action="bot_memory.revoked",
        resource_type="bot_memory",
        resource_id=memory_id,
        data={
            "bot_id": bot["bot_id"],
            "subject_type": row["subject_type"],
            "subject_id": row["subject_id"],
            "version": next_version,
            "reason": clean_reason,
        },
        now=now,
    )
    revoked = _load_memory_row(conn, tenant_id=tenant_id, bot_id=bot["bot_id"], memory_id=memory_id)
    assert revoked is not None
    return _serialize_memory(revoked, now)


def list_memory_proposals(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    bot_id: str,
    now: datetime,
    settings: CoreSettings,
    status: str | None = None,
    subject_type: str | None = None,
    subject_id: str | None = None,
    limit: int | None = None,
    cursor: str | None = None,
) -> dict[str, Any]:
    bot = _require_bot(conn, tenant_id=tenant_id, bot_id=bot_id, allow_archived=True)
    page_limit = _resolve_limit(limit, settings)
    clauses = ["p.tenant_id = %s", "p.bot_id = %s"]
    params: list[Any] = [tenant_id, bot["bot_id"]]

    if status == "pending":
        clauses.append("p.status = 'pending' AND p.expires_at > %s")
        params.append(now)
    elif status == "expired":
        clauses.append("(p.status = 'expired' OR (p.status = 'pending' AND p.expires_at <= %s))")
        params.append(now)
    elif status in {"approved", "rejected"}:
        clauses.append("p.status = %s")
        params.append(status)
    elif status is not None:
        raise _validation_error("status", "Trạng thái lọc đề xuất không hợp lệ.")

    if subject_type is not None:
        if subject_type not in {"vendor", "store"}:
            raise _validation_error("subject_type", "Loại đối tượng phải là vendor hoặc store.")
        clauses.append("p.subject_type = %s")
        params.append(subject_type)

    if subject_id is not None:
        if subject_type is not None:
            try:
                validate_subject_pair(subject_type, subject_id)
            except ValueError as exc:
                raise _validation_error("subject_id", str(exc)) from exc
        clauses.append("p.subject_id = %s")
        params.append(subject_id)

    if cursor is not None:
        try:
            cursor_seq = decode_cursor(cursor)
        except ValueError as exc:
            raise _validation_error("cursor", str(exc)) from exc
        clauses.append("p.seq < %s")
        params.append(cursor_seq)

    params.append(page_limit + 1)
    rows = conn.execute(
        f"{_PROPOSAL_SELECT} WHERE {' AND '.join(clauses)} ORDER BY p.seq DESC LIMIT %s",
        tuple(params),
    ).fetchall()
    has_more = len(rows) > page_limit
    page_rows = rows[:page_limit]
    next_cursor = encode_cursor(int(page_rows[-1]["seq"])) if has_more and page_rows else None
    return {
        "items": [_serialize_proposal(dict(r), now) for r in page_rows],
        "next_cursor": next_cursor,
    }


def create_memory_proposal(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    bot_id: str,
    actor_user_id: str,
    subject_type: str,
    subject_id: str,
    content: str,
    ttl_days: int | None,
    supersedes_memory_id: str | None,
    now: datetime,
    settings: CoreSettings,
) -> dict[str, Any]:
    bot = _require_bot(conn, tenant_id=tenant_id, bot_id=bot_id, allow_archived=False)
    try:
        clean_content, content_hash = validate_memory_content(content, max_chars=settings.memory_max_content_chars)
    except ValueError as exc:
        raise _validation_error("content", str(exc)) from exc
    proposed_ttl: int | None = None
    if ttl_days is not None:
        try:
            proposed_ttl = validate_ttl_days(
                ttl_days,
                default_days=settings.memory_default_ttl_days,
                max_days=settings.memory_max_ttl_days,
            )
        except ValueError as exc:
            raise _validation_error("ttl_days", str(exc)) from exc

    _require_subject(conn, tenant_id=tenant_id, subject_type=subject_type, subject_id=subject_id)
    _resolve_supersedes_target(
        conn,
        tenant_id=tenant_id,
        bot_id=bot["bot_id"],
        subject_type=subject_type,
        subject_id=subject_id,
        supersedes_memory_id=supersedes_memory_id,
        now=now,
        lock=False,
    )
    _ensure_no_duplicate_active_memory(
        conn,
        tenant_id=tenant_id,
        bot_id=bot["bot_id"],
        subject_type=subject_type,
        subject_id=subject_id,
        content_hash=content_hash,
        now=now,
    )

    # Close expired pending proposals on the same dedup key so fresh proposals can be submitted.
    conn.execute(
        """
        UPDATE core.memory_proposals
        SET status = 'expired', version = version + 1, updated_at = %s
        WHERE tenant_id = %s
          AND bot_id = %s
          AND subject_type = %s
          AND subject_id = %s
          AND content_hash = %s
          AND status = 'pending'
          AND expires_at <= %s
        """,
        (now, tenant_id, bot["bot_id"], subject_type, subject_id, content_hash, now),
    )

    existing_pending = conn.execute(
        """
        SELECT proposal_id FROM core.memory_proposals
        WHERE tenant_id = %s
          AND bot_id = %s
          AND subject_type = %s
          AND subject_id = %s
          AND content_hash = %s
          AND status = 'pending'
          AND expires_at > %s
        LIMIT 1
        """,
        (tenant_id, bot["bot_id"], subject_type, subject_id, content_hash, now),
    ).fetchone()
    if existing_pending is not None:
        raise ProblemError(
            409,
            "INVALID_STATE",
            "Duplicate pending proposal",
            "Đã có đề xuất đang chờ duyệt với cùng nội dung cho đối tượng này.",
            current_status="pending",
            errors=[{"field": "content", "code": "DUPLICATE_PENDING_PROPOSAL"}],
        )

    proposal_id = new_id("mpr")
    expires_at = compute_expires_at(now, settings.memory_proposal_ttl_days)
    vendor_id = subject_id if subject_type == "vendor" else None
    store_id = subject_id if subject_type == "store" else None

    try:
        conn.execute(
            """
            INSERT INTO core.memory_proposals (
                proposal_id, tenant_id, bot_id, subject_type, subject_id, vendor_id, store_id,
                content, content_hash, provenance, source_kind, source_finding_id,
                source_job_id, source_attempt, source_evidence_refs,
                supersedes_memory_id, proposed_ttl_days, status, version,
                proposed_by_type, proposed_by_id, expires_at, created_at, updated_at
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, 'trusted', 'merchant_proposal', NULL,
                NULL, NULL, '[]'::jsonb,
                %s, %s, 'pending', 1,
                'user', %s, %s, %s, %s
            )
            """,
            (
                proposal_id,
                tenant_id,
                bot["bot_id"],
                subject_type,
                subject_id,
                vendor_id,
                store_id,
                clean_content,
                content_hash,
                supersedes_memory_id,
                proposed_ttl,
                actor_user_id,
                expires_at,
                now,
                now,
            ),
        )
    except psycopg.errors.UniqueViolation as exc:
        raise ProblemError(
            409,
            "INVALID_STATE",
            "Duplicate pending proposal",
            "Đã có đề xuất đang chờ duyệt với cùng nội dung cho đối tượng này.",
            current_status="pending",
            errors=[{"field": "content", "code": "DUPLICATE_PENDING_PROPOSAL"}],
        ) from exc

    _write_audit(
        conn,
        tenant_id=tenant_id,
        actor_id=actor_user_id,
        action="memory_proposal.created",
        resource_type="memory_proposal",
        resource_id=proposal_id,
        data={
            "bot_id": bot["bot_id"],
            "subject_type": subject_type,
            "subject_id": subject_id,
            "provenance": "trusted",
            "source_kind": "merchant_proposal",
            "supersedes_memory_id": supersedes_memory_id,
            "proposed_ttl_days": proposed_ttl,
            "expires_at": fmt_ts(expires_at),
        },
        now=now,
    )
    created = _load_proposal_row(conn, tenant_id=tenant_id, bot_id=bot["bot_id"], proposal_id=proposal_id)
    assert created is not None
    return _serialize_proposal(created, now)


def approve_memory_proposal(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    bot_id: str,
    proposal_id: str,
    actor_user_id: str,
    if_match: str | None,
    ttl_days: int | None,
    note: str | None,
    now: datetime,
    settings: CoreSettings,
) -> dict[str, Any]:
    bot = _require_bot(conn, tenant_id=tenant_id, bot_id=bot_id, allow_archived=False)
    try:
        clean_note = validate_note(note)
    except ValueError as exc:
        raise _validation_error("note", str(exc)) from exc

    prop = conn.execute(
        """
        SELECT * FROM core.memory_proposals
        WHERE tenant_id = %s AND bot_id = %s AND proposal_id = %s
        FOR UPDATE
        """,
        (tenant_id, bot["bot_id"], proposal_id),
    ).fetchone()
    if prop is None:
        raise ProblemError(404, "NOT_FOUND", "Proposal not found", "Không tìm thấy đề xuất ghi nhớ.")
    expected_etag = format_etag(proposal_id, int(prop["version"]))
    if if_match != expected_etag:
        raise ProblemError(
            412,
            "PRECONDITION_FAILED",
            "Proposal changed",
            "Đề xuất đã được xử lý hoặc thay đổi. Vui lòng tải lại.",
        )
    eff_status = effective_proposal_status(prop["status"], prop["expires_at"], now)
    if eff_status != "pending":
        raise ProblemError(
            409,
            "INVALID_STATE",
            "Proposal is not pending",
            "Chỉ có thể duyệt đề xuất đang chờ duyệt và chưa hết hạn.",
            current_status=eff_status,
        )

    desired_ttl = ttl_days if ttl_days is not None else prop["proposed_ttl_days"]
    try:
        resolved_ttl = validate_ttl_days(
            desired_ttl,
            default_days=settings.memory_default_ttl_days,
            max_days=settings.memory_max_ttl_days,
        )
    except ValueError as exc:
        raise _validation_error("ttl_days", str(exc)) from exc

    _require_subject(
        conn,
        tenant_id=tenant_id,
        subject_type=prop["subject_type"],
        subject_id=prop["subject_id"],
    )
    old_memory = _resolve_supersedes_target(
        conn,
        tenant_id=tenant_id,
        bot_id=bot["bot_id"],
        subject_type=prop["subject_type"],
        subject_id=prop["subject_id"],
        supersedes_memory_id=prop["supersedes_memory_id"],
        now=now,
        lock=True,
    )
    _ensure_no_duplicate_active_memory(
        conn,
        tenant_id=tenant_id,
        bot_id=bot["bot_id"],
        subject_type=prop["subject_type"],
        subject_id=prop["subject_id"],
        content_hash=prop["content_hash"],
        now=now,
    )

    memory_id = new_id("mem")
    memory_expires_at = compute_expires_at(now, resolved_ttl)
    vendor_id = prop["subject_id"] if prop["subject_type"] == "vendor" else None
    store_id = prop["subject_id"] if prop["subject_type"] == "store" else None

    try:
        conn.execute(
            """
            INSERT INTO core.bot_memories (
                memory_id, tenant_id, bot_id, subject_type, subject_id, vendor_id, store_id,
                content, content_hash, provenance, source_kind, source_finding_id,
                source_proposal_id, source_evidence_refs, status, version,
                supersedes_memory_id, created_by, approved_by, approved_at,
                updated_by, expires_at, created_at, updated_at
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s,
                %s, %s, 'active', 1,
                %s, %s, %s, %s,
                %s, %s, %s, %s
            )
            """,
            (
                memory_id,
                tenant_id,
                bot["bot_id"],
                prop["subject_type"],
                prop["subject_id"],
                vendor_id,
                store_id,
                prop["content"],
                prop["content_hash"],
                prop["provenance"],
                prop["source_kind"],
                prop["source_finding_id"],
                proposal_id,
                Jsonb(list(prop["source_evidence_refs"] or [])),
                prop["supersedes_memory_id"],
                prop["proposed_by_id"],
                actor_user_id,
                now,
                actor_user_id,
                memory_expires_at,
                now,
                now,
            ),
        )
    except psycopg.errors.UniqueViolation as exc:
        raise ProblemError(
            409,
            "INVALID_STATE",
            "Proposal already approved",
            "Đề xuất này đã được duyệt trước đó.",
            current_status="approved",
        ) from exc

    _insert_revision(
        conn,
        tenant_id=tenant_id,
        memory_id=memory_id,
        version=1,
        action="created",
        content=prop["content"],
        content_hash=prop["content_hash"],
        expires_at=memory_expires_at,
        actor_id=actor_user_id,
        note=clean_note,
        now=now,
    )

    next_prop_version = int(prop["version"]) + 1
    updated_prop = conn.execute(
        """
        UPDATE core.memory_proposals
        SET status = 'approved',
            version = %s,
            reviewed_by = %s,
            reviewed_at = %s,
            decision_note = %s,
            approved_memory_id = %s,
            updated_at = %s
        WHERE tenant_id = %s AND proposal_id = %s AND status = 'pending' AND version = %s
        RETURNING proposal_id
        """,
        (
            next_prop_version,
            actor_user_id,
            now,
            clean_note,
            memory_id,
            now,
            tenant_id,
            proposal_id,
            int(prop["version"]),
        ),
    ).fetchone()
    if updated_prop is None:
        raise ProblemError(
            409,
            "INVALID_STATE",
            "Proposal already decided",
            "Đề xuất đã được xử lý bởi yêu cầu khác.",
        )

    if old_memory is not None:
        _mark_memory_superseded(
            conn,
            old_memory=old_memory,
            new_memory_id=memory_id,
            actor_id=actor_user_id,
            now=now,
        )

    _write_audit(
        conn,
        tenant_id=tenant_id,
        actor_id=actor_user_id,
        action="bot_memory.created",
        resource_type="bot_memory",
        resource_id=memory_id,
        data={
            "bot_id": bot["bot_id"],
            "subject_type": prop["subject_type"],
            "subject_id": prop["subject_id"],
            "version": 1,
            "provenance": prop["provenance"],
            "source_kind": prop["source_kind"],
            "source_proposal_id": proposal_id,
            "source_finding_id": prop["source_finding_id"],
            "supersedes_memory_id": prop["supersedes_memory_id"],
            "expires_at": fmt_ts(memory_expires_at),
        },
        now=now,
    )
    _write_audit(
        conn,
        tenant_id=tenant_id,
        actor_id=actor_user_id,
        action="memory_proposal.approved",
        resource_type="memory_proposal",
        resource_id=proposal_id,
        data={
            "bot_id": bot["bot_id"],
            "subject_type": prop["subject_type"],
            "subject_id": prop["subject_id"],
            "approved_memory_id": memory_id,
            "decision_note": clean_note,
        },
        now=now,
    )

    prop_row = _load_proposal_row(conn, tenant_id=tenant_id, bot_id=bot["bot_id"], proposal_id=proposal_id)
    mem_row = _load_memory_row(conn, tenant_id=tenant_id, bot_id=bot["bot_id"], memory_id=memory_id)
    assert prop_row is not None and mem_row is not None
    return {
        "proposal": _serialize_proposal(prop_row, now),
        "memory": _serialize_memory(mem_row, now),
    }


def reject_memory_proposal(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    bot_id: str,
    proposal_id: str,
    actor_user_id: str,
    if_match: str | None,
    note: str | None,
    now: datetime,
) -> dict[str, Any]:
    bot = _require_bot(conn, tenant_id=tenant_id, bot_id=bot_id, allow_archived=True)
    try:
        clean_note = validate_note(note)
    except ValueError as exc:
        raise _validation_error("note", str(exc)) from exc

    prop = conn.execute(
        """
        SELECT * FROM core.memory_proposals
        WHERE tenant_id = %s AND bot_id = %s AND proposal_id = %s
        FOR UPDATE
        """,
        (tenant_id, bot["bot_id"], proposal_id),
    ).fetchone()
    if prop is None:
        raise ProblemError(404, "NOT_FOUND", "Proposal not found", "Không tìm thấy đề xuất ghi nhớ.")
    expected_etag = format_etag(proposal_id, int(prop["version"]))
    if if_match != expected_etag:
        raise ProblemError(
            412,
            "PRECONDITION_FAILED",
            "Proposal changed",
            "Đề xuất đã được xử lý hoặc thay đổi. Vui lòng tải lại.",
        )
    eff_status = effective_proposal_status(prop["status"], prop["expires_at"], now)
    if eff_status != "pending":
        raise ProblemError(
            409,
            "INVALID_STATE",
            "Proposal is not pending",
            "Chỉ có thể từ chối đề xuất đang chờ duyệt và chưa hết hạn.",
            current_status=eff_status,
        )

    next_prop_version = int(prop["version"]) + 1
    updated_prop = conn.execute(
        """
        UPDATE core.memory_proposals
        SET status = 'rejected',
            version = %s,
            reviewed_by = %s,
            reviewed_at = %s,
            decision_note = %s,
            updated_at = %s
        WHERE tenant_id = %s AND proposal_id = %s AND status = 'pending' AND version = %s
        RETURNING proposal_id
        """,
        (
            next_prop_version,
            actor_user_id,
            now,
            clean_note,
            now,
            tenant_id,
            proposal_id,
            int(prop["version"]),
        ),
    ).fetchone()
    if updated_prop is None:
        raise ProblemError(
            409,
            "INVALID_STATE",
            "Proposal already decided",
            "Đề xuất đã được xử lý bởi yêu cầu khác.",
        )

    _write_audit(
        conn,
        tenant_id=tenant_id,
        actor_id=actor_user_id,
        action="memory_proposal.rejected",
        resource_type="memory_proposal",
        resource_id=proposal_id,
        data={
            "bot_id": bot["bot_id"],
            "subject_type": prop["subject_type"],
            "subject_id": prop["subject_id"],
            "decision_note": clean_note,
        },
        now=now,
    )
    prop_row = _load_proposal_row(conn, tenant_id=tenant_id, bot_id=bot["bot_id"], proposal_id=proposal_id)
    assert prop_row is not None
    return {
        "proposal": _serialize_proposal(prop_row, now),
        "memory": None,
    }
