"""Console API (/console/*, port 8002) — internal MoMo staff control plane (C1–C2)."""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import psycopg
from fastapi import FastAPI, Header, Query, Request
from fastapi.responses import JSONResponse
from paymatch_contracts import ReasonCode
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from core.persistence.db import Database
from core.risk.application.cross_alerts import publish_cross_alert
from core.shared.clock import Clock, SimWorldClock, SystemClock
from core.shared.config import CoreSettings
from core.shared.errors import ProblemError, install_error_handlers
from core.shared.ids import new_id
from core.shared.jwt_tokens import Ed25519KeyManager, HttpJwksVerifier, JwksVerifier

VN_TZ = timezone(timedelta(hours=7))

VALID_STAFF_ROLES: frozenset[str] = frozenset(
    {"risk_analyst", "risk_lead", "support_agent", "platform_admin"}
)
RISK_ROLES: frozenset[str] = frozenset({"risk_analyst", "risk_lead"})
CHECKER_ROLES: frozenset[str] = frozenset({"risk_lead"})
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

    return app


if __name__ == "__main__":
    import uvicorn

    cfg = CoreSettings.from_env()
    uvicorn.run(create_console_app(cfg), host="0.0.0.0", port=cfg.console_port)
