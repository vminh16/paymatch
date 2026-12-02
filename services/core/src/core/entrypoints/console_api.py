"""Console API (/console/*, port 8002) — internal MoMo staff control plane (C1–C2)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

import httpx
import psycopg
from fastapi import FastAPI, Header, Query, Request
from fastapi.responses import JSONResponse
from paymatch_contracts import ReasonCode
from paymatch_contracts import console as console_models
from paymatch_contracts.console import CreateConsoleToolGrant, RevokeConsoleToolGrant
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from core.control.domain.trace import (
    is_valid_job_id,
    is_valid_tenant_ref,
    project_console_job_summary,
    project_console_job_trace,
)
from core.persistence.db import Database
from core.risk.application.cross_alerts import publish_cross_alert
from core.tools.domain.registry import V1_TOOL_SPECS
from core.shared.clock import Clock, SimWorldClock, SystemClock
from core.shared.config import CoreSettings
from core.shared.errors import ProblemError, install_error_handlers
from core.shared.ids import new_id
from core.shared.jwt_tokens import Ed25519KeyManager, HttpJwksVerifier, JwksVerifier

logger = logging.getLogger(__name__)

VN_TZ = timezone(timedelta(hours=7))

VALID_STAFF_ROLES: frozenset[str] = frozenset(
    {"risk_analyst", "risk_lead", "support_agent", "platform_admin"}
)
RISK_ROLES: frozenset[str] = frozenset({"risk_analyst", "risk_lead"})
CHECKER_ROLES: frozenset[str] = frozenset({"risk_lead"})
EVIDENCE_ROLES: frozenset[str] = frozenset({"support_agent", "risk_lead"})
ACCESS_LOG_ROLES: frozenset[str] = frozenset({"risk_lead", "platform_admin"})
TRACE_ROLES: frozenset[str] = frozenset({"platform_admin", "risk_lead"})
TOOL_ADMIN_ROLES: frozenset[str] = frozenset({"platform_admin"})
VALID_TASK_TYPES: frozenset[str] = frozenset({"investigate_invoice", "question", "report"})
VALID_JOB_STATUSES: frozenset[str] = frozenset({"queued", "running", "completed", "failed"})
SIMO_SUPPORTED_KINDS: frozenset[str] = frozenset({"account_hash", "phone", "tax_id"})
TICKET_ID_RE = re.compile(r"^CS-\d{8}-\d{4}$")
VALID_KS_SCOPES: frozenset[str] = frozenset(
    {"indicator", "tenant", "bot", "tool", "auto_pay_global"}
)
# Indicator kinds that Payment Gate actually extracts and enforces (see gate/domain/hashing.py:extract_indicators)
ENFORCED_INDICATOR_KINDS: frozenset[str] = frozenset(
    {"account_hash", "tax_id", "phone", "merchant_id"}
)
VALID_REASON_CODES: frozenset[str] = frozenset(rc.value for rc in ReasonCode)

_INDICATOR_KIND_LABEL: dict[str, str] = {
    "account_hash": "tài khoản nhận",
    "tax_id": "mã số thuế",
    "phone": "số điện thoại",
    "card_id": "thẻ ảo",
    "merchant_id": "merchant",
}


@dataclass(frozen=True)
class StaffPrincipal:
    staff_id: str
    name: str
    roles: tuple[str, ...]


class CreateStaffSessionBody(BaseModel):
    sso_token: str = Field(..., min_length=1)


class AssignAlertBody(BaseModel):
    assignee_staff_id: str = Field(..., min_length=1)


class DismissAlertBody(BaseModel):
    note: str = Field(..., min_length=1)


class CreateCrossAlertBody(BaseModel):
    alert_id: str | None = None
    indicator_ids: list[str] = Field(..., min_length=1)
    reason_codes: list[ReasonCode] = Field(..., min_length=1)
    note: str = Field(..., min_length=1)


class EngageKillSwitchBody(BaseModel):
    scope: str = Field(..., min_length=1)
    target_id: str | None = None
    reason: str = Field(..., min_length=1)


class CreateReleaseRequestBody(BaseModel):
    reason: str = Field(..., min_length=1)


class RejectReleaseRequestBody(BaseModel):
    note: str = Field(..., min_length=1)


class CreateCaseBody(BaseModel):
    alert_ids: list[str] = Field(default_factory=list)
    summary: str = Field(..., min_length=1)


class CreateCaseActionBody(BaseModel):
    type: str = Field(..., min_length=1)
    payload: dict[str, Any] = Field(default_factory=dict)


class RejectCaseActionBody(BaseModel):
    note: str = Field(..., min_length=1)


class WithdrawCaseActionBody(BaseModel):
    note: str | None = None


class CloseCaseBody(BaseModel):
    note: str = Field(..., min_length=1)


class SimoCheckerPort(Protocol):
    def check_indicator(self, *, kind: str, value_hash: str) -> dict[str, Any]: ...


class HttpSimoChecker:
    def __init__(
        self,
        sim_url: str,
        service_key: str,
        *,
        timeout_s: float = 5.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = sim_url.rstrip("/")
        self._service_key = service_key
        self._timeout_s = timeout_s
        self._transport = transport

    def check_indicator(self, *, kind: str, value_hash: str) -> dict[str, Any]:
        url = f"{self._base_url}/simo/indicators:check"
        try:
            with httpx.Client(timeout=self._timeout_s, transport=self._transport) as client:
                resp = client.get(
                    url,
                    params={"kind": kind, "value_hash": value_hash},
                    headers={"X-Service-Key": self._service_key},
                )
            if resp.status_code >= 500:
                raise ProblemError(
                    503,
                    "UPSTREAM_UNAVAILABLE",
                    "SIMO check unavailable",
                    "Không thể tra cứu danh sách chính thức SIMO lúc này, vui lòng thử lại sau.",
                )
            resp.raise_for_status()
            return dict(resp.json())
        except ProblemError:
            raise
        except Exception as exc:
            raise ProblemError(
                503,
                "UPSTREAM_UNAVAILABLE",
                "SIMO check unavailable",
                "Không thể kết nối dịch vụ tra cứu danh sách chính thức SIMO.",
            ) from exc


class ConsoleGatePort(Protocol):
    def get_intent(self, *, payment_intent_id: str, ticket_id: str) -> dict[str, Any] | None: ...


class HttpConsoleGateClient:
    def __init__(
        self,
        gate_url: str,
        service_key: str,
        *,
        timeout_s: float = 5.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = gate_url.rstrip("/")
        self._service_key = service_key
        self._timeout_s = timeout_s
        self._transport = transport

    def get_intent(self, *, payment_intent_id: str, ticket_id: str) -> dict[str, Any] | None:
        url = f"{self._base_url}/intents/{payment_intent_id}"
        try:
            with httpx.Client(timeout=self._timeout_s, transport=self._transport) as client:
                resp = client.get(
                    url,
                    headers={
                        "X-Service-Key": self._service_key,
                        "X-Ticket-Id": ticket_id,
                    },
                )
            if resp.status_code == 404:
                return None
            if resp.status_code >= 500:
                raise ProblemError(
                    503,
                    "UPSTREAM_UNAVAILABLE",
                    "Payment Gate unavailable",
                    "Không thể tra cứu chi tiết lệnh thanh toán từ Payment Gate.",
                )
            resp.raise_for_status()
            return dict(resp.json())
        except ProblemError:
            raise
        except Exception as exc:
            raise ProblemError(
                503,
                "UPSTREAM_UNAVAILABLE",
                "Payment Gate unavailable",
                "Không thể kết nối Payment Gate để lấy chi tiết giao dịch.",
            ) from exc


_SAFE_PI_REF_RE = re.compile(r"^pi_[A-Za-z0-9_-]{2,60}$")
_SAFE_RAIL_REF_RE = re.compile(r"^(?=.*[A-Za-z])[A-Za-z0-9_-]{3,64}$")
_SAFE_INVOICE_REF_RE = re.compile(r"^[0-9]{10}(?:-[0-9]{3})?:[1-9][A-Z0-9]{2,10}:[0-9]{1,8}$")
_SAFE_DOC_ID_RE = re.compile(r"^doc_[A-Za-z0-9_-]{2,60}$")


def _ref_fingerprint(kind: str, value: str, secret: str) -> str:
    """Keyed HMAC of a lookup reference that did not resolve: the audit links repeats without storing typed text."""
    digest = hmac.new(secret.encode("utf-8"), f"evidence-ref:{kind}:{value}".encode("utf-8"), hashlib.sha256)
    return f"{kind}:hmac_{digest.hexdigest()[:16]}"

_FORMAT_LABEL: dict[str, str] = {
    "xml": "Hóa đơn điện tử (XML)",
    "pdf": "Chứng từ PDF",
    "image": "Chứng từ hình ảnh",
}
_SEV_LABEL: dict[str, str] = {
    "green": "Xanh",
    "yellow": "Vàng",
    "red": "Đỏ",
}


def _render_masked_document_from_fields(row: dict[str, Any], *, ticket_id: str) -> str:
    """Render masked summary of current record & source strictly from typed allowlisted DB fields (never raw XML/PDF/image)."""
    fmt = str(row.get("format") or "xml")
    if fmt != "xml":
        return (
            "Bản tóm tắt hồ sơ hóa đơn hiện tại (không hiển thị trực tiếp tệp PDF/ảnh; "
            "đối chiếu bằng dấu vân tay SHA-256 tệp gốc bên dưới).\n"
            f"- Mã ticket: {ticket_id}\n"
            f"- MST người bán: {row.get('seller_tax_id') or '—'}\n"
            f"- Ký hiệu / Số: {row.get('symbol') or '—'} / {row.get('invoice_number') or '—'}\n"
            f"- SHA-256 tệp gốc: {row.get('sha256') or '—'}"
        )

    total = row.get("total_vnd")
    total_str = f"{int(total):,} đ".replace(",", ".") if total is not None else "Chưa có"
    sev = _SEV_LABEL.get(str(row.get("severity") or ""), "Chưa đánh giá")
    issued = row.get("issued_on")
    issued_str = issued.isoformat() if hasattr(issued, "isoformat") else (str(issued) if issued else "—")
    lines = [
        f"Bản tóm tắt hồ sơ hóa đơn hiện tại (đã che thông tin cá nhân — không phải bản gốc; Ticket: {ticket_id})",
        f"- Nguồn tệp gốc: {_FORMAT_LABEL.get(fmt, fmt)}",
        f"- Tên nhà cung cấp (danh bạ hiện tại): {row.get('seller_name') or 'Chưa đăng ký trong danh bạ'}",
        f"- Mã số thuế người bán: {row.get('seller_tax_id') or '—'}",
        f"- Ký hiệu / Số hóa đơn: {row.get('symbol') or '—'} / {row.get('invoice_number') or '—'}",
        f"- Ngày phát hành: {issued_str}",
        f"- Tổng tiền thanh toán: {total_str}",
        f"- Mức đánh giá hiện tại: {sev}",
        f"- Số điện thoại (đã che): {row.get('seller_phone_masked') or '—'}",
        f"- SHA-256 tệp gốc: {row.get('sha256') or '—'}",
    ]
    return "\n".join(lines)


def _format_case(row: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    created_by = row["created_by"]
    closed_by = row.get("closed_by")
    return {
        "case_id": row["case_id"],
        "alert_ids": list(row.get("alert_ids") or []),
        "status": row["status"],
        "summary": row["summary"],
        "created_by": created_by,
        "created_by_name": names.get(created_by),
        "close_note": row.get("close_note"),
        "closed_by": closed_by,
        "closed_by_name": names.get(closed_by) if closed_by else None,
        "closed_at": _iso(row.get("closed_at")),
        "created_at": _iso(row["created_at"]),
        "pending_action_count": int(row.get("pending_action_count") or 0),
        "pending_checker_count": int(row.get("pending_checker_count") or 0),
    }


def _format_case_action(row: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    maker = row["maker"]
    checker = row.get("checker")
    return {
        "action_id": row["action_id"],
        "case_id": row["case_id"],
        "type": row["type"],
        "payload": dict(row.get("payload") or {}),
        "maker": maker,
        "maker_name": names.get(maker),
        "checker": checker,
        "checker_name": names.get(checker) if checker else None,
        "decision_note": row.get("decision_note"),
        "status": row["status"],
        "created_at": _iso(row["created_at"]),
        "decided_at": _iso(row.get("decided_at")),
    }


def _format_access_log_entry(row: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    staff_id = row["staff_id"]
    return {
        "log_id": row["log_id"],
        "ticket_id": row["ticket_id"],
        "staff_id": staff_id,
        "staff_name": names.get(staff_id),
        "resource_type": row["resource_type"],
        "resource_id": row["resource_id"],
        "outcome": row.get("outcome") or "ok",
        "accessed_at": _iso(row["accessed_at"]),
    }


def _iso(dt: datetime | str | None) -> str | None:
    if dt is None:
        return None
    if isinstance(dt, str):
        return dt
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(VN_TZ).isoformat(timespec="seconds")


def _extract_trace_id(traceparent: str | None) -> str | None:
    if not traceparent:
        return None
    parts = traceparent.split("-")
    return parts[1] if len(parts) >= 2 and len(parts[1]) == 32 else None


def _hash_payload(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _encode_cursor(created_at: datetime, item_id: str) -> str:
    """Keep full microsecond precision so items created within the same second are never skipped."""
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    raw = json.dumps(
        {"ts": created_at.astimezone(timezone.utc).isoformat(), "id": item_id},
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        padding = "=" * (-len(cursor) % 4)
        obj = json.loads(base64.urlsafe_b64decode(cursor + padding).decode("utf-8"))
        ts = datetime.fromisoformat(obj["ts"])
        item_id = str(obj["id"])
        return ts, item_id
    except Exception as exc:
        raise ProblemError(
            400,
            "VALIDATION_FAILED",
            "Invalid cursor",
            "Con trỏ phân trang không hợp lệ.",
            errors=[{"field": "cursor", "code": "invalid"}],
        ) from exc


def _staff_names(conn: psycopg.Connection, staff_ids: set[str]) -> dict[str, str]:
    clean = [s for s in staff_ids if s]
    if not clean:
        return {}
    rows = conn.execute(
        "SELECT staff_id, name FROM control.staff_users WHERE staff_id = ANY(%s)",
        (clean,),
    ).fetchall()
    return {r["staff_id"]: r["name"] for r in rows}


def _claim_idempotency(
    conn: psycopg.Connection,
    *,
    staff_id: str,
    method: str,
    path: str,
    key: str | None,
    request_hash: str,
    now: datetime,
) -> tuple[int, dict[str, Any]] | None:
    """Atomically claim an Idempotency-Key before side effects (24h TTL; serializes concurrent duplicates)."""
    if not key or len(key) > 64:
        raise ProblemError(
            400,
            "VALIDATION_FAILED",
            "Missing or invalid Idempotency-Key",
            "Thiếu mã chống trùng thao tác (Idempotency-Key từ 1 đến 64 ký tự).",
            errors=[{"field": "Idempotency-Key", "code": "required"}],
        )
    cutoff = now - timedelta(hours=24)
    conn.execute(
        """
        DELETE FROM control.console_idempotency_keys
        WHERE staff_id = %s AND method = %s AND path = %s AND idempotency_key = %s
          AND created_at < %s
        """,
        (staff_id, method, path, key, cutoff),
    )
    for _ in range(2):
        claimed = conn.execute(
            """
            INSERT INTO control.console_idempotency_keys (
                staff_id, method, path, idempotency_key, request_hash, status_code, response_body, created_at
            )
            VALUES (%s, %s, %s, %s, %s, NULL, NULL, %s)
            ON CONFLICT (staff_id, method, path, idempotency_key) DO NOTHING
            RETURNING created_at
            """,
            (staff_id, method, path, key, request_hash, now),
        ).fetchone()
        if claimed is not None:
            return None

        # Another transaction holds or committed this key; FOR UPDATE waits for it to commit or roll back.
        row = conn.execute(
            """
            SELECT request_hash, status_code, response_body
            FROM control.console_idempotency_keys
            WHERE staff_id = %s AND method = %s AND path = %s AND idempotency_key = %s
            FOR UPDATE
            """,
            (staff_id, method, path, key),
        ).fetchone()
        if row is None:
            # Concurrent writer rolled back; retry claim once.
            continue
        if row["request_hash"] != request_hash:
            raise ProblemError(
                409,
                "IDEMPOTENCY_KEY_REUSED",
                "Idempotency key reused with different payload",
                "Mã chống trùng thao tác đã được dùng cho một yêu cầu khác trong 24 giờ qua.",
            )
        if row["status_code"] is None or row["response_body"] is None:
            raise ProblemError(
                409,
                "IDEMPOTENCY_KEY_REUSED",
                "Idempotency key in progress",
                "Yêu cầu cùng mã chống trùng đang được xử lý, vui lòng thử lại sau.",
            )
        return int(row["status_code"]), dict(row["response_body"])

    raise ProblemError(
        409,
        "IDEMPOTENCY_KEY_REUSED",
        "Idempotency key contention",
        "Yêu cầu trùng mã chống lặp đang được xử lý song song, vui lòng thử lại.",
    )


def _lookup_idempotency(
    conn: psycopg.Connection,
    *,
    staff_id: str,
    method: str,
    path: str,
    key: str | None,
    request_hash: str,
    now: datetime,
) -> tuple[int, dict[str, Any]] | None:
    """Read-only idempotency check (does not insert a pending claim row)."""
    if not key or not (1 <= len(key) <= 64):
        raise ProblemError(
            400,
            "VALIDATION_FAILED",
            "Missing or invalid Idempotency-Key",
            "Thiếu mã chống trùng thao tác (Idempotency-Key từ 1 đến 64 ký tự).",
            errors=[{"field": "Idempotency-Key", "code": "required"}],
        )
    cutoff = now - timedelta(hours=24)
    row = conn.execute(
        """
        SELECT request_hash, status_code, response_body, created_at
        FROM control.console_idempotency_keys
        WHERE staff_id = %s AND method = %s AND path = %s AND idempotency_key = %s
        """,
        (staff_id, method, path, key),
    ).fetchone()
    if row is None or row["created_at"] < cutoff:
        return None
    if row["request_hash"] != request_hash:
        raise ProblemError(
            409,
            "IDEMPOTENCY_KEY_REUSED",
            "Idempotency key reused with different payload",
            "Mã chống trùng thao tác đã được dùng cho một yêu cầu khác trong 24 giờ qua.",
        )
    if row["status_code"] is None or row["response_body"] is None:
        raise ProblemError(
            409,
            "IDEMPOTENCY_KEY_REUSED",
            "Idempotency key in progress",
            "Yêu cầu cùng mã chống trùng đang được xử lý, vui lòng thử lại sau.",
        )
    return int(row["status_code"]), dict(row["response_body"])


def _finalize_idempotency(
    conn: psycopg.Connection,
    *,
    staff_id: str,
    method: str,
    path: str,
    key: str,
    status_code: int,
    response_body: dict[str, Any],
) -> None:
    conn.execute(
        """
        UPDATE control.console_idempotency_keys
        SET status_code = %s, response_body = %s
        WHERE staff_id = %s AND method = %s AND path = %s AND idempotency_key = %s
        """,
        (status_code, Jsonb(response_body), staff_id, method, path, key),
    )


def _format_indicator(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "indicator_id": row["indicator_id"],
        "kind": row["kind"],
        "value_hash": row["value_hash"],
        "first_seen_at": _iso(row["first_seen_at"]),
        "flags_count": int(row["flags_count"]),
    }


def _format_alert(row: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    assignee = row.get("assignee")
    return {
        "alert_id": row["alert_id"],
        "indicator_ids": list(row.get("indicator_ids") or []),
        "reason_codes": list(row.get("reason_codes") or []),
        "source": row["source"],
        "source_tenant_count": int(row["source_tenant_count"]),
        "status": row["status"],
        "assignee": assignee,
        "assignee_name": names.get(assignee) if assignee else None,
        "dismiss_note": row.get("dismiss_note"),
        "created_at": _iso(row["created_at"]),
    }


def _format_release_request(row: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    maker = row["maker"]
    checker = row.get("checker")
    return {
        "request_id": row["request_id"],
        "kill_switch_id": row["kill_switch_id"],
        "reason": row["reason"],
        "maker": maker,
        "maker_name": names.get(maker),
        "checker": checker,
        "checker_name": names.get(checker) if checker else None,
        "decision_note": row.get("decision_note"),
        "status": row["status"],
        "created_at": _iso(row["created_at"]),
        "decided_at": _iso(row.get("decided_at")),
    }


def _target_label(
    row: dict[str, Any],
    bot_names: dict[str, str],
    tool_names: dict[str, str],
    tenant_labels: dict[str, str],
) -> str:
    scope = row.get("scope")
    target_id = row.get("target_id")
    val = row.get("value") if isinstance(row.get("value"), dict) else {}
    if scope == "auto_pay_global" or not target_id:
        return "toàn mạng"
    if scope == "indicator":
        kind = val.get("indicator_kind")
        vhash = val.get("value_hash")
        if kind and vhash:
            label = _INDICATOR_KIND_LABEL.get(kind, kind)
            return f"{label} {str(vhash)[:12]}…"
        return str(target_id)
    if scope == "bot":
        return bot_names.get(str(target_id), str(target_id))
    if scope == "tool":
        return tool_names.get(str(target_id), str(target_id))
    if scope == "tenant":
        return tenant_labels.get(str(target_id), "Chuỗi cửa hàng")
    return str(target_id)


def _format_kill_switch(
    row: dict[str, Any],
    names: dict[str, str],
    bot_names: dict[str, str],
    tool_names: dict[str, str],
    tenant_labels: dict[str, str],
    release_requests: list[dict[str, Any]],
) -> dict[str, Any]:
    engaged_by = row.get("engaged_by") or ""
    released_by = row.get("released_by")
    return {
        "kill_switch_id": row["policy_id"],
        "scope": row["scope"],
        "target_id": row.get("target_id"),
        "target_label": _target_label(row, bot_names, tool_names, tenant_labels),
        "status": row["status"],
        "reason": row.get("reason") or "",
        "engaged_by": engaged_by,
        "engaged_by_name": names.get(engaged_by),
        "engaged_at": _iso(row.get("engaged_at") or row.get("updated_at")),
        "released_by": released_by,
        "released_by_name": names.get(released_by) if released_by else None,
        "released_at": _iso(row.get("released_at")),
        "release_requests": release_requests,
    }


def _load_tenant_labels(conn: psycopg.Connection) -> dict[str, str]:
    rows = conn.execute(
        "SELECT tenant_id, display_label FROM control.list_kill_switch_tenant_targets()"
    ).fetchall()
    return {r["tenant_id"]: r["display_label"] for r in rows}


def _load_bot_names(conn: psycopg.Connection) -> dict[str, str]:
    rows = conn.execute(
        "SELECT bot_id, display_name FROM control.list_kill_switch_bot_targets()"
    ).fetchall()
    return {r["bot_id"]: r["display_name"] for r in rows}


def _load_tool_names(conn: psycopg.Connection) -> dict[str, str]:
    rows = conn.execute(
        "SELECT tool_id, display_name FROM control.list_kill_switch_tool_targets()"
    ).fetchall()
    return {r["tool_id"]: r["display_name"] for r in rows}


def create_console_app(
    settings: CoreSettings | None = None,
    *,
    db: Database | None = None,
    jwks_verifier: JwksVerifier | None = None,
    session_keys: Ed25519KeyManager | None = None,
    clock: Clock | None = None,
    simo_checker: SimoCheckerPort | None = None,
    gate_evidence_client: ConsoleGatePort | None = None,
) -> FastAPI:
    cfg = settings or CoreSettings.from_env()
    database = db or Database(cfg.database_url)
    business_clock = clock or (
        SimWorldClock(cfg.sim_url, cfg.sim_core_service_key) if cfg.demo_mode else SystemClock()
    )
    wall_clock = SystemClock()
    keys = session_keys or Ed25519KeyManager(cfg.session_signing_key_pem)
    verifier: JwksVerifier = jwks_verifier or HttpJwksVerifier(
        cfg.sim_url,
        cfg.sim_core_service_key,
        expected_issuer=cfg.identity_jwt_issuer,
        clock=wall_clock,
    )
    simo: SimoCheckerPort = simo_checker or HttpSimoChecker(
        cfg.sim_url, cfg.sim_core_service_key
    )
    gate_client: ConsoleGatePort = gate_evidence_client or HttpConsoleGateClient(
        cfg.gate_url, cfg.gate_core_service_key
    )
    tenant_ref_salt = os.getenv("TENANT_REF_HMAC_SECRET", cfg.tenant_ref_hmac_secret)
    known_tool_ids = frozenset(V1_TOOL_SPECS.keys())

    app = FastAPI(title="PayMatch Console API", version="0.1.0")
    install_error_handlers(app)

    def _authenticate(authorization: str | None) -> StaffPrincipal:
        if not authorization or not authorization.startswith("Bearer "):
            raise ProblemError(
                401,
                "UNAUTHENTICATED",
                "Missing staff session token",
                "Cần đăng nhập tài khoản nhân viên MoMo để thực hiện thao tác này.",
            )
        token = authorization[len("Bearer ") :].strip()
        claims = keys.verify(
            token,
            audience="console-api",
            issuer="core",
            now_ts=int(wall_clock.now().timestamp()),
        )
        staff_id = str(claims.get("sub") or "")
        name = str(claims.get("name") or "")
        roles = tuple(str(r) for r in (claims.get("roles") or []) if r in VALID_STAFF_ROLES)
        if not staff_id or not roles:
            raise ProblemError(
                401,
                "UNAUTHENTICATED",
                "Invalid staff session",
                "Phiên nhân viên không hợp lệ, vui lòng đăng nhập lại.",
            )
        return StaffPrincipal(staff_id=staff_id, name=name, roles=roles)

    def _require_roles(principal: StaffPrincipal, allowed: frozenset[str], action_label: str) -> None:
        if not (set(principal.roles) & allowed):
            raise ProblemError(
                403,
                "FORBIDDEN",
                "Insufficient staff role",
                f"Tài khoản hiện tại không có quyền {action_label}.",
            )

    def _read_tool_rows(sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        with database.connect() as conn:
            try:
                rows = conn.execute(sql, params).fetchall()
            except psycopg.errors.InsufficientPrivilege as exc:
                raise ProblemError(403, "FORBIDDEN", "Staff role required", "Quyền nhân viên đã thay đổi.") from exc
        return [
            {**row, "created_at": _iso(row["created_at"])} if "created_at" in row else row for row in rows
        ]

    def _tool_page(rows: list[dict[str, Any]], limit: int, offset: int) -> dict[str, Any]:
        return {"items": rows[:limit], "next_cursor": str(offset + limit) if len(rows) > limit else None}

    @app.get("/console/tenants")
    def list_tool_tenants(
        authorization: str | None = Header(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        cursor: str | None = Query(default=None, pattern=r"^[0-9]{1,9}$"),
    ) -> dict[str, Any]:
        principal = _authenticate(authorization)
        _require_roles(principal, TRACE_ROLES, "xem danh mục chuỗi cửa hàng")
        offset = int(cursor or "0")
        rows = _read_tool_rows(
            "SELECT * FROM control.console_tool_tenants(%s, %s, %s)", (principal.staff_id, limit + 1, offset)
        )
        return _tool_page(rows, limit, offset)

    @app.get("/console/tools")
    def list_console_tools(authorization: str | None = Header(default=None)) -> list[dict[str, Any]]:
        principal = _authenticate(authorization)
        _require_roles(principal, TOOL_ADMIN_ROLES, "xem danh mục công cụ")
        return _read_tool_rows("SELECT * FROM control.console_tool_catalog(%s)", (principal.staff_id,))

    @app.get("/console/tool-grants")
    def list_console_tool_grants(
        authorization: str | None = Header(default=None),
        tenant_id: str | None = Query(default=None, min_length=1, max_length=64),
        tool_id: str | None = Query(default=None, min_length=1, max_length=64),
        limit: int = Query(default=50, ge=1, le=200),
        cursor: str | None = Query(default=None, pattern=r"^[0-9]{1,9}$"),
    ) -> dict[str, Any]:
        principal = _authenticate(authorization)
        _require_roles(principal, TOOL_ADMIN_ROLES, "xem quyền công cụ")
        offset = int(cursor or "0")
        rows = _read_tool_rows(
            "SELECT * FROM control.console_tool_grants(%s, %s, %s, %s, %s)",
            (principal.staff_id, tenant_id, tool_id, limit + 1, offset),
        )
        return _tool_page(rows, limit, offset)

    @app.get("/console/audit-log")
    def list_console_tool_grant_audit(
        authorization: str | None = Header(default=None),
        tenant_id: str | None = Query(default=None, min_length=1, max_length=64),
        tool_id: str | None = Query(default=None, min_length=1, max_length=64),
        limit: int = Query(default=50, ge=1, le=200),
        cursor: str | None = Query(default=None, pattern=r"^[0-9]{1,9}$"),
    ) -> dict[str, Any]:
        principal = _authenticate(authorization)
        _require_roles(principal, TRACE_ROLES, "xem nhật ký quyền công cụ")
        offset = int(cursor or "0")
        rows = _read_tool_rows(
            "SELECT * FROM control.console_tool_grant_history(%s, %s, %s, %s, %s)",
            (principal.staff_id, tenant_id, tool_id, limit + 1, offset),
        )
        return _tool_page(rows, limit, offset)

    def _change_tool_grant(
        authorization: str | None,
        idempotency_key: str | None,
        path: str,
        body: CreateConsoleToolGrant | RevokeConsoleToolGrant,
        grant_id: str | None = None,
    ) -> JSONResponse:
        principal = _authenticate(authorization)
        _require_roles(principal, TOOL_ADMIN_ROLES, "thay đổi quyền công cụ")
        now = wall_clock.now()
        enable = isinstance(body, CreateConsoleToolGrant)
        status = 201 if enable else 200
        with database.connect(role="staff") as conn:
            with conn.transaction():
                cached = _claim_idempotency(
                    conn, staff_id=principal.staff_id, method="POST", path=path,
                    key=idempotency_key, request_hash=_hash_payload(body.model_dump()), now=now,
                )
                if cached is not None:
                    return JSONResponse(status_code=cached[0], content=cached[1])
                conn.execute("SET LOCAL ROLE console_api")
                if enable:
                    args = (principal.staff_id, True, new_id("grt"), body.tenant_id, body.tool_id, None, False)
                else:
                    args = (principal.staff_id, False, grant_id, None, None, body.reason.strip(), body.confirm_required_prefetch or False)
                try:
                    response = conn.execute(
                        "SELECT control.console_set_tool_grant(%s, %s, %s, %s, %s, %s, %s) AS result", args,
                    ).fetchone()["result"]
                except psycopg.errors.InsufficientPrivilege as exc:
                    raise ProblemError(403, "FORBIDDEN", "Staff role required", "Quyền nhân viên đã thay đổi.") from exc
                code = response.get("error")
                if code == "NOT_FOUND":
                    raise ProblemError(404, code, "Tool grant target not found", "Không tìm thấy công cụ, chuỗi hoặc quyền.")
                if code == "VALIDATION_FAILED":
                    raise ProblemError(400, code, "Reason required", "Nhập lý do thu hồi quyền công cụ.")
                if code == "INVALID_STATE":
                    raise ProblemError(
                        409, code, "Required prefetch confirmation",
                        "Thu hồi công cụ này có thể chuyển hóa đơn sang kiểm tra thủ công. Hãy xác nhận.",
                        errors=[{"field": "confirm_required_prefetch", "code": "required",
                                 "detail": ", ".join(response["required_bot_ids"])}],
                    )
                conn.execute("SET LOCAL ROLE staff")
                for bot in response.pop("disabled_bots"):
                    conn.execute(
                        """
                        INSERT INTO core.outbox (event_id, type, occurred_at, tenant_id, data)
                        VALUES (%s, 'bot.status_changed', %s, %s, %s)
                        """,
                        (new_id("evt"), now, response["tenant_id"], Jsonb({**bot, "from": "active", "to": "disabled"})),
                    )
                _finalize_idempotency(
                    conn, staff_id=principal.staff_id, method="POST", path=path,
                    key=idempotency_key or "", status_code=status, response_body=response,
                )
        return JSONResponse(status_code=status, content=response)

    @app.post("/console/tool-grants", status_code=201)
    def create_console_tool_grant(
        body: CreateConsoleToolGrant,
        request: Request,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        return _change_tool_grant(authorization, idempotency_key, request.url.path, body)

    @app.post("/console/tool-grants/{grant_id}:revoke")
    def revoke_console_tool_grant(
        grant_id: str,
        body: RevokeConsoleToolGrant,
        request: Request,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        return _change_tool_grant(authorization, idempotency_key, request.url.path, body, grant_id)

    @app.get("/console/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "service": "console-api"}

    @app.get("/console/readyz")
    def readyz() -> dict[str, str]:
        if not database.ping():
            raise ProblemError(
                503,
                "UPSTREAM_UNAVAILABLE",
                "Database unavailable",
                "Không thể kết nối cơ sở dữ liệu.",
            )
        return {"status": "ready", "service": "console-api"}

    @app.post("/console/auth/session")
    def create_session(body: CreateStaffSessionBody) -> dict[str, Any]:
        claims = verifier.verify_staff_sso_token(body.sso_token)
        staff_id = str(claims.get("sub") or "")
        if not staff_id:
            raise ProblemError(
                401,
                "UNAUTHENTICATED",
                "Invalid SSO token",
                "Token đăng nhập nhân viên không hợp lệ.",
            )
        with database.connect(role="staff") as conn:
            user_row = conn.execute(
                "SELECT staff_id, name FROM control.staff_users WHERE staff_id = %s",
                (staff_id,),
            ).fetchone()
            if user_row is None:
                raise ProblemError(
                    401,
                    "UNAUTHENTICATED",
                    "Unknown staff account",
                    "Tài khoản nhân viên chưa được cấp quyền truy cập Console.",
                )
            role_rows = conn.execute(
                "SELECT role FROM control.staff_roles WHERE staff_id = %s ORDER BY role ASC",
                (staff_id,),
            ).fetchall()
        roles = [r["role"] for r in role_rows if r["role"] in VALID_STAFF_ROLES]
        if not roles:
            raise ProblemError(
                403,
                "FORBIDDEN",
                "No staff roles assigned",
                "Tài khoản nhân viên chưa được gán vai trò trên Console.",
            )
        now_wall = wall_clock.now()
        iat = int(now_wall.timestamp())
        exp = iat + cfg.session_ttl_seconds
        staff_jwt = keys.sign(
            {
                "iss": "core",
                "aud": "console-api",
                "sub": user_row["staff_id"],
                "name": user_row["name"],
                "roles": roles,
                "iat": iat,
                "exp": exp,
                "jti": new_id("jti"),
            }
        )
        expires_at = datetime.fromtimestamp(exp, tz=VN_TZ).isoformat(timespec="seconds")
        return {
            "staff_jwt": staff_jwt,
            "expires_at": expires_at,
            "staff": {
                "staff_id": user_row["staff_id"],
                "name": user_row["name"],
                "roles": roles,
            },
        }

    @app.get("/console/me")
    def get_me(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        principal = _authenticate(authorization)
        return {
            "staff_id": principal.staff_id,
            "name": principal.name,
            "roles": list(principal.roles),
        }

    @app.get("/console/alerts")
    def list_alerts(
        status: str | None = Query(default=None),
        source: str | None = Query(default=None),
        reason_code: str | None = Query(default=None),
        created_from: str | None = Query(default=None),
        cursor: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _authenticate(authorization)
        _require_roles(principal, RISK_ROLES, "xem danh sách cảnh báo rủi ro")

        where: list[str] = ["TRUE"]
        params: list[Any] = []
        if status:
            where.append("status = %s")
            params.append(status)
        if source:
            where.append("source = %s")
            params.append(source)
        if reason_code:
            if reason_code not in VALID_REASON_CODES:
                raise ProblemError(
                    400,
                    "VALIDATION_FAILED",
                    "Invalid reason_code",
                    "Mã lý do lọc không hợp lệ.",
                    errors=[{"field": "reason_code", "code": "invalid"}],
                )
            where.append("%s = ANY(reason_codes)")
            params.append(reason_code)
        if created_from:
            try:
                cf_dt = datetime.fromisoformat(created_from)
            except ValueError as exc:
                raise ProblemError(
                    400,
                    "VALIDATION_FAILED",
                    "Invalid created_from timestamp",
                    "Mốc thời gian lọc không hợp lệ.",
                    errors=[{"field": "created_from", "code": "invalid"}],
                ) from exc
            where.append("created_at >= %s")
            params.append(cf_dt)
        if cursor:
            cur_ts, cur_id = _decode_cursor(cursor)
            where.append("(created_at, alert_id) < (%s, %s)")
            params.extend([cur_ts, cur_id])

        params.append(limit + 1)
        with database.connect(role="staff") as conn:
            rows = conn.execute(
                f"""
                SELECT alert_id, indicator_ids, reason_codes, source, source_tenant_count,
                       status, assignee, dismiss_note, created_at
                FROM risk.alerts
                WHERE {' AND '.join(where)}
                ORDER BY created_at DESC, alert_id DESC
                LIMIT %s
                """,
                params,
            ).fetchall()
            has_more = len(rows) > limit
            page_rows = rows[:limit]
            names = _staff_names(conn, {r["assignee"] for r in page_rows if r.get("assignee")})

        items = [_format_alert(r, names) for r in page_rows]
        next_cursor = (
            _encode_cursor(page_rows[-1]["created_at"], page_rows[-1]["alert_id"])
            if has_more and page_rows
            else None
        )
        return {"items": items, "next_cursor": next_cursor}

    @app.get("/console/alerts/{alert_id}")
    def get_alert(
        alert_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _authenticate(authorization)
        _require_roles(principal, RISK_ROLES, "xem chi tiết cảnh báo rủi ro")

        with database.connect(role="staff") as conn:
            row = conn.execute(
                """
                SELECT alert_id, indicator_ids, reason_codes, source, source_refs,
                       source_tenant_count, status, assignee, dismiss_note, created_at
                FROM risk.alerts
                WHERE alert_id = %s
                """,
                (alert_id,),
            ).fetchone()
            if row is None:
                raise ProblemError(404, "NOT_FOUND", "Alert not found", "Không tìm thấy cảnh báo.")

            ind_ids = list(row.get("indicator_ids") or [])
            ind_rows = (
                conn.execute(
                    """
                    SELECT indicator_id, kind, value_hash, first_seen_at, flags_count
                    FROM risk.indicators
                    WHERE indicator_id = ANY(%s)
                    ORDER BY first_seen_at ASC
                    """,
                    (ind_ids,),
                ).fetchall()
                if ind_ids
                else []
            )
            occ_rows = conn.execute(
                """
                SELECT tenant_ref, reason_codes, occurred_at
                FROM risk.alert_occurrences
                WHERE alert_id = %s
                ORDER BY occurred_at DESC
                """,
                (alert_id,),
            ).fetchall()
            names = _staff_names(conn, {row["assignee"]} if row.get("assignee") else set())

        occurrences = [
            {
                "tenant_ref": o["tenant_ref"],
                "at": _iso(o["occurred_at"]),
                "reason_codes": list(o.get("reason_codes") or []),
            }
            for o in occ_rows
        ]
        if not occurrences and row.get("source_refs"):
            occurrences = [
                {
                    "tenant_ref": ref,
                    "at": _iso(row["created_at"]),
                    "reason_codes": list(row.get("reason_codes") or []),
                }
                for ref in row["source_refs"]
            ]

        result = _format_alert(row, names)
        result["indicators"] = [_format_indicator(i) for i in ind_rows]
        result["occurrences"] = occurrences
        return result

    @app.post("/console/alerts/{alert_id}:assign")
    def assign_alert(
        alert_id: str,
        body: AssignAlertBody,
        request: Request,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        principal = _authenticate(authorization)
        _require_roles(principal, RISK_ROLES, "nhận hoặc giao xử lý cảnh báo")
        req_hash = _hash_payload(body.model_dump())
        path = request.url.path
        now = business_clock.now()
        now_wall = wall_clock.now()

        with database.connect(role="staff") as conn:
            with conn.transaction():
                cached = _claim_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key,
                    request_hash=req_hash,
                    now=now_wall,
                )
                if cached is not None:
                    return JSONResponse(status_code=cached[0], content=cached[1])

                assignee_row = conn.execute(
                    "SELECT staff_id, name FROM control.staff_users WHERE staff_id = %s",
                    (body.assignee_staff_id,),
                ).fetchone()
                if assignee_row is None:
                    raise ProblemError(
                        404,
                        "NOT_FOUND",
                        "Assignee not found",
                        "Không tìm thấy nhân viên được giao xử lý.",
                    )

                row = conn.execute(
                    """
                    SELECT alert_id, indicator_ids, reason_codes, source, source_tenant_count,
                           status, assignee, dismiss_note, created_at
                    FROM risk.alerts
                    WHERE alert_id = %s
                    FOR UPDATE
                    """,
                    (alert_id,),
                ).fetchone()
                if row is None:
                    raise ProblemError(404, "NOT_FOUND", "Alert not found", "Không tìm thấy cảnh báo.")
                if row["status"] in {"dismissed", "escalated"}:
                    raise ProblemError(
                        409,
                        "INVALID_STATE",
                        "Alert already closed",
                        "Cảnh báo đã đóng, không thể nhận xử lý thêm.",
                        current_status=row["status"],
                    )

                updated = conn.execute(
                    """
                    UPDATE risk.alerts
                    SET assignee = %s, status = 'assigned'
                    WHERE alert_id = %s
                    RETURNING alert_id, indicator_ids, reason_codes, source, source_tenant_count,
                              status, assignee, dismiss_note, created_at
                    """,
                    (body.assignee_staff_id, alert_id),
                ).fetchone()
                payload = _format_alert(updated, {assignee_row["staff_id"]: assignee_row["name"]})
                _finalize_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key or "",
                    status_code=200,
                    response_body=payload,
                )
        return JSONResponse(status_code=200, content=payload)

    @app.post("/console/alerts/{alert_id}:dismiss")
    def dismiss_alert(
        alert_id: str,
        body: DismissAlertBody,
        request: Request,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        principal = _authenticate(authorization)
        _require_roles(principal, RISK_ROLES, "bỏ qua cảnh báo")
        note = body.note.strip()
        if not note:
            raise ProblemError(
                400,
                "VALIDATION_FAILED",
                "Note required",
                "Vui lòng nhập lý do bỏ qua cảnh báo.",
                errors=[{"field": "note", "code": "required"}],
            )
        req_hash = _hash_payload({"note": note})
        path = request.url.path
        now_wall = wall_clock.now()

        with database.connect(role="staff") as conn:
            with conn.transaction():
                cached = _claim_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key,
                    request_hash=req_hash,
                    now=now_wall,
                )
                if cached is not None:
                    return JSONResponse(status_code=cached[0], content=cached[1])

                row = conn.execute(
                    """
                    SELECT alert_id, status, assignee
                    FROM risk.alerts
                    WHERE alert_id = %s
                    FOR UPDATE
                    """,
                    (alert_id,),
                ).fetchone()
                if row is None:
                    raise ProblemError(404, "NOT_FOUND", "Alert not found", "Không tìm thấy cảnh báo.")
                if row["status"] in {"dismissed", "escalated"}:
                    raise ProblemError(
                        409,
                        "INVALID_STATE",
                        "Alert already closed",
                        "Cảnh báo đã được xử lý trước đó.",
                        current_status=row["status"],
                    )

                updated = conn.execute(
                    """
                    UPDATE risk.alerts
                    SET status = 'dismissed', dismiss_note = %s, assignee = COALESCE(assignee, %s)
                    WHERE alert_id = %s
                    RETURNING alert_id, indicator_ids, reason_codes, source, source_tenant_count,
                              status, assignee, dismiss_note, created_at
                    """,
                    (note, principal.staff_id, alert_id),
                ).fetchone()
                names = _staff_names(conn, {updated["assignee"]} if updated.get("assignee") else set())
                payload = _format_alert(updated, names)
                _finalize_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key or "",
                    status_code=200,
                    response_body=payload,
                )
        return JSONResponse(status_code=200, content=payload)

    @app.post("/console/cross-alerts")
    def create_cross_alert(
        body: CreateCrossAlertBody,
        request: Request,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        traceparent: str | None = Header(default=None),
    ) -> JSONResponse:
        principal = _authenticate(authorization)
        _require_roles(principal, RISK_ROLES, "phát cảnh báo chéo")
        note = body.note.strip()
        if not note:
            raise ProblemError(
                400,
                "VALIDATION_FAILED",
                "Note required",
                "Vui lòng nhập ghi chú khi phát cảnh báo chéo.",
                errors=[{"field": "note", "code": "required"}],
            )
        reason_values = [rc.value for rc in body.reason_codes]
        req_hash = _hash_payload(
            {
                "alert_id": body.alert_id,
                "indicator_ids": body.indicator_ids,
                "reason_codes": reason_values,
                "note": note,
            }
        )
        path = request.url.path
        now_wall = wall_clock.now()
        trace_id = _extract_trace_id(traceparent)

        with database.connect(role="staff") as conn:
            with conn.transaction():
                cached = _claim_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key,
                    request_hash=req_hash,
                    now=now_wall,
                )
                if cached is not None:
                    return JSONResponse(status_code=cached[0], content=cached[1])

                ind_rows = conn.execute(
                    """
                    SELECT indicator_id, kind, value_hash, first_seen_at, flags_count
                    FROM risk.indicators
                    WHERE indicator_id = ANY(%s)
                    """,
                    (body.indicator_ids,),
                ).fetchall()
                by_id = {r["indicator_id"]: r for r in ind_rows}
                missing = [iid for iid in body.indicator_ids if iid not in by_id]
                if missing:
                    raise ProblemError(
                        404,
                        "NOT_FOUND",
                        "Indicator not found",
                        "Không tìm thấy dấu hiệu rủi ro đã chọn.",
                    )

                if body.alert_id:
                    alert_row = conn.execute(
                        "SELECT alert_id, status FROM risk.alerts WHERE alert_id = %s FOR UPDATE",
                        (body.alert_id,),
                    ).fetchone()
                    if alert_row is None:
                        raise ProblemError(
                            404,
                            "NOT_FOUND",
                            "Alert not found",
                            "Không tìm thấy cảnh báo nguồn.",
                        )

                ordered_inds = [by_id[iid] for iid in dict.fromkeys(body.indicator_ids)]
                created = publish_cross_alert(
                    conn,
                    indicators=[{"kind": r["kind"], "value_hash": r["value_hash"]} for r in ordered_inds],
                    reason_codes=reason_values,
                    published_by=principal.staff_id,
                    alert_id=body.alert_id,
                    note=note,
                    trace_id=trace_id,
                    clock=business_clock,
                )

                if body.alert_id:
                    conn.execute(
                        """
                        UPDATE risk.alerts
                        SET status = 'escalated', assignee = COALESCE(assignee, %s)
                        WHERE alert_id = %s AND status IN ('open', 'assigned')
                        """,
                        (principal.staff_id, body.alert_id),
                    )

                payload = {
                    **created,
                    "indicators": [_format_indicator(r) for r in ordered_inds],
                    "published_by_name": principal.name,
                }
                _finalize_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key or "",
                    status_code=201,
                    response_body=payload,
                )
        return JSONResponse(status_code=201, content=payload)

    def _hydrate_cross_alerts(conn: psycopg.Connection, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not rows:
            return []
        all_ind_ids = list({iid for r in rows for iid in (r.get("indicator_ids") or [])})
        ind_map: dict[str, dict[str, Any]] = {}
        if all_ind_ids:
            for ir in conn.execute(
                """
                SELECT indicator_id, kind, value_hash, first_seen_at, flags_count
                FROM risk.indicators
                WHERE indicator_id = ANY(%s)
                """,
                (all_ind_ids,),
            ).fetchall():
                ind_map[ir["indicator_id"]] = _format_indicator(ir)
        names = _staff_names(conn, {r["published_by"] for r in rows if r.get("published_by")})
        items: list[dict[str, Any]] = []
        for r in rows:
            iids = list(r.get("indicator_ids") or [])
            items.append(
                {
                    "cross_alert_id": r["cross_alert_id"],
                    "alert_id": r.get("alert_id"),
                    "indicator_ids": iids,
                    "indicators": [ind_map[iid] for iid in iids if iid in ind_map],
                    "reason_codes": list(r.get("reason_codes") or []),
                    "note": r.get("note") or "",
                    "published_by": r["published_by"],
                    "published_by_name": names.get(r["published_by"]),
                    "status": r["status"],
                    "affected_invoice_count": int(r["affected_invoice_count"]),
                    "published_at": _iso(r["published_at"]),
                    "withdrawn_at": _iso(r.get("withdrawn_at")),
                }
            )
        return items

    @app.get("/console/cross-alerts")
    def list_cross_alerts(
        status: str | None = Query(default=None),
        cursor: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _authenticate(authorization)
        _require_roles(principal, RISK_ROLES, "xem danh sách cảnh báo chéo")

        where: list[str] = ["TRUE"]
        params: list[Any] = []
        if status:
            where.append("ca.status = %s")
            params.append(status)
        if cursor:
            cur_ts, cur_id = _decode_cursor(cursor)
            where.append("(ca.published_at, ca.cross_alert_id) < (%s, %s)")
            params.extend([cur_ts, cur_id])
        params.append(limit + 1)

        with database.connect(role="staff") as conn:
            rows = conn.execute(
                f"""
                SELECT ca.cross_alert_id, md.alert_id, COALESCE(md.note, '') AS note,
                       ca.indicator_ids, ca.reason_codes, ca.published_by, ca.status,
                       ca.affected_invoice_count, ca.published_at, ca.withdrawn_at
                FROM risk.cross_alerts ca
                LEFT JOIN risk.cross_alert_metadata md ON md.cross_alert_id = ca.cross_alert_id
                WHERE {' AND '.join(where)}
                ORDER BY ca.published_at DESC, ca.cross_alert_id DESC
                LIMIT %s
                """,
                params,
            ).fetchall()
            has_more = len(rows) > limit
            page_rows = rows[:limit]
            items = _hydrate_cross_alerts(conn, page_rows)

        next_cursor = (
            _encode_cursor(page_rows[-1]["published_at"], page_rows[-1]["cross_alert_id"])
            if has_more and page_rows
            else None
        )
        return {"items": items, "next_cursor": next_cursor}

    @app.get("/console/cross-alerts/{cross_alert_id}")
    def get_cross_alert(
        cross_alert_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _authenticate(authorization)
        _require_roles(principal, RISK_ROLES, "xem chi tiết cảnh báo chéo")

        with database.connect(role="staff") as conn:
            row = conn.execute(
                """
                SELECT ca.cross_alert_id, md.alert_id, COALESCE(md.note, '') AS note,
                       ca.indicator_ids, ca.reason_codes, ca.published_by, ca.status,
                       ca.affected_invoice_count, ca.published_at, ca.withdrawn_at
                FROM risk.cross_alerts ca
                LEFT JOIN risk.cross_alert_metadata md ON md.cross_alert_id = ca.cross_alert_id
                WHERE ca.cross_alert_id = %s
                """,
                (cross_alert_id,),
            ).fetchone()
            if row is None:
                raise ProblemError(
                    404,
                    "NOT_FOUND",
                    "Cross-alert not found",
                    "Không tìm thấy cảnh báo chéo.",
                )
            return _hydrate_cross_alerts(conn, [row])[0]

    @app.get("/console/kill-switches/targets")
    def list_kill_switch_targets(
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _authenticate(authorization)
        _require_roles(principal, RISK_ROLES, "xem danh sách đối tượng ngắt khẩn cấp")

        with database.connect(role="staff") as conn:
            ind_rows = conn.execute(
                """
                SELECT indicator_id, kind, value_hash
                FROM risk.indicators
                WHERE kind = ANY(%s)
                ORDER BY first_seen_at DESC
                LIMIT 100
                """,
                (sorted(ENFORCED_INDICATOR_KINDS),),
            ).fetchall()
            tenant_labels = _load_tenant_labels(conn)
            bot_names = _load_bot_names(conn)
            tool_names = _load_tool_names(conn)

        return {
            "indicators": [
                {
                    "target_id": r["indicator_id"],
                    "kind": r["kind"],
                    "label": f"{_INDICATOR_KIND_LABEL.get(r['kind'], r['kind'])} · {r['value_hash'][:12]}…",
                }
                for r in ind_rows
            ],
            "tenants": [
                {"target_id": tid, "label": label}
                for tid, label in tenant_labels.items()
            ],
            "bots": [
                {"target_id": bid, "label": name}
                for bid, name in bot_names.items()
            ],
            "tools": [
                {"target_id": tid, "label": desc}
                for tid, desc in tool_names.items()
            ],
        }

    @app.post("/console/kill-switches")
    def engage_kill_switch(
        body: EngageKillSwitchBody,
        request: Request,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        traceparent: str | None = Header(default=None),
    ) -> JSONResponse:
        principal = _authenticate(authorization)
        _require_roles(principal, RISK_ROLES, "bật ngắt khẩn cấp")
        if body.scope not in VALID_KS_SCOPES:
            raise ProblemError(
                400,
                "VALIDATION_FAILED",
                "Invalid kill switch scope",
                "Phạm vi ngắt khẩn cấp không hợp lệ.",
                errors=[{"field": "scope", "code": "invalid"}],
            )
        reason = body.reason.strip()
        if not reason:
            raise ProblemError(
                400,
                "VALIDATION_FAILED",
                "Reason required",
                "Vui lòng nhập lý do bật ngắt khẩn cấp.",
                errors=[{"field": "reason", "code": "required"}],
            )
        target_id = body.target_id.strip() if isinstance(body.target_id, str) else None
        if body.scope == "auto_pay_global":
            if target_id:
                raise ProblemError(
                    400,
                    "VALIDATION_FAILED",
                    "target_id must be null for auto_pay_global",
                    "Ngắt tự chi toàn mạng không chọn đối tượng cụ thể.",
                    errors=[{"field": "target_id", "code": "must_be_null"}],
                )
            target_id = None
        elif not target_id:
            raise ProblemError(
                400,
                "VALIDATION_FAILED",
                "target_id required",
                "Vui lòng chọn đối tượng cần ngắt khẩn cấp.",
                errors=[{"field": "target_id", "code": "required"}],
            )

        req_hash = _hash_payload({"scope": body.scope, "target_id": target_id, "reason": reason})
        path = request.url.path
        now = business_clock.now()
        now_wall = wall_clock.now()
        trace_id = _extract_trace_id(traceparent)

        with database.connect(role="staff") as conn:
            with conn.transaction():
                cached = _claim_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key,
                    request_hash=req_hash,
                    now=now_wall,
                )
                if cached is not None:
                    return JSONResponse(status_code=cached[0], content=cached[1])

                value_json: dict[str, Any] = {}
                if body.scope == "indicator":
                    ind_row = conn.execute(
                        "SELECT indicator_id, kind, value_hash FROM risk.indicators WHERE indicator_id = %s",
                        (target_id,),
                    ).fetchone()
                    if ind_row is None:
                        raise ProblemError(
                            404,
                            "NOT_FOUND",
                            "Indicator not found",
                            "Không tìm thấy dấu hiệu rủi ro để ngắt khẩn cấp.",
                        )
                    if ind_row["kind"] not in ENFORCED_INDICATOR_KINDS:
                        raise ProblemError(
                            422,
                            "VALIDATION_FAILED",
                            "Unsupported indicator kind for kill switch",
                            "Loại dấu hiệu này chưa được Payment Gate hỗ trợ ngắt khẩn cấp.",
                            errors=[{"field": "target_id", "code": "UNSUPPORTED_INDICATOR_KIND"}],
                        )
                    value_json = {
                        "indicator_kind": ind_row["kind"],
                        "value_hash": ind_row["value_hash"],
                    }
                elif body.scope == "bot":
                    bot_names = _load_bot_names(conn)
                    if target_id not in bot_names:
                        raise ProblemError(
                            404,
                            "NOT_FOUND",
                            "Bot not found",
                            "Không tìm thấy bot hệ thống để ngắt khẩn cấp.",
                        )
                elif body.scope == "tool":
                    tool_names = _load_tool_names(conn)
                    if target_id not in tool_names:
                        raise ProblemError(
                            404,
                            "NOT_FOUND",
                            "Tool not found",
                            "Không tìm thấy công cụ để ngắt khẩn cấp.",
                        )
                elif body.scope == "tenant":
                    tenant_labels = _load_tenant_labels(conn)
                    if target_id not in tenant_labels:
                        raise ProblemError(
                            404,
                            "NOT_FOUND",
                            "Tenant not found",
                            "Không tìm thấy chuỗi cửa hàng để ngắt khẩn cấp.",
                        )

                ks_id = new_id("ksw")
                try:
                    inserted = conn.execute(
                        """
                        INSERT INTO control.policies (
                            policy_id, kind, scope, target_id, status, value, reason,
                            engaged_by, engaged_at, updated_at
                        )
                        VALUES (%s, 'kill_switch', %s, %s, 'engaged', %s, %s, %s, %s, %s)
                        RETURNING policy_id, scope, target_id, status, value, reason,
                                  engaged_by, engaged_at, released_by, released_at, updated_at
                        """,
                        (ks_id, body.scope, target_id, Jsonb(value_json), reason, principal.staff_id, now, now),
                    ).fetchone()
                except psycopg.errors.UniqueViolation as exc:
                    raise ProblemError(
                        409,
                        "INVALID_STATE",
                        "Kill switch already engaged",
                        "Ngắt khẩn cấp cho đối tượng này đang được bật.",
                    ) from exc

                conn.execute(
                    """
                    INSERT INTO core.outbox (event_id, type, schema_version, occurred_at, tenant_id, trace_id, data)
                    VALUES (%s, 'kill_switch.engaged', 1, %s, NULL, %s, %s)
                    """,
                    (
                        new_id("evt"),
                        now,
                        trace_id,
                        Jsonb({"kill_switch_id": ks_id, "scope": body.scope, "target_id": target_id}),
                    ),
                )

                bot_names = _load_bot_names(conn) if body.scope == "bot" else {}
                tool_names = _load_tool_names(conn) if body.scope == "tool" else {}
                tenant_labels = _load_tenant_labels(conn) if body.scope == "tenant" else {}
                payload = _format_kill_switch(
                    inserted,
                    {principal.staff_id: principal.name},
                    bot_names,
                    tool_names,
                    tenant_labels,
                    [],
                )
                _finalize_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key or "",
                    status_code=201,
                    response_body=payload,
                )
        return JSONResponse(status_code=201, content=payload)

    @app.get("/console/kill-switches")
    def list_kill_switches(
        status: str | None = Query(default=None),
        scope: str | None = Query(default=None),
        cursor: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _authenticate(authorization)

        where: list[str] = ["kind = 'kill_switch'"]
        params: list[Any] = []
        if status:
            where.append("status = %s")
            params.append(status)
        if scope:
            where.append("scope = %s")
            params.append(scope)
        if cursor:
            cur_ts, cur_id = _decode_cursor(cursor)
            where.append("(COALESCE(engaged_at, updated_at), policy_id) < (%s, %s)")
            params.extend([cur_ts, cur_id])
        params.append(limit + 1)

        with database.connect(role="staff") as conn:
            rows = conn.execute(
                f"""
                SELECT policy_id, scope, target_id, status, value, reason,
                       engaged_by, engaged_at, released_by, released_at, updated_at
                FROM control.policies
                WHERE {' AND '.join(where)}
                ORDER BY COALESCE(engaged_at, updated_at) DESC, policy_id DESC
                LIMIT %s
                """,
                params,
            ).fetchall()
            has_more = len(rows) > limit
            page_rows = rows[:limit]
            ks_ids = [r["policy_id"] for r in page_rows]
            rel_rows = (
                conn.execute(
                    """
                    SELECT request_id, kill_switch_id, reason, maker, checker, decision_note,
                           status, created_at, decided_at
                    FROM control.kill_switch_release_requests
                    WHERE kill_switch_id = ANY(%s)
                    ORDER BY created_at DESC
                    """,
                    (ks_ids,),
                ).fetchall()
                if ks_ids
                else []
            )
            staff_ids = {r["engaged_by"] for r in page_rows if r.get("engaged_by")}
            staff_ids |= {r["released_by"] for r in page_rows if r.get("released_by")}
            staff_ids |= {rr["maker"] for rr in rel_rows if rr.get("maker")}
            staff_ids |= {rr["checker"] for rr in rel_rows if rr.get("checker")}
            names = _staff_names(conn, staff_ids)
            bot_names = _load_bot_names(conn)
            tool_names = _load_tool_names(conn)
            tenant_labels = _load_tenant_labels(conn)

        rel_by_ks: dict[str, list[dict[str, Any]]] = {}
        for rr in rel_rows:
            rel_by_ks.setdefault(rr["kill_switch_id"], []).append(_format_release_request(rr, names))

        items = [
            _format_kill_switch(r, names, bot_names, tool_names, tenant_labels, rel_by_ks.get(r["policy_id"], []))
            for r in page_rows
        ]
        next_cursor = (
            _encode_cursor(page_rows[-1]["engaged_at"] or page_rows[-1]["updated_at"], page_rows[-1]["policy_id"])
            if has_more and page_rows
            else None
        )
        return {"items": items, "next_cursor": next_cursor}

    @app.post("/console/kill-switches/{kill_switch_id}/release-requests")
    def create_release_request(
        kill_switch_id: str,
        body: CreateReleaseRequestBody,
        request: Request,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        principal = _authenticate(authorization)
        _require_roles(principal, RISK_ROLES, "đề xuất gỡ ngắt khẩn cấp")
        reason = body.reason.strip()
        if not reason:
            raise ProblemError(
                400,
                "VALIDATION_FAILED",
                "Reason required",
                "Vui lòng nhập lý do đề xuất gỡ ngắt khẩn cấp.",
                errors=[{"field": "reason", "code": "required"}],
            )
        req_hash = _hash_payload({"reason": reason})
        path = request.url.path
        now = business_clock.now()
        now_wall = wall_clock.now()

        with database.connect(role="staff") as conn:
            with conn.transaction():
                cached = _claim_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key,
                    request_hash=req_hash,
                    now=now_wall,
                )
                if cached is not None:
                    return JSONResponse(status_code=cached[0], content=cached[1])

                ks = conn.execute(
                    """
                    SELECT policy_id, status
                    FROM control.policies
                    WHERE policy_id = %s AND kind = 'kill_switch'
                    FOR UPDATE
                    """,
                    (kill_switch_id,),
                ).fetchone()
                if ks is None:
                    raise ProblemError(
                        404,
                        "NOT_FOUND",
                        "Kill switch not found",
                        "Không tìm thấy ngắt khẩn cấp.",
                    )
                if ks["status"] != "engaged":
                    raise ProblemError(
                        409,
                        "INVALID_STATE",
                        "Kill switch is not engaged",
                        "Ngắt khẩn cấp này đã được gỡ trước đó.",
                        current_status=ks["status"],
                    )

                req_id = new_id("ksr")
                try:
                    inserted = conn.execute(
                        """
                        INSERT INTO control.kill_switch_release_requests (
                            request_id, kill_switch_id, reason, maker, status, created_at
                        )
                        VALUES (%s, %s, %s, %s, 'proposed', %s)
                        RETURNING request_id, kill_switch_id, reason, maker, checker, decision_note,
                                  status, created_at, decided_at
                        """,
                        (req_id, kill_switch_id, reason, principal.staff_id, now),
                    ).fetchone()
                except psycopg.errors.UniqueViolation as exc:
                    raise ProblemError(
                        409,
                        "INVALID_STATE",
                        "Release request already pending",
                        "Đã có đề xuất gỡ đang chờ Trưởng nhóm Rủi ro duyệt.",
                    ) from exc

                payload = _format_release_request(inserted, {principal.staff_id: principal.name})
                _finalize_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key or "",
                    status_code=201,
                    response_body=payload,
                )
        return JSONResponse(status_code=201, content=payload)

    @app.post("/console/kill-switch-release-requests/{request_id}:approve")
    def approve_release_request(
        request_id: str,
        request: Request,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        traceparent: str | None = Header(default=None),
    ) -> JSONResponse:
        principal = _authenticate(authorization)
        _require_roles(principal, CHECKER_ROLES, "duyệt gỡ ngắt khẩn cấp (chỉ Trưởng nhóm Rủi ro)")
        req_hash = _hash_payload({"action": "approve", "request_id": request_id})
        path = request.url.path
        now = business_clock.now()
        now_wall = wall_clock.now()
        trace_id = _extract_trace_id(traceparent)

        with database.connect(role="staff") as conn:
            with conn.transaction():
                cached = _claim_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key,
                    request_hash=req_hash,
                    now=now_wall,
                )
                if cached is not None:
                    return JSONResponse(status_code=cached[0], content=cached[1])

                rel = conn.execute(
                    """
                    SELECT request_id, kill_switch_id, reason, maker, status
                    FROM control.kill_switch_release_requests
                    WHERE request_id = %s
                    FOR UPDATE
                    """,
                    (request_id,),
                ).fetchone()
                if rel is None:
                    raise ProblemError(
                        404,
                        "NOT_FOUND",
                        "Release request not found",
                        "Không tìm thấy đề xuất gỡ ngắt khẩn cấp.",
                    )
                if rel["status"] != "proposed":
                    raise ProblemError(
                        409,
                        "INVALID_STATE",
                        "Release request already decided",
                        "Đề xuất gỡ này đã được xử lý trước đó.",
                        current_status=rel["status"],
                    )
                if rel["maker"] == principal.staff_id:
                    raise ProblemError(
                        409,
                        "MAKER_CHECKER_VIOLATION",
                        "Maker-checker violation",
                        "Người duyệt phải là Trưởng nhóm Rủi ro khác với người đề xuất.",
                    )

                ks = conn.execute(
                    """
                    SELECT policy_id, scope, target_id, status
                    FROM control.policies
                    WHERE policy_id = %s AND kind = 'kill_switch'
                    FOR UPDATE
                    """,
                    (rel["kill_switch_id"],),
                ).fetchone()
                if ks is None:
                    raise ProblemError(404, "NOT_FOUND", "Kill switch not found", "Không tìm thấy ngắt khẩn cấp.")
                if ks["status"] != "engaged":
                    raise ProblemError(
                        409,
                        "INVALID_STATE",
                        "Kill switch already released",
                        "Ngắt khẩn cấp này đã được gỡ trước đó.",
                        current_status=ks["status"],
                    )

                updated_rel = conn.execute(
                    """
                    UPDATE control.kill_switch_release_requests
                    SET status = 'approved', checker = %s, decided_at = %s
                    WHERE request_id = %s
                    RETURNING request_id, kill_switch_id, reason, maker, checker, decision_note,
                              status, created_at, decided_at
                    """,
                    (principal.staff_id, now, request_id),
                ).fetchone()

                updated_ks = conn.execute(
                    """
                    UPDATE control.policies
                    SET status = 'released', released_by = %s, released_at = %s, updated_at = %s
                    WHERE policy_id = %s
                    RETURNING policy_id, scope, target_id, status, value, reason,
                              engaged_by, engaged_at, released_by, released_at, updated_at
                    """,
                    (principal.staff_id, now, now, ks["policy_id"]),
                ).fetchone()

                conn.execute(
                    """
                    INSERT INTO core.outbox (event_id, type, schema_version, occurred_at, tenant_id, trace_id, data)
                    VALUES (%s, 'kill_switch.released', 1, %s, NULL, %s, %s)
                    """,
                    (
                        new_id("evt"),
                        now,
                        trace_id,
                        Jsonb(
                            {
                                "kill_switch_id": ks["policy_id"],
                                "scope": ks["scope"],
                                "target_id": ks["target_id"],
                            }
                        ),
                    ),
                )

                names = _staff_names(
                    conn,
                    {updated_ks["engaged_by"], updated_ks["released_by"], updated_rel["maker"], principal.staff_id},
                )
                bot_names = _load_bot_names(conn) if updated_ks["scope"] == "bot" else {}
                tool_names = _load_tool_names(conn) if updated_ks["scope"] == "tool" else {}
                tenant_labels = _load_tenant_labels(conn) if updated_ks["scope"] == "tenant" else {}
                payload = _format_kill_switch(
                    updated_ks,
                    names,
                    bot_names,
                    tool_names,
                    tenant_labels,
                    [_format_release_request(updated_rel, names)],
                )
                _finalize_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key or "",
                    status_code=200,
                    response_body=payload,
                )
        return JSONResponse(status_code=200, content=payload)

    @app.post("/console/kill-switch-release-requests/{request_id}:reject")
    def reject_release_request(
        request_id: str,
        body: RejectReleaseRequestBody,
        request: Request,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        principal = _authenticate(authorization)
        _require_roles(principal, CHECKER_ROLES, "từ chối đề xuất gỡ ngắt khẩn cấp (chỉ Trưởng nhóm Rủi ro)")
        note = body.note.strip()
        if not note:
            raise ProblemError(
                400,
                "VALIDATION_FAILED",
                "Note required",
                "Vui lòng nhập lý do từ chối gỡ ngắt khẩn cấp.",
                errors=[{"field": "note", "code": "required"}],
            )
        req_hash = _hash_payload({"action": "reject", "request_id": request_id, "note": note})
        path = request.url.path
        now = business_clock.now()
        now_wall = wall_clock.now()

        with database.connect(role="staff") as conn:
            with conn.transaction():
                cached = _claim_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key,
                    request_hash=req_hash,
                    now=now_wall,
                )
                if cached is not None:
                    return JSONResponse(status_code=cached[0], content=cached[1])

                rel = conn.execute(
                    """
                    SELECT request_id, kill_switch_id, reason, maker, status
                    FROM control.kill_switch_release_requests
                    WHERE request_id = %s
                    FOR UPDATE
                    """,
                    (request_id,),
                ).fetchone()
                if rel is None:
                    raise ProblemError(
                        404,
                        "NOT_FOUND",
                        "Release request not found",
                        "Không tìm thấy đề xuất gỡ ngắt khẩn cấp.",
                    )
                if rel["status"] != "proposed":
                    raise ProblemError(
                        409,
                        "INVALID_STATE",
                        "Release request already decided",
                        "Đề xuất gỡ này đã được xử lý trước đó.",
                        current_status=rel["status"],
                    )
                if rel["maker"] == principal.staff_id:
                    raise ProblemError(
                        409,
                        "MAKER_CHECKER_VIOLATION",
                        "Maker-checker violation",
                        "Người duyệt phải là Trưởng nhóm Rủi ro khác với người đề xuất.",
                    )

                updated_rel = conn.execute(
                    """
                    UPDATE control.kill_switch_release_requests
                    SET status = 'rejected', checker = %s, decision_note = %s, decided_at = %s
                    WHERE request_id = %s
                    RETURNING request_id, kill_switch_id, reason, maker, checker, decision_note,
                              status, created_at, decided_at
                    """,
                    (principal.staff_id, note, now, request_id),
                ).fetchone()
                names = _staff_names(conn, {updated_rel["maker"], principal.staff_id})
                payload = _format_release_request(updated_rel, names)
                _finalize_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key or "",
                    status_code=200,
                    response_body=payload,
                )
        return JSONResponse(status_code=200, content=payload)

    # ------------------------------------------------------------------
    # §2 Cases & Case Actions (C3: hard block + cross-alert withdrawal)
    # ------------------------------------------------------------------

    @app.post("/console/cases", status_code=201)
    def create_case(
        body: CreateCaseBody,
        request: Request,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        principal = _authenticate(authorization)
        _require_roles(principal, RISK_ROLES, "mở hồ sơ xử lý rủi ro")
        summary = body.summary.strip()
        if not summary:
            raise ProblemError(
                400,
                "VALIDATION_FAILED",
                "Summary required",
                "Vui lòng nhập tóm tắt hồ sơ rủi ro.",
                errors=[{"field": "summary", "code": "required"}],
            )
        alert_ids = list(dict.fromkeys(a.strip() for a in body.alert_ids if a.strip()))
        req_hash = _hash_payload({"alert_ids": alert_ids, "summary": summary})
        path = request.url.path
        now = business_clock.now()
        now_wall = wall_clock.now()

        with database.connect(role="staff") as conn:
            with conn.transaction():
                cached = _claim_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key,
                    request_hash=req_hash,
                    now=now_wall,
                )
                if cached is not None:
                    return JSONResponse(status_code=cached[0], content=cached[1])

                if alert_ids:
                    found_alerts = conn.execute(
                        "SELECT alert_id FROM risk.alerts WHERE alert_id = ANY(%s)",
                        (alert_ids,),
                    ).fetchall()
                    found_set = {r["alert_id"] for r in found_alerts}
                    missing = [a for a in alert_ids if a not in found_set]
                    if missing:
                        raise ProblemError(
                            404,
                            "NOT_FOUND",
                            "Alert not found",
                            "Một hoặc nhiều cảnh báo gắn vào hồ sơ không tồn tại.",
                        )

                case_id = new_id("cas")
                row = conn.execute(
                    """
                    INSERT INTO risk.cases (case_id, alert_ids, status, summary, created_by, created_at)
                    VALUES (%s, %s, 'open', %s, %s, %s)
                    RETURNING case_id, alert_ids, status, summary, created_by, close_note,
                              closed_by, closed_at, created_at
                    """,
                    (case_id, alert_ids, summary, principal.staff_id, now),
                ).fetchone()

                if alert_ids:
                    conn.execute(
                        """
                        UPDATE risk.alerts
                        SET status = 'escalated'
                        WHERE alert_id = ANY(%s) AND status IN ('open', 'assigned')
                        """,
                        (alert_ids,),
                    )

                names = _staff_names(conn, {principal.staff_id})
                payload = _format_case({**row, "pending_action_count": 0}, names)
                _finalize_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key or "",
                    status_code=201,
                    response_body=payload,
                )
        return JSONResponse(status_code=201, content=payload)

    @app.get("/console/cases")
    def list_cases(
        status: str | None = Query(default=None),
        cursor: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _authenticate(authorization)
        _require_roles(principal, RISK_ROLES, "xem danh sách hồ sơ rủi ro")

        where: list[str] = ["TRUE"]
        params: list[Any] = []
        if status:
            if status not in {"open", "closed"}:
                raise ProblemError(
                    400,
                    "VALIDATION_FAILED",
                    "Invalid case status",
                    "Trạng thái lọc hồ sơ không hợp lệ.",
                    errors=[{"field": "status", "code": "invalid"}],
                )
            where.append("c.status = %s")
            params.append(status)
        if cursor:
            cur_ts, cur_id = _decode_cursor(cursor)
            where.append("(c.created_at, c.case_id) < (%s, %s)")
            params.extend([cur_ts, cur_id])

        params.append(limit + 1)
        with database.connect(role="staff") as conn:
            rows = conn.execute(
                f"""
                SELECT c.case_id, c.alert_ids, c.status, c.summary, c.created_by,
                       c.close_note, c.closed_by, c.closed_at, c.created_at,
                       COALESCE(pa.pending_count, 0) AS pending_action_count,
                       COALESCE(pa.pending_checker_count, 0) AS pending_checker_count
                FROM risk.cases c
                LEFT JOIN (
                    SELECT case_id,
                           COUNT(*)::int AS pending_count,
                           COUNT(*) FILTER (WHERE maker <> %s)::int AS pending_checker_count
                    FROM risk.case_actions
                    WHERE status = 'proposed'
                    GROUP BY case_id
                ) pa ON pa.case_id = c.case_id
                WHERE {' AND '.join(where)}
                ORDER BY c.created_at DESC, c.case_id DESC
                LIMIT %s
                """,
                [principal.staff_id, *params],
            ).fetchall()
            has_more = len(rows) > limit
            page_rows = rows[:limit]
            staff_ids = {
                s
                for r in page_rows
                for s in (r.get("created_by"), r.get("closed_by"))
                if s
            }
            names = _staff_names(conn, staff_ids)

        items = [_format_case(r, names) for r in page_rows]
        next_cursor = (
            _encode_cursor(page_rows[-1]["created_at"], page_rows[-1]["case_id"])
            if has_more and page_rows
            else None
        )
        return {"items": items, "next_cursor": next_cursor}

    @app.get("/console/cases/{case_id}")
    def get_case(
        case_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _authenticate(authorization)
        _require_roles(principal, RISK_ROLES, "xem chi tiết hồ sơ rủi ro")

        with database.connect(role="staff") as conn:
            case_row = conn.execute(
                """
                SELECT case_id, alert_ids, status, summary, created_by,
                       close_note, closed_by, closed_at, created_at
                FROM risk.cases
                WHERE case_id = %s
                """,
                (case_id,),
            ).fetchone()
            if case_row is None:
                raise ProblemError(
                    404,
                    "NOT_FOUND",
                    "Case not found",
                    "Không tìm thấy hồ sơ rủi ro.",
                )
            action_rows = conn.execute(
                """
                SELECT action_id, case_id, type, payload, maker, checker,
                       decision_note, status, created_at, decided_at
                FROM risk.case_actions
                WHERE case_id = %s
                ORDER BY created_at ASC, action_id ASC
                """,
                (case_id,),
            ).fetchall()

            ind_ids: list[str] = []
            alert_ids = list(case_row.get("alert_ids") or [])
            if alert_ids:
                a_rows = conn.execute(
                    "SELECT indicator_ids FROM risk.alerts WHERE alert_id = ANY(%s)",
                    (alert_ids,),
                ).fetchall()
                for ar in a_rows:
                    ind_ids.extend(ar.get("indicator_ids") or [])
            for act in action_rows:
                p = act.get("payload") or {}
                if isinstance(p, dict) and isinstance(p.get("indicator_ids"), list):
                    ind_ids.extend(str(x) for x in p["indicator_ids"])
            unique_ind_ids = list(dict.fromkeys(ind_ids))
            ind_rows = (
                conn.execute(
                    """
                    SELECT indicator_id, kind, value_hash, first_seen_at, flags_count
                    FROM risk.indicators
                    WHERE indicator_id = ANY(%s)
                    ORDER BY first_seen_at ASC
                    """,
                    (unique_ind_ids,),
                ).fetchall()
                if unique_ind_ids
                else []
            )
            staff_ids = {
                s
                for s in (case_row.get("created_by"), case_row.get("closed_by"))
                if s
            }
            for act in action_rows:
                if act.get("maker"):
                    staff_ids.add(act["maker"])
                if act.get("checker"):
                    staff_ids.add(act["checker"])
            names = _staff_names(conn, staff_ids)

        pending_cnt = sum(1 for a in action_rows if a["status"] == "proposed")
        pending_checker_cnt = sum(
            1 for a in action_rows if a["status"] == "proposed" and a["maker"] != principal.staff_id
        )
        formatted_case = _format_case(
            {
                **case_row,
                "pending_action_count": pending_cnt,
                "pending_checker_count": pending_checker_cnt,
            },
            names,
        )
        return {
            **formatted_case,
            "actions": [_format_case_action(a, names) for a in action_rows],
            "indicators": [_format_indicator(i) for i in ind_rows],
        }

    @app.post("/console/cases/{case_id}/actions", status_code=201)
    def create_case_action(
        case_id: str,
        body: CreateCaseActionBody,
        request: Request,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        principal = _authenticate(authorization)
        _require_roles(principal, RISK_ROLES, "thực hiện hành động trong hồ sơ rủi ro")

        action_type = body.type.strip()
        if action_type not in {"note", "propose_hard_block", "propose_cross_alert_withdrawal"}:
            raise ProblemError(
                400,
                "VALIDATION_FAILED",
                "Invalid action type",
                "Loại hành động trong hồ sơ không hợp lệ.",
                errors=[{"field": "type", "code": "invalid"}],
            )

        raw_payload = dict(body.payload or {})
        normalized_payload: dict[str, Any]
        if action_type == "note":
            text = str(raw_payload.get("text") or "").strip()
            if not text:
                raise ProblemError(
                    400,
                    "VALIDATION_FAILED",
                    "Note text required",
                    "Vui lòng nhập nội dung ghi chú.",
                    errors=[{"field": "payload.text", "code": "required"}],
                )
            normalized_payload = {"text": text}
        elif action_type == "propose_hard_block":
            raw_inds = raw_payload.get("indicator_ids")
            list_ref = str(raw_payload.get("list_ref") or "").strip()
            if not isinstance(raw_inds, list) or not raw_inds:
                raise ProblemError(
                    400,
                    "VALIDATION_FAILED",
                    "Indicator IDs required",
                    "Vui lòng chọn ít nhất một chỉ báo để đề xuất chặn cứng.",
                    errors=[{"field": "payload.indicator_ids", "code": "required"}],
                )
            ind_ids = list(dict.fromkeys(str(i).strip() for i in raw_inds if str(i).strip()))
            if not ind_ids:
                raise ProblemError(
                    400,
                    "VALIDATION_FAILED",
                    "Indicator IDs required",
                    "Vui lòng chọn ít nhất một chỉ báo hợp lệ để đề xuất chặn cứng.",
                    errors=[{"field": "payload.indicator_ids", "code": "required"}],
                )
            if not list_ref:
                raise ProblemError(
                    400,
                    "VALIDATION_FAILED",
                    "Official list reference required",
                    "Vui lòng nhập mã tham chiếu danh sách chính thức (SIMO).",
                    errors=[{"field": "payload.list_ref", "code": "required"}],
                )
            normalized_payload = {"indicator_ids": ind_ids, "list_ref": list_ref}
        else:
            cross_alert_id = str(raw_payload.get("cross_alert_id") or "").strip()
            if not cross_alert_id:
                raise ProblemError(
                    400,
                    "VALIDATION_FAILED",
                    "Cross-alert ID required",
                    "Vui lòng chọn cảnh báo chéo cần đề xuất gỡ.",
                    errors=[{"field": "payload.cross_alert_id", "code": "required"}],
                )
            normalized_payload = {"cross_alert_id": cross_alert_id}

        req_hash = _hash_payload({"case_id": case_id, "type": action_type, "payload": normalized_payload})
        path = request.url.path
        now = business_clock.now()
        now_wall = wall_clock.now()

        # K: Read-only idempotency check BEFORE any external SIMO I/O; claim + result stay in ONE transaction below.
        with database.connect(role="staff") as conn:
            cached = _lookup_idempotency(
                conn,
                staff_id=principal.staff_id,
                method="POST",
                path=path,
                key=idempotency_key,
                request_hash=req_hash,
                now=now_wall,
            )
            if cached is not None:
                return JSONResponse(status_code=cached[0], content=cached[1])

        # J: For propose_hard_block, verify indicators exist and are on SIMO list; store exact SIMO list_ref (no fallback).
        if action_type == "propose_hard_block":
            with database.connect(role="staff") as conn:
                ind_rows = conn.execute(
                    "SELECT indicator_id, kind, value_hash FROM risk.indicators WHERE indicator_id = ANY(%s)",
                    (normalized_payload["indicator_ids"],),
                ).fetchall()
            found_inds = {r["indicator_id"]: r for r in ind_rows}
            missing_inds = [i for i in normalized_payload["indicator_ids"] if i not in found_inds]
            if missing_inds:
                raise ProblemError(
                    404,
                    "NOT_FOUND",
                    "Indicator not found",
                    "Không tìm thấy chỉ báo rủi ro được chọn.",
                )
            per_indicator_refs: dict[str, str] = {}
            for ind_id in normalized_payload["indicator_ids"]:
                ind = found_inds[ind_id]
                if ind["kind"] not in SIMO_SUPPORTED_KINDS:
                    raise ProblemError(
                        422,
                        "VALIDATION_FAILED",
                        "Indicator not on official list",
                        "Chỉ báo này không nằm trong danh sách chính thức (SIMO), không thể áp dụng chặn cứng.",
                        errors=[
                            {
                                "field": "payload.indicator_ids",
                                "code": "NOT_ON_OFFICIAL_LIST",
                                "detail": "Loại chỉ báo không được hỗ trợ trong danh sách chính thức SIMO.",
                            }
                        ],
                    )
                simo_res = simo.check_indicator(kind=ind["kind"], value_hash=str(ind["value_hash"]).lower())
                simo_ref = str(simo_res.get("list_ref") or "").strip()
                if not simo_res.get("listed") or not simo_ref:
                    raise ProblemError(
                        422,
                        "VALIDATION_FAILED",
                        "Indicator not on official list",
                        "Chỉ báo chưa được danh sách chính thức (SIMO) xác nhận, không thể áp dụng chặn cứng.",
                        errors=[
                            {
                                "field": "payload.indicator_ids",
                                "code": "NOT_ON_OFFICIAL_LIST",
                                "detail": "Chỉ báo không có mã tham chiếu hợp lệ từ danh sách chính thức SIMO.",
                            }
                        ],
                    )
                per_indicator_refs[ind_id] = simo_ref
            normalized_payload["indicator_list_refs"] = per_indicator_refs
            normalized_payload["list_ref"] = next(iter(per_indicator_refs.values()))

        with database.connect(role="staff") as conn:
            with conn.transaction():
                cached = _claim_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key,
                    request_hash=req_hash,
                    now=now_wall,
                )
                if cached is not None:
                    return JSONResponse(status_code=cached[0], content=cached[1])
                case_row = conn.execute(
                    "SELECT case_id, status FROM risk.cases WHERE case_id = %s FOR UPDATE",
                    (case_id,),
                ).fetchone()
                if case_row is None:
                    raise ProblemError(
                        404,
                        "NOT_FOUND",
                        "Case not found",
                        "Không tìm thấy hồ sơ rủi ro.",
                    )
                if case_row["status"] != "open":
                    raise ProblemError(
                        409,
                        "INVALID_STATE",
                        "Case already closed",
                        "Hồ sơ này đã đóng, không thể thêm hành động mới.",
                    )

                if action_type == "propose_cross_alert_withdrawal":
                    ca_id = normalized_payload["cross_alert_id"]
                    ca_row = conn.execute(
                        "SELECT cross_alert_id, status FROM risk.cross_alerts WHERE cross_alert_id = %s FOR UPDATE",
                        (ca_id,),
                    ).fetchone()
                    if ca_row is None:
                        raise ProblemError(
                            404,
                            "NOT_FOUND",
                            "Cross-alert not found",
                            "Không tìm thấy cảnh báo chéo cần đề xuất gỡ.",
                        )
                    if ca_row["status"] != "published":
                        raise ProblemError(
                            409,
                            "INVALID_STATE",
                            "Cross-alert already withdrawn",
                            "Cảnh báo chéo này đã được gỡ trước đó.",
                        )
                    existing_prop = conn.execute(
                        """
                        SELECT action_id FROM risk.case_actions
                        WHERE type = 'propose_cross_alert_withdrawal'
                          AND status = 'proposed'
                          AND payload->>'cross_alert_id' = %s
                        LIMIT 1
                        """,
                        (ca_id,),
                    ).fetchone()
                    if existing_prop is not None:
                        raise ProblemError(
                            409,
                            "INVALID_STATE",
                            "Withdrawal already proposed",
                            "Cảnh báo chéo này đã có một đề xuất gỡ đang chờ duyệt.",
                        )

                act_status = "applied" if action_type == "note" else "proposed"
                decided_at = now if action_type == "note" else None
                action_id = new_id("cac")
                act_row = conn.execute(
                    """
                    INSERT INTO risk.case_actions (
                        action_id, case_id, type, payload, maker, checker, decision_note,
                        status, created_at, decided_at
                    )
                    VALUES (%s, %s, %s, %s, %s, NULL, NULL, %s, %s, %s)
                    RETURNING action_id, case_id, type, payload, maker, checker,
                              decision_note, status, created_at, decided_at
                    """,
                    (
                        action_id,
                        case_id,
                        action_type,
                        Jsonb(normalized_payload),
                        principal.staff_id,
                        act_status,
                        now,
                        decided_at,
                    ),
                ).fetchone()
                names = _staff_names(conn, {principal.staff_id})
                payload = _format_case_action(act_row, names)
                _finalize_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key or "",
                    status_code=201,
                    response_body=payload,
                )
        return JSONResponse(status_code=201, content=payload)

    @app.post("/console/case-actions/{action_id}:approve")
    def approve_case_action(
        action_id: str,
        request: Request,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        traceparent: str | None = Header(default=None),
    ) -> JSONResponse:
        principal = _authenticate(authorization)
        _require_roles(principal, CHECKER_ROLES, "phê duyệt đề xuất xử lý hồ sơ rủi ro (chỉ Trưởng nhóm Rủi ro)")
        req_hash = _hash_payload({"action": "approve_case_action", "action_id": action_id})
        path = request.url.path
        now = business_clock.now()
        now_wall = wall_clock.now()
        trace_id = _extract_trace_id(traceparent)

        with database.connect(role="staff") as conn:
            with conn.transaction():
                cached = _claim_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key,
                    request_hash=req_hash,
                    now=now_wall,
                )
                if cached is not None:
                    return JSONResponse(status_code=cached[0], content=cached[1])

                act = conn.execute(
                    """
                    SELECT action_id, case_id, type, payload, maker, status
                    FROM risk.case_actions
                    WHERE action_id = %s
                    FOR UPDATE
                    """,
                    (action_id,),
                ).fetchone()
                if act is None:
                    raise ProblemError(
                        404,
                        "NOT_FOUND",
                        "Case action not found",
                        "Không tìm thấy đề xuất trong hồ sơ rủi ro.",
                    )
                if act["maker"] == principal.staff_id:
                    raise ProblemError(
                        409,
                        "MAKER_CHECKER_VIOLATION",
                        "Maker-checker violation",
                        "Người duyệt phải là Trưởng nhóm Rủi ro khác với người đề xuất.",
                    )
                if act["status"] != "proposed":
                    raise ProblemError(
                        409,
                        "INVALID_STATE",
                        "Case action already decided",
                        "Đề xuất này đã được xử lý trước đó.",
                    )

                case_row = conn.execute(
                    "SELECT case_id, status FROM risk.cases WHERE case_id = %s FOR UPDATE",
                    (act["case_id"],),
                ).fetchone()
                if case_row is None or case_row["status"] != "open":
                    raise ProblemError(
                        409,
                        "INVALID_STATE",
                        "Case is closed",
                        "Hồ sơ đã đóng, không thể phê duyệt đề xuất.",
                    )

                act_payload = dict(act.get("payload") or {})
                if act["type"] == "propose_hard_block":
                    ind_ids = list(act_payload.get("indicator_ids") or [])
                    list_ref = str(act_payload.get("list_ref") or "")
                    ind_rows = conn.execute(
                        "SELECT indicator_id, kind, value_hash FROM risk.indicators WHERE indicator_id = ANY(%s)",
                        (ind_ids,),
                    ).fetchall()
                    if not ind_rows:
                        raise ProblemError(
                            404,
                            "NOT_FOUND",
                            "Indicators not found",
                            "Không tìm thấy chỉ báo của đề xuất chặn cứng.",
                        )
                    # Re-check official SIMO list right before applying hard block
                    refreshed_refs: dict[str, str] = {}
                    for r in ind_rows:
                        if r["kind"] not in SIMO_SUPPORTED_KINDS:
                            raise ProblemError(
                                422,
                                "VALIDATION_FAILED",
                                "Indicator not on official list",
                                "Chỉ báo không còn hợp lệ trên danh sách chính thức SIMO.",
                                errors=[{"field": "payload.indicator_ids", "code": "NOT_ON_OFFICIAL_LIST"}],
                            )
                        simo_res = simo.check_indicator(
                            kind=r["kind"],
                            value_hash=str(r["value_hash"]).lower(),
                        )
                        simo_ref = str(simo_res.get("list_ref") or "").strip()
                        if not simo_res.get("listed") or not simo_ref:
                            raise ProblemError(
                                422,
                                "VALIDATION_FAILED",
                                "Indicator not on official list",
                                "Chỉ báo không còn trên danh sách chính thức (SIMO), không thể duyệt chặn cứng.",
                                errors=[{"field": "payload.indicator_ids", "code": "NOT_ON_OFFICIAL_LIST"}],
                            )
                        refreshed_refs[r["indicator_id"]] = simo_ref
                    distinct_refs = list(dict.fromkeys(refreshed_refs.values()))
                    effective_list_ref = ", ".join(distinct_refs)
                    primary = ind_rows[0]
                    hb_id = new_id("hbk")
                    conn.execute(
                        """
                        INSERT INTO risk.hard_blocks (
                            hard_block_id, indicator_kind, value_hash, status,
                            indicator_ids, list_ref, indicator_list_refs, case_action_id, created_at, applied_at
                        )
                        VALUES (%s, %s, %s, 'active', %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            hb_id,
                            primary["kind"],
                            str(primary["value_hash"]).lower(),
                            [r["indicator_id"] for r in ind_rows],
                            effective_list_ref,
                            Jsonb(refreshed_refs),
                            action_id,
                            now,
                            now,
                        ),
                    )
                    conn.execute(
                        """
                        INSERT INTO core.outbox (event_id, type, schema_version, occurred_at, tenant_id, trace_id, data)
                        VALUES (%s, 'hard_block.applied', 1, %s, NULL, %s, %s)
                        """,
                        (
                            new_id("evt"),
                            now,
                            trace_id,
                            Jsonb(
                                {
                                    "hard_block_id": hb_id,
                                    "indicators": [
                                        {"kind": r["kind"], "value_hash": str(r["value_hash"]).lower()}
                                        for r in ind_rows
                                    ],
                                }
                            ),
                        ),
                    )
                elif act["type"] == "propose_cross_alert_withdrawal":
                    ca_id = str(act_payload.get("cross_alert_id") or "")
                    ca_upd = conn.execute(
                        """
                        UPDATE risk.cross_alerts
                        SET status = 'withdrawn', withdrawn_at = %s
                        WHERE cross_alert_id = %s AND status = 'published'
                        RETURNING cross_alert_id
                        """,
                        (now, ca_id),
                    ).fetchone()
                    if ca_upd is None:
                        raise ProblemError(
                            409,
                            "INVALID_STATE",
                            "Cross-alert already withdrawn",
                            "Cảnh báo chéo này đã được gỡ trước đó.",
                        )
                    conn.execute(
                        """
                        INSERT INTO core.outbox (event_id, type, schema_version, occurred_at, tenant_id, trace_id, data)
                        VALUES (%s, 'cross_alert.withdrawn', 1, %s, NULL, %s, %s)
                        """,
                        (
                            new_id("evt"),
                            now,
                            trace_id,
                            Jsonb({"cross_alert_id": ca_id}),
                        ),
                    )

                updated_act = conn.execute(
                    """
                    UPDATE risk.case_actions
                    SET status = 'applied', checker = %s, decided_at = %s
                    WHERE action_id = %s AND status = 'proposed'
                    RETURNING action_id, case_id, type, payload, maker, checker,
                              decision_note, status, created_at, decided_at
                    """,
                    (principal.staff_id, now, action_id),
                ).fetchone()
                if updated_act is None:
                    raise ProblemError(
                        409,
                        "INVALID_STATE",
                        "Case action already decided",
                        "Đề xuất này đã được xử lý đồng thời bởi người khác.",
                    )
                names = _staff_names(conn, {updated_act["maker"], principal.staff_id})
                payload = _format_case_action(updated_act, names)
                _finalize_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key or "",
                    status_code=200,
                    response_body=payload,
                )
        return JSONResponse(status_code=200, content=payload)

    @app.post("/console/case-actions/{action_id}:reject")
    def reject_case_action(
        action_id: str,
        body: RejectCaseActionBody,
        request: Request,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        principal = _authenticate(authorization)
        _require_roles(principal, CHECKER_ROLES, "từ chối đề xuất xử lý hồ sơ rủi ro (chỉ Trưởng nhóm Rủi ro)")
        note = body.note.strip()
        if not note:
            raise ProblemError(
                400,
                "VALIDATION_FAILED",
                "Note required",
                "Vui lòng nhập lý do từ chối đề xuất.",
                errors=[{"field": "note", "code": "required"}],
            )
        req_hash = _hash_payload({"action": "reject_case_action", "action_id": action_id, "note": note})
        path = request.url.path
        now = business_clock.now()
        now_wall = wall_clock.now()

        with database.connect(role="staff") as conn:
            with conn.transaction():
                cached = _claim_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key,
                    request_hash=req_hash,
                    now=now_wall,
                )
                if cached is not None:
                    return JSONResponse(status_code=cached[0], content=cached[1])

                act = conn.execute(
                    """
                    SELECT action_id, case_id, type, maker, status
                    FROM risk.case_actions
                    WHERE action_id = %s
                    FOR UPDATE
                    """,
                    (action_id,),
                ).fetchone()
                if act is None:
                    raise ProblemError(
                        404,
                        "NOT_FOUND",
                        "Case action not found",
                        "Không tìm thấy đề xuất trong hồ sơ rủi ro.",
                    )
                if act["maker"] == principal.staff_id:
                    raise ProblemError(
                        409,
                        "MAKER_CHECKER_VIOLATION",
                        "Maker-checker violation",
                        "Người duyệt phải là Trưởng nhóm Rủi ro khác với người đề xuất.",
                    )
                if act["status"] != "proposed":
                    raise ProblemError(
                        409,
                        "INVALID_STATE",
                        "Case action already decided",
                        "Đề xuất này đã được xử lý trước đó.",
                    )

                updated_act = conn.execute(
                    """
                    UPDATE risk.case_actions
                    SET status = 'rejected', checker = %s, decision_note = %s, decided_at = %s
                    WHERE action_id = %s AND status = 'proposed'
                    RETURNING action_id, case_id, type, payload, maker, checker,
                              decision_note, status, created_at, decided_at
                    """,
                    (principal.staff_id, note, now, action_id),
                ).fetchone()
                names = _staff_names(conn, {updated_act["maker"], principal.staff_id})
                payload = _format_case_action(updated_act, names)
                _finalize_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key or "",
                    status_code=200,
                    response_body=payload,
                )
        return JSONResponse(status_code=200, content=payload)

    @app.post("/console/case-actions/{action_id}:withdraw")
    def withdraw_case_action(
        action_id: str,
        request: Request,
        body: WithdrawCaseActionBody | None = None,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        principal = _authenticate(authorization)
        _require_roles(principal, RISK_ROLES, "rút đề xuất xử lý hồ sơ rủi ro")
        note = (body.note or "").strip() if body is not None else ""
        req_hash = _hash_payload({"action": "withdraw", "action_id": action_id, "note": note})
        path = request.url.path
        now = business_clock.now()
        now_wall = wall_clock.now()

        with database.connect(role="staff") as conn:
            with conn.transaction():
                cached = _claim_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key,
                    request_hash=req_hash,
                    now=now_wall,
                )
                if cached is not None:
                    return JSONResponse(status_code=cached[0], content=cached[1])

                act = conn.execute(
                    """
                    SELECT action_id, case_id, type, payload, maker, status
                    FROM risk.case_actions
                    WHERE action_id = %s
                    FOR UPDATE
                    """,
                    (action_id,),
                ).fetchone()
                if act is None:
                    raise ProblemError(
                        404,
                        "NOT_FOUND",
                        "Case action not found",
                        "Không tìm thấy đề xuất xử lý hồ sơ rủi ro.",
                    )
                if act["maker"] != principal.staff_id:
                    raise ProblemError(
                        403,
                        "FORBIDDEN",
                        "Only maker can withdraw proposal",
                        "Chỉ người tạo đề xuất mới có quyền tự rút đề xuất này.",
                    )
                if act["status"] != "proposed":
                    raise ProblemError(
                        409,
                        "INVALID_STATE",
                        "Case action already decided",
                        "Đề xuất này đã được xử lý trước đó.",
                    )

                updated_act = conn.execute(
                    """
                    UPDATE risk.case_actions
                    SET status = 'withdrawn',
                        decision_note = COALESCE(NULLIF(%s, ''), decision_note),
                        decided_at = %s
                    WHERE action_id = %s AND status = 'proposed'
                    RETURNING action_id, case_id, type, payload, maker, checker,
                              decision_note, status, created_at, decided_at
                    """,
                    (note, now, action_id),
                ).fetchone()
                names = _staff_names(conn, {updated_act["maker"]})
                payload = _format_case_action(updated_act, names)
                _finalize_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key or "",
                    status_code=200,
                    response_body=payload,
                )
        return JSONResponse(status_code=200, content=payload)

    @app.post("/console/cases/{case_id}:close")
    def close_case(
        case_id: str,
        body: CloseCaseBody,
        request: Request,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        principal = _authenticate(authorization)
        _require_roles(principal, RISK_ROLES, "đóng hồ sơ rủi ro")
        note = body.note.strip()
        if not note:
            raise ProblemError(
                400,
                "VALIDATION_FAILED",
                "Close note required",
                "Vui lòng nhập kết luận khi đóng hồ sơ.",
                errors=[{"field": "note", "code": "required"}],
            )
        req_hash = _hash_payload({"action": "close_case", "case_id": case_id, "note": note})
        path = request.url.path
        now = business_clock.now()
        now_wall = wall_clock.now()

        with database.connect(role="staff") as conn:
            with conn.transaction():
                cached = _claim_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key,
                    request_hash=req_hash,
                    now=now_wall,
                )
                if cached is not None:
                    return JSONResponse(status_code=cached[0], content=cached[1])

                case_row = conn.execute(
                    "SELECT case_id, status FROM risk.cases WHERE case_id = %s FOR UPDATE",
                    (case_id,),
                ).fetchone()
                if case_row is None:
                    raise ProblemError(
                        404,
                        "NOT_FOUND",
                        "Case not found",
                        "Không tìm thấy hồ sơ rủi ro.",
                    )
                if case_row["status"] != "open":
                    raise ProblemError(
                        409,
                        "INVALID_STATE",
                        "Case already closed",
                        "Hồ sơ này đã được đóng trước đó.",
                    )

                pending_cnt = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM risk.case_actions WHERE case_id = %s AND status = 'proposed'",
                    (case_id,),
                ).fetchone()
                if pending_cnt and int(pending_cnt["cnt"]) > 0:
                    raise ProblemError(
                        409,
                        "INVALID_STATE",
                        "Case has pending proposals",
                        "Hồ sơ còn đề xuất đang chờ duyệt; vui lòng duyệt hoặc từ chối hết đề xuất trước khi đóng.",
                    )

                updated_case = conn.execute(
                    """
                    UPDATE risk.cases
                    SET status = 'closed', close_note = %s, closed_by = %s, closed_at = %s
                    WHERE case_id = %s
                    RETURNING case_id, alert_ids, status, summary, created_by,
                              close_note, closed_by, closed_at, created_at
                    """,
                    (note, principal.staff_id, now, case_id),
                ).fetchone()
                names = _staff_names(conn, {updated_case["created_by"], principal.staff_id})
                payload = _format_case({**updated_case, "pending_action_count": 0}, names)
                _finalize_idempotency(
                    conn,
                    staff_id=principal.staff_id,
                    method="POST",
                    path=path,
                    key=idempotency_key or "",
                    status_code=200,
                    response_body=payload,
                )
        return JSONResponse(status_code=200, content=payload)

    # ------------------------------------------------------------------
    # §5 CSKH Evidence Lookup (F6) & Access Log
    # ------------------------------------------------------------------

    def _record_access_log(
        *,
        ticket_id: str,
        staff_id: str,
        resource_type: str,
        resource_id: str,
        outcome: str,
        now: datetime,
    ) -> None:
        with database.connect(role="staff") as conn:
            with conn.transaction():
                conn.execute(
                    """
                    INSERT INTO risk.access_log (
                        log_id, ticket_id, staff_id, resource_type, resource_id, outcome, accessed_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (new_id("acl"), ticket_id, staff_id, resource_type, resource_id, outcome, now),
                )

    @app.get("/console/evidence")
    def lookup_evidence(
        payment_intent_id: str | None = Query(default=None),
        rail_txn_id: str | None = Query(default=None),
        invoice_ref: str | None = Query(default=None),
        authorization: str | None = Header(default=None),
        x_ticket_id: str | None = Header(default=None, alias="X-Ticket-Id"),
    ) -> dict[str, Any]:
        principal = _authenticate(authorization)
        _require_roles(principal, EVIDENCE_ROLES, "tra cứu bằng chứng CSKH")
        now = business_clock.now()
        ticket = (x_ticket_id or "").strip()
        safe_ticket = (
            ticket
            if TICKET_ID_RE.fullmatch(ticket)
            else ("[MISSING_TICKET]" if not ticket else "[INVALID_TICKET]")
        )

        keys_provided = [
            (k, v.strip())
            for k, v in (
                ("payment_intent_id", payment_intent_id),
                ("rail_txn_id", rail_txn_id),
                ("invoice_ref", invoice_ref),
            )
            if v is not None and v.strip()
        ]
        safe_resource_id = "invalid_ref"
        key_format_ok = False
        if len(keys_provided) == 1:
            k0, v0 = keys_provided[0]
            if k0 == "invoice_ref":
                key_format_ok = bool(_SAFE_INVOICE_REF_RE.fullmatch(v0))
            elif k0 == "payment_intent_id":
                key_format_ok = bool(_SAFE_PI_REF_RE.fullmatch(v0))
            else:
                key_format_ok = bool(_SAFE_RAIL_REF_RE.fullmatch(v0))
            if key_format_ok:
                safe_resource_id = _ref_fingerprint(k0, v0, tenant_ref_salt)

        outcome = "error"
        try:
            if safe_ticket != ticket:
                outcome = "refused"
                raise ProblemError(
                    403,
                    "TICKET_REQUIRED",
                    "Ticket ID required",
                    "Cần mã ticket CSKH hợp lệ theo định dạng CS-YYYYMMDD-NNNN để tra bằng chứng.",
                )

            if len(keys_provided) != 1:
                outcome = "refused"
                raise ProblemError(
                    400,
                    "VALIDATION_FAILED",
                    "Exactly one lookup key required",
                    "Vui lòng nhập đúng một mã tra cứu: mã lệnh chi, mã giao dịch hoặc tham chiếu hóa đơn.",
                    errors=[{"field": "query", "code": "exactly_one_required"}],
                )

            lookup_type, lookup_value = keys_provided[0]
            if not key_format_ok:
                outcome = "refused"
                raise ProblemError(
                    400,
                    "VALIDATION_FAILED",
                    "Invalid lookup reference format",
                    "Định dạng mã tra cứu không hợp lệ.",
                    errors=[{"field": lookup_type, "code": "invalid_format"}],
                )

            with database.connect() as conn:
                with conn.transaction():
                    row = conn.execute(
                        """
                        SELECT risk.lookup_evidence_chain(%s, %s, %s, %s, %s) AS result
                        """,
                        (
                            principal.staff_id,
                            ticket,
                            lookup_type,
                            lookup_value,
                            tenant_ref_salt,
                        ),
                    ).fetchone()

                    data = (row or {}).get("result") or {"found": False}
                    if data.get("ambiguous"):
                        outcome = "ambiguous"
                        raise ProblemError(
                            409,
                            "INVALID_STATE",
                            "Ambiguous lookup reference",
                            "Tham chiếu khớp nhiều giao dịch hoặc nhiều cửa hàng; vui lòng dùng mã lệnh chi hoặc mã giao dịch cụ thể hơn.",
                        )
                    if data.get("invalid"):
                        outcome = "refused"
                        raise ProblemError(
                            400,
                            "VALIDATION_FAILED",
                            "Invalid invoice_ref format",
                            "Tham chiếu hóa đơn phải có dạng <MST bán>:<ký hiệu>:<số>.",
                            errors=[{"field": "invoice_ref", "code": "invalid_format"}],
                        )
                    if not data.get("found"):
                        outcome = "not_found"
                        raise ProblemError(
                            404,
                            "NOT_FOUND",
                            "Evidence not found",
                            "Không tìm thấy chuỗi bằng chứng khớp mã tra cứu.",
                        )

                    # Log the canonical id the DB resolved, never the typed reference (it may hold a phone number)
                    safe_resource_id = f"invoice_id:{data['invoice']['invoice_id']}"
                    inv = data["invoice"]
                    pi_id = data.get("payment_intent_id")
                    payment_intent_out: dict[str, Any] | None = None
                    if pi_id:
                        gate_pi = gate_client.get_intent(payment_intent_id=str(pi_id), ticket_id=ticket)
                        if gate_pi is not None:
                            rail_info = gate_pi.get("rail") if isinstance(gate_pi.get("rail"), dict) else {}
                            payment_intent_out = {
                                "payment_intent_id": str(gate_pi.get("payment_intent_id") or pi_id),
                                "status": str(gate_pi.get("status") or ""),
                                "channel": str(gate_pi.get("channel") or ""),
                                "amount_vnd": int(gate_pi.get("amount_vnd") or 0),
                                "payee_account_masked": inv.get("payee_account_masked"),
                                "rail_txn_id": rail_info.get("rail_txn_id") or data.get("rail_txn_id"),
                                "failure_code": rail_info.get("failure_code"),
                                "transfer_memo": f"{inv['seller_tax_id']} · {inv['symbol']} · {inv['number']}",
                                "settled_at": _iso(gate_pi.get("settled_at")),
                                "created_at": _iso(gate_pi.get("created_at")),
                            }

                    # Write success audit and document grant in the SAME transaction.
                    conn.execute("SET LOCAL ROLE staff")
                    conn.execute("SELECT set_config('app.staff_id', %s, true)", (principal.staff_id,))
                    conn.execute(
                        """
                        INSERT INTO risk.access_log (
                            log_id, ticket_id, staff_id, resource_type, resource_id, outcome, accessed_at
                        )
                        VALUES (%s, %s, %s, 'evidence_chain', %s, 'ok', %s)
                        """,
                        (new_id("acl"), ticket, principal.staff_id, safe_resource_id, now),
                    )

            findings_out = [
                {
                    "finding_id": f["finding_id"],
                    "bot_id": f["bot_id"],
                    "severity": f["severity"],
                    "reason_codes": list(f.get("reason_codes") or []),
                    "provenance": f["provenance"],
                    "created_at": _iso(f["created_at"]),
                }
                for f in (data.get("findings") or [])
            ]
            tool_calls_out = [
                {
                    "tool_call_id": tc["tool_call_id"],
                    "tool_id": tc["tool_id"],
                    "bot_id": tc["bot_id"],
                    "provenance": tc["provenance"],
                    "at": _iso(tc["at"]),
                }
                for tc in (data.get("tool_calls") or [])
            ]
            apv = data.get("approval")
            approval_out = (
                {
                    "approval_id": apv["approval_id"],
                    "status": apv["status"],
                    "method": apv["method"],
                    "channel": apv["channel"],
                    "amount_vnd": int(apv["amount_vnd"]),
                    "payee_account_masked": apv.get("payee_account_masked"),
                    "approver_role": apv.get("approver_role"),
                    "verification_result": apv.get("verification_result"),
                    "created_at": _iso(apv["created_at"]),
                }
                if apv
                else None
            )
            invoice_out = {
                "invoice_id": inv["invoice_id"],
                "document_id": inv["document_id"],
                "document_format": inv["document_format"],
                "document_sha256": inv["document_sha256"],
                "seller_name": inv.get("seller_name"),
                "seller_tax_id": inv["seller_tax_id"],
                "symbol": inv["symbol"],
                "number": inv["number"],
                "issued_on": inv.get("issued_on"),
                "total_vnd": int(inv["total_vnd"]) if inv.get("total_vnd") is not None else None,
                "status": inv["status"],
                "severity": inv.get("severity"),
                "reason_codes": list(inv.get("reason_codes") or []),
                "payee_account_masked": inv.get("payee_account_masked"),
                "seller_phone_masked": inv.get("seller_phone_masked"),
            }
            outcome = "ok"
            return {
                "ticket_id": ticket,
                "tenant_ref": data["tenant_ref"],
                "payment_intent": payment_intent_out,
                "invoice": invoice_out,
                "contract_items_matched": list(data.get("contract_items_matched") or []),
                "findings": findings_out,
                "tool_calls": tool_calls_out,
                "trace_id": data.get("trace_id"),
                "approval": approval_out,
            }
        except Exception:
            _record_access_log(
                ticket_id=safe_ticket,
                staff_id=principal.staff_id,
                resource_type="evidence_chain",
                resource_id=safe_resource_id,
                outcome=outcome,
                now=now,
            )
            raise

    @app.get("/console/evidence/documents/{document_id}")
    def get_evidence_document(
        document_id: str,
        authorization: str | None = Header(default=None),
        x_ticket_id: str | None = Header(default=None, alias="X-Ticket-Id"),
    ) -> dict[str, Any]:
        principal = _authenticate(authorization)
        _require_roles(principal, EVIDENCE_ROLES, "xem chứng từ bằng chứng CSKH")
        now = business_clock.now()
        ticket = (x_ticket_id or "").strip()
        safe_ticket = (
            ticket
            if TICKET_ID_RE.fullmatch(ticket)
            else ("[MISSING_TICKET]" if not ticket else "[INVALID_TICKET]")
        )
        safe_doc_id = (
            _ref_fingerprint("document_id", document_id, tenant_ref_salt)
            if _SAFE_DOC_ID_RE.fullmatch(document_id)
            else "invalid_ref"
        )
        outcome = "error"

        try:
            if safe_ticket != ticket:
                outcome = "refused"
                raise ProblemError(
                    403,
                    "TICKET_REQUIRED",
                    "Ticket ID required",
                    "Cần mã ticket CSKH hợp lệ theo định dạng CS-YYYYMMDD-NNNN để xem chứng từ.",
                )
            if safe_doc_id == "invalid_ref":
                outcome = "refused"
                raise ProblemError(
                    400,
                    "VALIDATION_FAILED",
                    "Invalid document ID",
                    "Mã chứng từ không hợp lệ.",
                    errors=[{"field": "document_id", "code": "invalid_format"}],
                )

            with database.connect() as conn:
                with conn.transaction():
                    row = conn.execute(
                        """
                        SELECT allowed, found, document_id, format, content_type, sha256, received_at,
                               seller_name, seller_tax_id, symbol, invoice_number, issued_on,
                               total_vnd, status, severity, reason_codes, seller_phone_masked
                        FROM risk.lookup_evidence_document(%s, %s, %s)
                        """,
                        (principal.staff_id, ticket, document_id),
                    ).fetchone()

                    if row is None or not row["allowed"]:
                        outcome = "refused"
                        raise ProblemError(
                            403,
                            "FORBIDDEN",
                            "Document not authorized for ticket",
                            "Chứng từ chỉ được xem khi đã nằm trong kết quả tra bằng chứng của cùng mã ticket trong vòng 1 giờ.",
                        )
                    if not row["found"]:
                        outcome = "not_found"
                        raise ProblemError(
                            404,
                            "NOT_FOUND",
                            "Document not found",
                            "Không tìm thấy chứng từ.",
                        )

                    safe_doc_id = str(row["document_id"])  # canonical id returned by the DB
                    fmt = str(row["format"])
                    masked_text = _render_masked_document_from_fields(dict(row), ticket_id=ticket)
                    conn.execute("SET LOCAL ROLE staff")
                    conn.execute("SELECT set_config('app.staff_id', %s, true)", (principal.staff_id,))
                    conn.execute(
                        """
                        INSERT INTO risk.access_log (
                            log_id, ticket_id, staff_id, resource_type, resource_id, outcome, accessed_at
                        )
                        VALUES (%s, %s, %s, 'evidence_document', %s, 'ok', %s)
                        """,
                        (new_id("acl"), ticket, principal.staff_id, safe_doc_id, now),
                    )
            outcome = "ok"
            return {
                "document_id": row["document_id"],
                "ticket_id": ticket,
                "format": fmt,
                "content_type": row["content_type"],
                "sha256": row["sha256"],
                "masked_text": masked_text,
                "received_at": _iso(row["received_at"]),
            }
        except Exception:
            _record_access_log(
                ticket_id=safe_ticket,
                staff_id=principal.staff_id,
                resource_type="evidence_document",
                resource_id=safe_doc_id,
                outcome=outcome,
                now=now,
            )
            raise

    @app.get("/console/access-log")
    def list_access_log(
        staff_id: str | None = Query(default=None),
        ticket_id: str | None = Query(default=None),
        from_ts: str | None = Query(default=None, alias="from"),
        to_ts: str | None = Query(default=None, alias="to"),
        cursor: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _authenticate(authorization)
        _require_roles(principal, ACCESS_LOG_ROLES, "xem nhật ký truy cập bằng chứng")

        where: list[str] = ["TRUE"]
        params: list[Any] = []
        if staff_id:
            where.append("staff_id = %s")
            params.append(staff_id.strip())
        if ticket_id:
            where.append("ticket_id = %s")
            params.append(ticket_id.strip())
        if from_ts:
            try:
                from_dt = datetime.fromisoformat(from_ts)
            except ValueError as exc:
                raise ProblemError(
                    400,
                    "VALIDATION_FAILED",
                    "Invalid from timestamp",
                    "Mốc thời gian bắt đầu không hợp lệ.",
                    errors=[{"field": "from", "code": "invalid"}],
                ) from exc
            where.append("accessed_at >= %s")
            params.append(from_dt)
        if to_ts:
            try:
                to_dt = datetime.fromisoformat(to_ts)
            except ValueError as exc:
                raise ProblemError(
                    400,
                    "VALIDATION_FAILED",
                    "Invalid to timestamp",
                    "Mốc thời gian kết thúc không hợp lệ.",
                    errors=[{"field": "to", "code": "invalid"}],
                ) from exc
            where.append("accessed_at <= %s")
            params.append(to_dt)
        if cursor:
            cur_ts, cur_id = _decode_cursor(cursor)
            where.append("(accessed_at, log_id) < (%s, %s)")
            params.extend([cur_ts, cur_id])

        params.append(limit + 1)
        with database.connect(role="staff") as conn:
            rows = conn.execute(
                f"""
                SELECT log_id, ticket_id, staff_id, resource_type, resource_id, outcome, accessed_at
                FROM risk.access_log
                WHERE {' AND '.join(where)}
                ORDER BY accessed_at DESC, log_id DESC
                LIMIT %s
                """,
                params,
            ).fetchall()
            has_more = len(rows) > limit
            page_rows = rows[:limit]
            names = _staff_names(conn, {r["staff_id"] for r in page_rows if r.get("staff_id")})

        items = [_format_access_log_entry(r, names) for r in page_rows]
        next_cursor = (
            _encode_cursor(page_rows[-1]["accessed_at"], page_rows[-1]["log_id"])
            if has_more and page_rows
            else None
        )
        return {"items": items, "next_cursor": next_cursor}

    @app.get("/console/tenants/{tenant_id}/stores", response_model=list[console_models.ConsoleStore])
    def list_tenant_stores(
        tenant_id: str,
        authorization: str | None = Header(default=None),
    ) -> list[dict[str, Any]]:
        principal = _authenticate(authorization)
        _require_roles(principal, ACCESS_LOG_ROLES, "xem cửa hàng của khách hàng")
        with database.connect() as conn:
            rows = conn.execute(
                "SELECT store_id, name, address FROM control.console_stores(%s, %s)",
                (principal.staff_id, tenant_id),
            ).fetchall()
        if not rows:
            raise ProblemError(404, "NOT_FOUND", "Tenant not found", "Không tìm thấy khách hàng.")
        return [row for row in rows if row["store_id"] is not None]

    @app.get("/console/bots", response_model=list[console_models.ConsoleBot])
    def list_platform_bots(authorization: str | None = Header(default=None)) -> list[dict[str, Any]]:
        principal = _authenticate(authorization)
        _require_roles(principal, frozenset({"platform_admin"}), "xem danh mục trợ lý")
        with database.connect() as conn:
            return conn.execute(
                "SELECT bot_id, name, enabled, archived, active_version, tenant_bot_count FROM control.console_bots(%s)",
                (principal.staff_id,),
            ).fetchall()

    @app.get("/console/model-configs", response_model=list[console_models.ConsoleModelConfig])
    def list_platform_model_configs(authorization: str | None = Header(default=None)) -> list[dict[str, Any]]:
        principal = _authenticate(authorization)
        _require_roles(principal, frozenset({"platform_admin"}), "xem cấu hình mô hình")
        with database.connect(role="staff") as conn:
            return conn.execute(
                "SELECT purpose, primary_model, fallback_model, max_tokens, timeout_s FROM control.model_configs ORDER BY purpose"
            ).fetchall()

    @app.get("/console/bots/{bot_id}/metrics", response_model=console_models.ConsoleBotMetrics)
    def get_platform_bot_metrics(
        bot_id: str,
        window_days: int | None = Query(default=None, ge=1),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _authenticate(authorization)
        _require_roles(principal, frozenset({"platform_admin"}), "xem chất lượng trợ lý")
        days = window_days if window_days is not None else cfg.console_metrics_window_days
        now = business_clock.now()
        try:
            start = now - timedelta(days=days)
        except OverflowError as exc:
            raise ProblemError(400, "VALIDATION_FAILED", "Invalid window", "Khoảng thời gian không hợp lệ.") from exc
        with database.connect() as conn:
            row = conn.execute(
                "SELECT jobs, green, yellow, red FROM control.console_bot_metrics(%s, %s, %s, %s)",
                (principal.staff_id, bot_id, start, now),
            ).fetchone()
        if row is None:
            raise ProblemError(404, "NOT_FOUND", "Bot not found", "Không tìm thấy trợ lý.")
        return {
            "window_days": days,
            "jobs": row["jobs"],
            "findings_by_severity": {severity: row[severity] for severity in ("green", "yellow", "red")},
            "timeout_rate": None,
            "invalid_output_rate": None,
            "false_alarm_rate": None,
        }

    @app.get("/console/policies", response_model=console_models.ConsolePolicies)
    def get_platform_policies(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        _authenticate(authorization)
        with database.connect(role="staff") as conn:
            row = conn.execute(
                "SELECT value FROM control.policies WHERE kind = 'platform_limits' AND status = 'active' ORDER BY updated_at DESC, policy_id DESC LIMIT 1"
            ).fetchone()
            if row is None:
                raise ProblemError(503, "UPSTREAM_UNAVAILABLE", "Platform limits unavailable", "Không tải được trần nền tảng, vui lòng thử lại.")
            limits = row["value"]
            switches = conn.execute(
                "SELECT policy_id, scope, status, engaged_at FROM control.policies WHERE kind = 'kill_switch' AND status = 'engaged' ORDER BY engaged_at DESC, policy_id DESC"
            ).fetchall()
        return {
            "platform_limits": {key: limits[key] for key in ("auto_pay_per_invoice_vnd", "auto_pay_per_day_vnd", "updated_at")},
            "kill_switches": switches,
        }
    # ------------------------------------------------------------------
    # §6 Read-only Agent Operational Traces (Phase 2 A2 — PA & RL only)
    # ------------------------------------------------------------------

    def _record_trace_access_log(
        *,
        staff_id: str,
        action: str,
        target_job_id: str | None,
        outcome: str,
        filter_summary: dict[str, Any],
        now_wall: datetime,
    ) -> None:
        try:
            with database.connect(role="staff") as conn:
                with conn.transaction():
                    conn.execute(
                        """
                        INSERT INTO risk.trace_access_log (
                            log_id, staff_id, action, target_job_id, outcome, filter_summary, accessed_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            new_id("tal"), staff_id, action, target_job_id, outcome,
                            Jsonb(filter_summary), now_wall,
                        ),
                    )
        except psycopg.Error:
            logger.warning("Trace audit could not be recorded for %s", action)

    @app.get("/console/jobs")
    def list_console_jobs(
        from_ts: str | None = Query(default=None, alias="from"),
        to_ts: str | None = Query(default=None, alias="to"),
        task_type: str | None = Query(default=None),
        status: str | None = Query(default=None),
        bot_id: str | None = Query(default=None),
        tenant_ref: str | None = Query(default=None),
        cursor: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _authenticate(authorization)
        now_wall = wall_clock.now()
        filter_summary: dict[str, Any] = {}
        outcome = "error"

        try:
            if not (set(principal.roles) & TRACE_ROLES):
                outcome = "refused"
                raise ProblemError(
                    403,
                    "FORBIDDEN",
                    "Insufficient staff role",
                    "Tài khoản hiện tại không có quyền xem danh sách truy vết agent.",
                )

            from_dt: datetime | None = None
            to_dt: datetime | None = None
            if from_ts:
                try:
                    from_dt = datetime.fromisoformat(from_ts)
                except ValueError as exc:
                    outcome = "refused"
                    raise ProblemError(
                        400,
                        "VALIDATION_FAILED",
                        "Invalid from timestamp",
                        "Mốc thời gian bắt đầu không hợp lệ.",
                        errors=[{"field": "from", "code": "invalid"}],
                    ) from exc
                filter_summary["from"] = _iso(from_dt)
            if to_ts:
                try:
                    to_dt = datetime.fromisoformat(to_ts)
                except ValueError as exc:
                    outcome = "refused"
                    raise ProblemError(
                        400,
                        "VALIDATION_FAILED",
                        "Invalid to timestamp",
                        "Mốc thời gian kết thúc không hợp lệ.",
                        errors=[{"field": "to", "code": "invalid"}],
                    ) from exc
                filter_summary["to"] = _iso(to_dt)

            clean_task_type = task_type.strip() if task_type else None
            if clean_task_type is not None:
                if clean_task_type not in VALID_TASK_TYPES:
                    outcome = "refused"
                    raise ProblemError(
                        400,
                        "VALIDATION_FAILED",
                        "Invalid task_type",
                        "Loại tác vụ không hợp lệ.",
                        errors=[{"field": "task_type", "code": "invalid"}],
                    )
                filter_summary["task_type"] = clean_task_type

            clean_status = status.strip() if status else None
            if clean_status is not None:
                if clean_status not in VALID_JOB_STATUSES:
                    outcome = "refused"
                    raise ProblemError(
                        400,
                        "VALIDATION_FAILED",
                        "Invalid status",
                        "Trạng thái job không hợp lệ.",
                        errors=[{"field": "status", "code": "invalid"}],
                    )
                filter_summary["status"] = clean_status

            clean_bot_id = bot_id.strip() if bot_id else None
            if clean_bot_id is not None:
                if len(clean_bot_id) > 64:
                    outcome = "refused"
                    raise ProblemError(
                        400,
                        "VALIDATION_FAILED",
                        "Invalid bot_id",
                        "Mã bot lọc không hợp lệ.",
                        errors=[{"field": "bot_id", "code": "invalid"}],
                    )
                filter_summary["bot_id_ref"] = _ref_fingerprint("bot_id", clean_bot_id, tenant_ref_salt)

            clean_tenant_ref = tenant_ref.strip() if tenant_ref else None
            if clean_tenant_ref is not None:
                if not is_valid_tenant_ref(clean_tenant_ref):
                    outcome = "refused"
                    raise ProblemError(
                        400,
                        "VALIDATION_FAILED",
                        "Invalid tenant_ref",
                        "Mã chuỗi cửa hàng ẩn danh phải có dạng tref_<16 ký tự hex>.",
                        errors=[{"field": "tenant_ref", "code": "invalid_format"}],
                    )
                filter_summary["tenant_ref"] = clean_tenant_ref

            cur_ts: datetime | None = None
            cur_id: str | None = None
            if cursor:
                try:
                    cur_ts, cur_id = _decode_cursor(cursor)
                except ProblemError:
                    outcome = "refused"
                    raise

            # Connect as login role `console_api` (NO `SET LOCAL ROLE staff`) so only the narrow
            # SECURITY DEFINER function is executable, and DB verifies PA/RL staff role.
            with database.connect() as conn:
                with conn.transaction():
                    try:
                        row = conn.execute(
                            """
                            SELECT risk.list_console_jobs(
                                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                            ) AS result
                            """,
                            (
                                principal.staff_id,
                                tenant_ref_salt,
                                clean_task_type,
                                clean_status,
                                clean_bot_id,
                                clean_tenant_ref,
                                from_dt,
                                to_dt,
                                cur_ts,
                                cur_id,
                                limit,
                            ),
                        ).fetchone()
                    except psycopg.Error as exc:
                        if "STAFF_FORBIDDEN" in str(exc):
                            outcome = "refused"
                            raise ProblemError(
                                403,
                                "FORBIDDEN",
                                "Insufficient staff role",
                                "Tài khoản hiện tại không có quyền xem danh sách truy vết agent.",
                            ) from exc
                        raise

                    raw_items = list(((row or {}).get("result") or {}).get("items") or [])
                    page_rows = raw_items[:limit]
                    items = [project_console_job_summary(r, iso_fn=_iso) for r in page_rows]
                    next_cursor = None
                    if len(raw_items) > limit:
                        last = page_rows[-1]
                        last_created = last["created_at"]
                        last_dt = (
                            datetime.fromisoformat(last_created)
                            if isinstance(last_created, str) else last_created
                        )
                        next_cursor = _encode_cursor(last_dt, str(last["job_id"]))
                    conn.execute("SET LOCAL ROLE staff")
                    conn.execute(
                        """
                        INSERT INTO risk.trace_access_log (
                            log_id, staff_id, action, target_job_id, outcome, filter_summary, accessed_at
                        )
                        VALUES (%s, %s, 'list_jobs', NULL, 'ok', %s, %s)
                        """,
                        (new_id("tal"), principal.staff_id, Jsonb(filter_summary), now_wall),
                    )
            return {"items": items, "next_cursor": next_cursor}
        except Exception as exc:
            _record_trace_access_log(
                staff_id=principal.staff_id,
                action="list_jobs",
                target_job_id=None,
                outcome=outcome,
                filter_summary=filter_summary,
                now_wall=now_wall,
            )
            if isinstance(exc, psycopg.Error):
                raise ProblemError(503, "UPSTREAM_UNAVAILABLE", "Trace unavailable", "Chưa tải được danh sách truy vết.") from exc
            raise

    @app.get("/console/jobs/{job_id}/trace")
    def get_console_job_trace(
        job_id: str,
        attempt: int | None = Query(default=None, ge=1),
        timeline_limit: int = Query(default=100, ge=1, le=200),
        timeline_offset: int = Query(default=0, ge=0),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _authenticate(authorization)
        now_wall = wall_clock.now()
        safe_job_id = job_id if is_valid_job_id(job_id) else "invalid_ref"
        filter_summary: dict[str, Any] = {
            "timeline_limit": timeline_limit,
            "timeline_offset": timeline_offset,
        }
        if attempt is not None:
            filter_summary["attempt"] = attempt
        outcome = "error"

        try:
            if not (set(principal.roles) & TRACE_ROLES):
                outcome = "refused"
                raise ProblemError(
                    403,
                    "FORBIDDEN",
                    "Insufficient staff role",
                    "Tài khoản hiện tại không có quyền xem truy vết job của agent.",
                )

            if safe_job_id == "invalid_ref":
                outcome = "refused"
                raise ProblemError(
                    400,
                    "VALIDATION_FAILED",
                    "Invalid job_id",
                    "Mã job không đúng định dạng (job_<26 ký tự>).",
                    errors=[{"field": "job_id", "code": "invalid_format"}],
                )

            with database.connect() as conn:
                with conn.transaction():
                    try:
                        row = conn.execute(
                            """
                            SELECT risk.get_console_job_trace(
                                %s, %s, %s, %s, %s, %s
                            ) AS result
                            """,
                            (
                                principal.staff_id,
                                job_id,
                                tenant_ref_salt,
                                attempt,
                                timeline_limit,
                                timeline_offset,
                            ),
                        ).fetchone()
                    except psycopg.Error as exc:
                        if "STAFF_FORBIDDEN" in str(exc):
                            outcome = "refused"
                            raise ProblemError(
                                403,
                                "FORBIDDEN",
                                "Insufficient staff role",
                                "Tài khoản hiện tại không có quyền xem truy vết job của agent.",
                            ) from exc
                        raise

                    data = (row or {}).get("result") or {"found": False}
                    if not data.get("found"):
                        outcome = "not_found"
                        raise ProblemError(
                            404,
                            "NOT_FOUND",
                            "Job not found",
                            "Không tìm thấy job tương ứng.",
                        )

                    result = project_console_job_trace(data, known_tool_ids=known_tool_ids, iso_fn=_iso)
                    conn.execute("SET LOCAL ROLE staff")
                    conn.execute(
                        """
                        INSERT INTO risk.trace_access_log (
                            log_id, staff_id, action, target_job_id, outcome, filter_summary, accessed_at
                        )
                        VALUES (%s, %s, 'get_job_trace', %s, 'ok', %s, %s)
                        """,
                        (new_id("tal"), principal.staff_id, job_id, Jsonb(filter_summary), now_wall),
                    )
            return result
        except Exception as exc:
            _record_trace_access_log(
                staff_id=principal.staff_id,
                action="get_job_trace",
                target_job_id=safe_job_id,
                outcome=outcome,
                filter_summary=filter_summary,
                now_wall=now_wall,
            )
            if isinstance(exc, psycopg.Error):
                raise ProblemError(503, "UPSTREAM_UNAVAILABLE", "Trace unavailable", "Chưa tải được truy vết của job.") from exc
            raise

    return app


if __name__ == "__main__":
    import uvicorn

    cfg = CoreSettings.from_env()
    uvicorn.run(create_console_app(cfg), host="0.0.0.0", port=cfg.console_port)
