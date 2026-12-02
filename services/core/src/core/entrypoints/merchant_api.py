"""FastAPI process for merchant-api (port 8001, prefix /m) per contracts/openapi/core-merchant.yaml."""

from __future__ import annotations
from core.merchant.domain.citation_sources import citation_source

import asyncio
import base64
import hashlib
import json
import logging
import re
import threading
import time
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Literal

import psycopg
import uvicorn
from fastapi import Depends, FastAPI, File, Form, Header, Path, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import TypeAdapter, ValidationError, field_validator

from core.merchant.application.order_context import purchase_order_visible
from core.merchant.application.agent_memory import memory_references
from core.merchant.application.question_context import (
    current_question_user,
    invoice_visible,
    question_scope_current,
    question_stores,
    scope_contains,
)
from core.ingest.application.ingest_invoice import IngestCommand, ingest_invoice, queue_invoice_investigation
from core.merchant.application.invoice_trace import invoice_trace
from core.merchant.application.serializers import (
    build_full_invoice,
    build_invoice_summary,
    fmt_ts,
    serialize_approval,
    serialize_finding,
    serialize_job,
)
from core.merchant.domain.adjustment import adjustment_request_applies, build_adjustment_request_template
from core.merchant.domain.bulk_approval import bulk_exclusion
from core.merchant.domain.mandates import mandate_validation_error
from core.merchant.domain.operational_documents import price_purchase_order_lines
from core.merchant.domain.vendor_verification import (
    account_name_matches_vendor,
    vendor_verification_approval_payload,
)
from core.persistence.contract_items import load_effective_contract_prices
from core.persistence.db import Database
from core.persistence.outbox import emit_invoice_status_changed
from core.persistence.seeder import load_core_seed
from core.risk.application.escrow_guard import invoice_escrow_linked
from core.risk.domain.aggregation import REASON_CODE_RULES, SEVERITY_RANK
from core.shared.clock import Clock, SimWorldClock, SystemClock
from core.shared.config import CoreSettings
from core.shared.errors import ProblemError, install_error_handlers
from core.shared.hashing import action_hash, mask_account_number, mask_phone, payload_hash_approval, payload_hash_batch, sha256_jcs
from core.shared.ids import new_id
from core.shared.jwt_tokens import ALLOWED_STRONG_AMR, Ed25519KeyManager, HttpJwksVerifier, JwksVerifier
from core.tools.adapters.http_gate import HttpGateAdapter
from core.tools.adapters.http_sim_world import HttpSimWorldAdapter
from core.tools.ports import GateClientPort, SimWorldToolPort, UpstreamToolError
from paymatch_contracts import AutoPaySuspension, Mandate, ManualInvoiceFields, PlatformLimits, SignedMoneyVnd
from paymatch_contracts import merchant as merchant_models

logger = logging.getLogger(__name__)

VN_TZ = timezone(timedelta(hours=7))

ROLE_PERMISSIONS: dict[str, list[str]] = {
    "owner": [
        "invoices:read",
        "invoices:upload",
        "invoices:approve",
        "invoices:reject",
        "approval_queue:read",
        "notifications:read",
        "demo:reset",
    ],
    "accountant": [
        "invoices:read",
        "invoices:upload",
        "approval_queue:read",
        "notifications:read",
    ],
    "store_manager": [
        "invoices:read",
        "notifications:read",
    ],
}


@dataclass(frozen=True)
class SessionPrincipal:
    user_id: str
    tenant_id: str
    role: str
    store_ids: tuple[str, ...]
    name: str
    session_exp: int = 0


class ScheduleInvoicePaymentRequest(merchant_models.ScheduleInvoicePaymentRequest):
    @field_validator("scheduled_for", mode="before")
    @classmethod
    def validate_local_date(cls, value: Any) -> date:
        # Generated LocalDate uses a coercing date type without the contract's pattern.
        if isinstance(value, str):
            parsed = date.fromisoformat(value)
            if parsed.isoformat() == value:
                return parsed
        raise ValueError("Ngày phải có định dạng YYYY-MM-DD.")


class _BodyLimitExceeded(Exception):
    pass


class _UploadBodyLimitMiddleware:
    """I6: Pure-ASGI body-size guard enforcing upload byte limit BEFORE FastAPI multipart parsing/spooling."""

    def __init__(self, app: Any, *, max_body_bytes: int, upload_path: str = "/m/invoices:upload") -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes
        self.upload_path = upload_path

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or scope.get("method") != "POST" or scope.get("path") != self.upload_path:
            await self.app(scope, receive, send)
            return

        # 1. Fast-reject oversized Content-Length header before reading any body bytes
        for raw_k, raw_v in scope.get("headers") or []:
            if raw_k.lower() == b"content-length":
                try:
                    cl = int(raw_v.decode("ascii").strip())
                except ValueError:
                    cl = -1
                if cl > self.max_body_bytes:
                    resp = JSONResponse(
                        status_code=413,
                        content={
                            "type": "https://paymatch.dev/errors/PAYLOAD_TOO_LARGE",
                            "title": "Uploaded file exceeds maximum size",
                            "status": 413,
                            "code": "PAYLOAD_TOO_LARGE",
                            "detail": f"Kích thước yêu cầu tải lên vượt quá giới hạn cho phép ({self.max_body_bytes} bytes).",
                        },
                        media_type="application/problem+json",
                    )
                    await resp(scope, receive, send)
                    return

        # 2. Wrap ASGI receive() to cap chunked / unannounced streaming bodies before multipart spooling
        received = 0
        limit_exceeded = False
        response_started = False

        async def _guarded_receive() -> dict[str, Any]:
            nonlocal received, limit_exceeded
            message = await receive()
            if message.get("type") == "http.request":
                chunk = message.get("body") or b""
                received += len(chunk)
                if received > self.max_body_bytes:
                    limit_exceeded = True
                    raise _BodyLimitExceeded()
            return message

        async def _tracking_send(message: dict[str, Any]) -> None:
            nonlocal response_started
            if limit_exceeded:
                # Suppress any 400 generated by FastAPI/Starlette swallowing _BodyLimitExceeded during multipart parse
                return
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, _guarded_receive, _tracking_send)
        except _BodyLimitExceeded:
            limit_exceeded = True

        if limit_exceeded and not response_started:
            resp = JSONResponse(
                status_code=413,
                content={
                    "type": "https://paymatch.dev/errors/PAYLOAD_TOO_LARGE",
                    "title": "Uploaded file exceeds maximum size",
                    "status": 413,
                    "code": "PAYLOAD_TOO_LARGE",
                    "detail": f"Kích thước yêu cầu tải lên vượt quá giới hạn cho phép ({self.max_body_bytes} bytes).",
                },
                media_type="application/problem+json",
            )
            await resp(scope, receive, send)


def _extract_trace_id(traceparent: str | None) -> str | None:
    if not traceparent:
        return None
    parts = traceparent.split("-")
    return parts[1] if len(parts) >= 2 and len(parts[1]) == 32 else None


def _hash_request(payload: bytes | str) -> str:
    raw = payload.encode("utf-8") if isinstance(payload, str) else payload
    return hashlib.sha256(raw).hexdigest()


def _check_idempotency(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    method: str,
    path: str,
    key: str | None,
    request_hash: str,
) -> tuple[int, dict[str, Any]] | None:
    if not key or len(key) > 64:
        raise ProblemError(
            400,
            "VALIDATION_FAILED",
            "Missing or invalid Idempotency-Key",
            "Header Idempotency-Key (1..64 ký tự) là bắt buộc cho yêu cầu POST có tác dụng phụ.",
            errors=[{"field": "Idempotency-Key", "code": "required"}],
        )
    row = conn.execute(
        """
        SELECT request_hash, status_code, response_body, created_at
        FROM core.idempotency_keys
        WHERE tenant_id = %s AND method = %s AND path = %s AND idempotency_key = %s
        """,
        (tenant_id, method, path, key),
    ).fetchone()
    if row is None:
        return None
    if row["request_hash"] != request_hash:
        raise ProblemError(
            409,
            "IDEMPOTENCY_KEY_REUSED",
            "Idempotency key reused with different payload",
            "Idempotency-Key đã được dùng cho một yêu cầu khác trong 24 giờ qua.",
        )
    return int(row["status_code"]), dict(row["response_body"])


def _store_idempotency(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    method: str,
    path: str,
    key: str,
    request_hash: str,
    status_code: int,
    response_body: dict[str, Any],
    now: datetime,
) -> None:
    conn.execute(
        """
        INSERT INTO core.idempotency_keys (
            tenant_id, method, path, idempotency_key, request_hash, status_code, response_body, created_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (tenant_id, method, path, idempotency_key) DO NOTHING
        """,
        (tenant_id, method, path, key, request_hash, status_code, Jsonb(response_body), now),
    )


def _require_payment_mandate(
    conn: psycopg.Connection, *, tenant_id: str, status: str,
) -> dict[str, Any]:
    mandate = conn.execute(
        "SELECT version, mode FROM core.mandates WHERE tenant_id = %s ORDER BY version DESC LIMIT 1",
        (tenant_id,),
    ).fetchone()
    if mandate is None or mandate["mode"] == "review_only":
        raise ProblemError(
            409,
            "INVALID_STATE",
            "Action not allowed in current state",
            "Mandate hiện tại đang ở chế độ review_only; PayMatch chỉ đối soát, không phát lệnh chi.",
            current_status=status,
            errors=[{"field": "mandate", "code": "MANDATE_REVIEW_ONLY"}],
        )
    return mandate


def _supersede_invoice_approval(
    conn: psycopg.Connection, *, inv: dict[str, Any], now: datetime, reason: str,
) -> None:
    conn.execute(
        """
        UPDATE core.approvals
        SET status = 'superseded', superseded_at = %s, superseded_reason = %s
        WHERE tenant_id = %s AND invoice_id = %s AND status = 'active'
        """,
        (now, reason, inv["tenant_id"], inv["invoice_id"]),
    )


def _verify_step_up_proof(
    verifier: JwksVerifier, principal: SessionPrincipal, auth_proof: str, expected_action_hash: str,
) -> dict[str, Any]:
    proof_claims = verifier.verify_auth_proof(auth_proof)
    if proof_claims.get("sub") != principal.user_id:
        raise ProblemError(
            403, "STEP_UP_INVALID", "Step-up subject mismatch", "auth_proof không thuộc người dùng hiện tại."
        )
    if proof_claims.get("action_hash") != expected_action_hash:
        raise ProblemError(
            403, "STEP_UP_INVALID", "Step-up action_hash mismatch", "auth_proof không khớp action_hash của hành động duyệt này."
        )
    amr_val = proof_claims.get("amr")
    if (
        not isinstance(amr_val, list)
        or not amr_val
        or not all(isinstance(x, str) for x in amr_val)
        or not (set(amr_val) & ALLOWED_STRONG_AMR)
    ):
        raise ProblemError(
            403, "STEP_UP_INVALID", "Missing strong auth factor", "auth_proof thiếu yếu tố xác thực mạnh hợp lệ (amr)."
        )
    if not proof_claims.get("jti"):
        raise ProblemError(403, "STEP_UP_INVALID", "Missing jti", "auth_proof thiếu jti.")
    return proof_claims


def _consume_step_up_proof(
    conn: psycopg.Connection, principal: SessionPrincipal, proof_jti: str, expected_action_hash: str, now: datetime,
) -> None:
    used = conn.execute(
        """
        INSERT INTO core.used_auth_proofs (jti, tenant_id, user_id, action_hash, used_at)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (jti) DO NOTHING
        RETURNING jti
        """,
        (proof_jti, principal.tenant_id, principal.user_id, expected_action_hash, now),
    ).fetchone()
    if used is None:
        raise ProblemError(
            403, "STEP_UP_INVALID", "Replay of auth_proof", "auth_proof đã được sử dụng trước đó."
        )


def _post_idempotency_args(
    request: Request, principal: SessionPrincipal, key: str | None, body_json: str,
) -> dict[str, Any]:
    return {
        "tenant_id": principal.tenant_id, "method": "POST", "path": request.url.path,
        "key": key, "request_hash": _hash_request(body_json),
    }


def _lock_operational_idempotency(
    conn: psycopg.Connection, request: Request, principal: SessionPrincipal, key: str | None, body_json: str,
) -> dict[str, Any]:
    args = _post_idempotency_args(request, principal, key, body_json)
    if key and len(key) <= 64:
        lock_key = json.dumps([principal.tenant_id, request.url.path, key])
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (lock_key,))
    return args


def _escrow_link_editable(conn: psycopg.Connection, inv: dict[str, Any]) -> bool:
    """F7: the order link may change only before the owner approves (no active approval on the invoice)."""
    if inv["status"] not in {"investigating", "pending_approval", "blocked"}:
        return False
    active = conn.execute(
        "SELECT 1 FROM core.approvals WHERE tenant_id = %s AND invoice_id = %s AND status = 'active' LIMIT 1",
        (inv["tenant_id"], inv["invoice_id"]),
    ).fetchone()
    return active is None


def _document_scope(principal: SessionPrincipal) -> tuple[list[str], list[Any]]:
    if principal.role == "store_manager":
        return ["tenant_id = %s", "store_id = ANY(%s)"], [principal.tenant_id, list(principal.store_ids)]
    return ["tenant_id = %s"], [principal.tenant_id]


def _require_document_store(principal: SessionPrincipal, store_id: str) -> None:
    if principal.role == "store_manager" and store_id not in principal.store_ids:
        raise ProblemError(403, "ROLE_NOT_ALLOWED", "Store not allowed", "Tài khoản không được gán cho quán này.")


def _document_data(row: dict[str, Any], timestamp: str) -> dict[str, Any]:
    return {**{key: value for key, value in row.items() if key != "tenant_id"}, timestamp: fmt_ts(row[timestamp])}


# Display names for the merchant PO responses (decision 1A); internal-api keeps the bare PurchaseOrder.
# Item names follow the pricing rule: active contract effective on the PO day, newest valid_from wins
# (jsonb_object_agg keeps the last value per key: newest contract wins, then the smallest item_id as in pricing).
_PO_DISPLAY_COLUMNS = """
    (SELECT v.name FROM core.vendors v WHERE v.tenant_id = core.purchase_orders.tenant_id
        AND v.vendor_id = core.purchase_orders.vendor_id) AS vendor_name,
    (SELECT st.name FROM core.stores st WHERE st.tenant_id = core.purchase_orders.tenant_id
        AND st.store_id = core.purchase_orders.store_id) AS store_name,
    (SELECT jsonb_object_agg(ci.sku, ci.name ORDER BY vc.valid_from, vc.contract_id, ci.item_id DESC)
        FROM core.contract_items ci
        JOIN core.vendor_contracts vc ON vc.tenant_id = ci.tenant_id AND vc.contract_id = ci.contract_id
        WHERE vc.tenant_id = core.purchase_orders.tenant_id
          AND vc.vendor_id = core.purchase_orders.vendor_id
          AND vc.status = 'active'
          AND vc.valid_from <= (core.purchase_orders.created_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date
          AND (vc.valid_to IS NULL
               OR vc.valid_to >= (core.purchase_orders.created_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date)
    ) AS item_names
"""
UNNAMED_ITEM = "Mặt hàng chưa có tên trong hợp đồng"


def _merchant_purchase_order(row: dict[str, Any]) -> dict[str, Any]:
    names = row["item_names"] or {}
    data = {key: value for key, value in _document_data(row, "created_at").items() if key != "item_names"}
    return data | {"lines": [line | {"name": names.get(line["sku"], UNNAMED_ITEM)} for line in row["lines"]]}


def _invalid_order_state(status: str) -> ProblemError:
    return ProblemError(
        409, "INVALID_STATE", "Invalid purchase order state",
        "Trạng thái đơn đặt hàng hoặc phiếu nhập hiện có không cho phép thao tác này.", current_status=status,
    )


def _require_pending_verification(row: dict[str, Any]) -> None:
    if row["status"] != "pending":
        raise ProblemError(
            409, "INVALID_STATE", "Verification is already decided", "Yêu cầu xác minh đã được xử lý.",
            current_status=row["status"],
        )


def _serialize_vendor(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "vendor_id": row["vendor_id"], "name": row["name"], "tax_id": row["tax_id"],
        "phone_on_file_masked": mask_phone(row["phone_on_file"]) or "***",
        "status": row["status"], "created_at": fmt_ts(row["created_at"]),
    }


def _serialize_vendor_account(row: dict[str, Any]) -> dict[str, Any]:
    return {
        key: row[key] for key in merchant_models.VendorAccount.model_fields if key != "verified_at"
    } | {"verified_at": fmt_ts(row["verified_at"])}


def _serialize_vendor_verification(row: dict[str, Any]) -> dict[str, Any]:
    return {
        key: row[key] for key in merchant_models.VendorVerification.model_fields if key != "decided_at"
    } | {"decided_at": fmt_ts(row["decided_at"])}


def _serialize_conversation(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "conversation_id": row["conversation_id"], "user_id": row["user_id"], "title": row["title"],
        "context": row["context"], "status": row["status"],
        "created_at": fmt_ts(row["created_at"]), "updated_at": fmt_ts(row["updated_at"]),
    }


def _serialize_message(row: dict[str, Any]) -> dict[str, Any]:
    return {
        key: row[key]
        for key in (
            "message_id", "conversation_id", "role", "text", "status", "citations",
            "unverified_values", "tables", "proposed_actions", "job_id",
        )
    } | {"created_at": fmt_ts(row["created_at"])} | (
        {"memory_references": row["memory_references"]} if row.get("memory_references") else {}
    )


def _own_conversation(
    conn: psycopg.Connection, principal: SessionPrincipal, conversation_id: str, *, lock: bool = False,
) -> dict[str, Any]:
    # Another user's conversation is reported as missing, like another tenant's resource.
    row = conn.execute(
        f"""
        SELECT * FROM core.conversations
        WHERE tenant_id = %s AND conversation_id = %s AND user_id = %s
        {"FOR UPDATE" if lock else ""}
        """,
        (principal.tenant_id, conversation_id, principal.user_id),
    ).fetchone()
    if row is None:
        raise ProblemError(404, "NOT_FOUND", "Conversation not found", "Không tìm thấy hội thoại.")
    return row


def _conversation_messages(conn: psycopg.Connection, tenant_id: str, conversation_id: str) -> list[dict[str, Any]]:
    return conn.execute(
        """
        SELECT m.*, j.subject->'user' AS captured_scope
        FROM core.conversation_messages m
        LEFT JOIN core.jobs j ON j.tenant_id = m.tenant_id AND j.job_id = m.job_id
        WHERE m.tenant_id = %s AND m.conversation_id = %s
        ORDER BY m.seq
        """,
        (tenant_id, conversation_id),
    ).fetchall()


def _question_history(
    messages: list[dict[str, Any]], question: str, cfg: CoreSettings,
) -> list[dict[str, Any]]:
    """Session history as internal-api reads it: user text is trusted, assistant turns carry only ids and citations."""
    history: list[dict[str, Any]] = [{"role": "user", "text_trusted": question}]
    size = len(question)
    if cfg.question_context_enabled:
        messages = messages[-(cfg.question_history_max_messages - 1):]
    for message in reversed(messages):
        if message["role"] == "user":
            row = {"role": "user", "text_trusted": message["text"]}
        else:
            row = {"role": "assistant", "message_id": message["message_id"], "citations": message["citations"]}
            if cfg.question_context_enabled and message["turn_refs"]:
                row["turn_refs"] = message["turn_refs"]
        size += len(json.dumps(row, ensure_ascii=False))
        if cfg.question_context_enabled and size > cfg.question_history_max_chars:
            break
        history.append(row)
    return list(reversed(history))


def _question_principal(conn: psycopg.Connection, principal: SessionPrincipal) -> SessionPrincipal:
    captured = {"role": principal.role, "store_ids": list(principal.store_ids)}
    current = current_question_user(conn, principal.tenant_id, principal.user_id)
    if current is None:
        raise ProblemError(403, "FORBIDDEN", "Question scope changed", "Quyền đọc hội thoại đã thay đổi.")
    if scope_contains(current, captured):
        return principal
    if current["role"] == "store_manager":
        stores = set(current["store_ids"])
        if principal.role == "store_manager":
            stores.intersection_update(principal.store_ids)
        return replace(principal, role="store_manager", store_ids=tuple(sorted(stores)))
    return replace(principal, role=current["role"], store_ids=())


def _restrict_conversation_messages(
    conn: psycopg.Connection, principal: SessionPrincipal, messages: list[dict[str, Any]],
) -> None:
    scope = {"role": principal.role, "store_ids": list(principal.store_ids)}
    stores = question_stores(scope)
    for row in messages:
        if row["role"] != "assistant":
            continue
        visible = scope_contains(scope, row["captured_scope"])
        for ref in row["turn_refs"]:
            check = invoice_visible if ref["kind"] == "invoice" else purchase_order_visible
            visible = visible and check(conn, principal.tenant_id, ref["id"], stores)
        if not visible:
            row.update(text="", citations=[], tables=[], unverified_values=[], proposed_actions=[], turn_refs=[])
            row["scope_hidden"] = True
            if row["status"] == "completed":
                row["text"] = "Quyền đọc câu trả lời này đã thay đổi."


def _validate_conversation_context(
    conn: psycopg.Connection, principal: SessionPrincipal, context: Any,
) -> dict[str, str] | None:
    values = context.model_dump(exclude_none=True) if context is not None else {}
    po_id = values.get("purchase_order_id")
    if po_id and (values.get("invoice_id") or not purchase_order_visible(
        conn, principal.tenant_id, po_id, list(principal.store_ids) if principal.role == "store_manager" else None,
    )):
        raise ProblemError(
            400, "VALIDATION_FAILED", "Order not available", "Chọn một hóa đơn hoặc một đơn nhập hàng bạn có quyền xem.",
            errors=[{"field": "context.purchase_order_id", "code": "invalid"}],
        )
    if bot_id := values.get("bot_id"):
        bot = conn.execute(
            """
            SELECT v.manifest FROM control.bot_definitions d
            JOIN control.bot_versions v
              ON v.bot_id = d.bot_id AND v.tenant_id = d.tenant_id AND v.version = d.active_version
            WHERE (d.tenant_id = '' OR d.tenant_id = %s) AND d.bot_id = %s
              AND d.enabled AND NOT d.archived AND v.status = 'active'
            """,
            (principal.tenant_id, bot_id),
        ).fetchone()
        task_types = (bot["manifest"].get("task_types") or ["investigate_invoice"]) if bot else []
        if bot_id == "chief-accountant" or "question" not in task_types:
            raise ProblemError(
                400, "VALIDATION_FAILED", "Bot not available", "Bot không tồn tại hoặc không hoạt động.",
                errors=[{"field": "context.bot_id", "code": "invalid"}],
            )
    if invoice_id := values.get("invoice_id"):
        invoice = conn.execute(
            "SELECT store_id FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s",
            (principal.tenant_id, invoice_id),
        ).fetchone()
        hidden = invoice is None or (
            principal.role == "store_manager" and invoice["store_id"] not in principal.store_ids
        )
        if hidden:
            raise ProblemError(
                400, "VALIDATION_FAILED", "Invoice not available", "Không tìm thấy hóa đơn.",
                errors=[{"field": "context.invoice_id", "code": "invalid"}],
            )
    return values or None


def _require_job_reader(conn: psycopg.Connection, principal: SessionPrincipal, job: dict[str, Any] | None) -> None:
    """Question jobs (they stream answer text) are readable only by the asker; other jobs by O and A."""
    if job is not None and job["task_type"] == "question":
        asker = conn.execute(
            "SELECT 1 FROM core.conversations WHERE tenant_id = %s AND conversation_id = %s AND user_id = %s",
            (principal.tenant_id, job["subject"]["conversation_id"], principal.user_id),
        ).fetchone()
        if asker is not None and question_scope_current(conn, job):
            return
        job = None
    if job is None:
        raise ProblemError(404, "NOT_FOUND", "Job not found", "Không tìm thấy job.")
    if principal.role not in {"owner", "accountant"}:
        raise ProblemError(
            403, "ROLE_NOT_ALLOWED", "Role not allowed",
            f"Vai trò '{principal.role}' không có quyền thực hiện thao tác này.",
        )


def create_merchant_app(
    settings: CoreSettings | None = None,
    *,
    db: Database | None = None,
    admin_db: Database | None = None,
    sim_world: SimWorldToolPort | None = None,
    gate_client: GateClientPort | None = None,
    jwks_verifier: JwksVerifier | None = None,
    session_keys: Ed25519KeyManager | None = None,
    clock: Clock | None = None,
    security_clock: Clock | None = None,
) -> FastAPI:
    cfg = settings or CoreSettings.from_env()
    database = db or Database(cfg.database_url)
    # I7: merchant-api never holds migrator/admin DSN outside DEMO_MODE; demo reset uses narrow demo_reset role
    admin_database: Database | None = admin_db or (
        Database(cfg.demo_reset_database_url)
        if (cfg.demo_mode and cfg.demo_reset_database_url)
        else None
    )
    sim_adapter = sim_world or HttpSimWorldAdapter(
        cfg.sim_url, cfg.sim_core_service_key, max_pages=cfg.sim_source_max_pages
    )
    gate_adapter = gate_client or HttpGateAdapter(cfg.gate_url, cfg.gate_core_service_key)
    # I2: wall clock for JWT auth & preview expiry; business clock for business dates/demo data
    sec_clk = security_clock or SystemClock()
    verifier = jwks_verifier or HttpJwksVerifier(
        cfg.sim_url,
        cfg.sim_core_service_key,
        expected_issuer=cfg.identity_jwt_issuer,
        clock=sec_clk,
    )
    sess_keys = session_keys or Ed25519KeyManager(cfg.session_signing_key_pem)
    clk = clock or (
        SimWorldClock(cfg.sim_url, cfg.sim_core_service_key) if cfg.demo_mode else SystemClock()
    )

    app = FastAPI(title="PayMatch Merchant API", version="0.1.0")
    install_error_handlers(app)
    # I6 & N10: Pure-ASGI upload body guard runs BEFORE multipart parsing/spooling and INSIDE CORSMiddleware
    # so early 413 Problem responses still carry CORS headers for cross-origin frontends.
    app.add_middleware(
        _UploadBodyLimitMiddleware,
        max_body_bytes=cfg.max_invoice_bytes + 65536,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.settings = cfg
    app.state.db = database
    app.state.admin_db = admin_database
    app.state.sim_world = sim_adapter
    app.state.gate = gate_adapter
    app.state.jwks_verifier = verifier
    app.state.session_keys = sess_keys
    app.state.clock = clk
    app.state.security_clock = sec_clk

    # ---- Auth dependencies ----

    def require_principal(
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> SessionPrincipal:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise ProblemError(
                401,
                "UNAUTHENTICATED",
                "Authentication required",
                "Thiếu hoặc không hợp lệ Authorization Bearer token.",
            )
        token = authorization[7:].strip()
        claims = sess_keys.verify(
            token,
            audience="merchant-api",
            issuer="core",
            now_ts=int(sec_clk.now().timestamp()),
        )
        return SessionPrincipal(
            user_id=claims["sub"],
            tenant_id=claims["tenant_id"],
            role=claims["role"],
            store_ids=tuple(claims.get("store_ids") or []),
            name=claims.get("name", ""),
            session_exp=int(claims.get("exp") or 0),
        )

    def require_roles(*allowed: str):
        def _dep(principal: SessionPrincipal = Depends(require_principal)) -> SessionPrincipal:
            if principal.role not in allowed:
                raise ProblemError(
                    403,
                    "ROLE_NOT_ALLOWED",
                    "Role not allowed",
                    f"Vai trò '{principal.role}' không có quyền thực hiện thao tác này.",
                )
            return principal

        return _dep

    # ---- Probes (no auth) ----

    @app.get("/m/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/m/readyz")
    def readyz() -> dict[str, str]:
        if not database.ping():
            raise ProblemError(503, "UPSTREAM_UNAVAILABLE", "Database unavailable", "Chưa kết nối được Postgres.")
        return {"status": "ready"}

    # ---- Auth ----

    @app.post("/m/auth/session")
    def create_auth_session(body: merchant_models.AuthSessionRequest) -> dict[str, Any]:
        momo_claims = verifier.verify_momo_token(body.momo_token)
        user_id = momo_claims.get("sub")
        tenant_id = momo_claims.get("tenant_id")
        if not user_id or not tenant_id:
            raise ProblemError(401, "UNAUTHENTICATED", "Invalid momo_token", "momo_token thiếu sub hoặc tenant_id.")

        with database.connect(role="merchant", tenant_id=tenant_id) as conn:
            u = conn.execute(
                "SELECT user_id, tenant_id, name, role, store_ids FROM core.users WHERE user_id = %s",
                (user_id,),
            ).fetchone()
        if u is None:
            raise ProblemError(401, "UNAUTHENTICATED", "Unknown user", "Không tìm thấy người dùng trong hệ thống.")

        # I2: wall clock for session JWT iat/exp
        now_ts = int(sec_clk.now().timestamp())
        exp_ts = now_ts + cfg.session_ttl_seconds
        exp_dt = datetime.fromtimestamp(exp_ts, tz=VN_TZ)

        session_jwt = sess_keys.sign(
            {
                "iss": "core",
                "aud": "merchant-api",
                "sub": u["user_id"],
                "tenant_id": u["tenant_id"],
                "role": u["role"],
                "store_ids": list(u["store_ids"]),
                "name": u["name"],
                "iat": now_ts,
                "exp": exp_ts,
                "jti": new_id("jti"),
            }
        )
        return {
            "session_jwt": session_jwt,
            "expires_at": fmt_ts(exp_dt),
            "user": {
                "user_id": u["user_id"],
                "name": u["name"],
                "role": u["role"],
                "store_ids": list(u["store_ids"]),
            },
        }

    @app.get("/m/me")
    def get_me(principal: SessionPrincipal = Depends(require_principal)) -> dict[str, Any]:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            t = conn.execute(
                "SELECT tenant_id, name, tax_id FROM core.tenants WHERE tenant_id = %s",
                (principal.tenant_id,),
            ).fetchone()
        if t is None:
            raise ProblemError(404, "NOT_FOUND", "Tenant not found", "Không tìm thấy tenant.")
        permissions = list(ROLE_PERMISSIONS.get(principal.role, []))
        if cfg.memory_enabled:
            if principal.role == "owner":
                permissions.extend(["bot_memories:read", "bot_memories:write", "bot_memories:approve", "bot_memories:propose"])
            elif principal.role == "accountant":
                permissions.extend(["bot_memories:read", "bot_memories:propose"])
        return {
            "user_id": principal.user_id,
            "name": principal.name,
            "role": principal.role,
            "store_ids": list(principal.store_ids),
            "tenant": {k: t[k] for k in ("tenant_id", "name", "tax_id")},
            "permissions": permissions,
        }

    # ---- Invoices ----

    # ---- Vendors and account verifications ----

    def get_vendor_row(conn: psycopg.Connection, tenant_id: str, vendor_id: str, *, lock: bool = False) -> dict[str, Any]:
        row = conn.execute(
            "SELECT * FROM core.vendors WHERE tenant_id = %s AND vendor_id = %s" + (" FOR UPDATE" if lock else ""),
            (tenant_id, vendor_id),
        ).fetchone()
        if row is None:
            raise ProblemError(404, "NOT_FOUND", "Vendor not found", "Không tìm thấy nhà cung cấp.")
        return row

    def get_verification_row(
        conn: psycopg.Connection, tenant_id: str, verification_id: str, *, lock: bool = False,
    ) -> dict[str, Any]:
        row = conn.execute(
            "SELECT * FROM core.vendor_verifications WHERE tenant_id = %s AND verification_id = %s"
            + (" FOR UPDATE" if lock else ""),
            (tenant_id, verification_id),
        ).fetchone()
        if row is None:
            raise ProblemError(404, "NOT_FOUND", "Verification not found", "Không tìm thấy yêu cầu xác minh.")
        return row

    @app.post("/m/vendors", status_code=201, response_model=merchant_models.Vendor)
    def create_vendor(
        body: merchant_models.CreateVendorRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        traceparent: str | None = Header(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner")),
    ) -> JSONResponse:
        tenant_id = principal.tenant_id
        with database.connect(role="merchant", tenant_id=tenant_id) as conn:
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, body.model_dump_json())
            cached = _check_idempotency(conn, **idem)
            if cached is not None:
                return JSONResponse(status_code=cached[0], content=cached[1])
            inv = conn.execute(
                "SELECT * FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s FOR UPDATE",
                (tenant_id, body.invoice_id),
            ).fetchone()
            if inv is None:
                raise ProblemError(404, "NOT_FOUND", "Invoice not found", "Không tìm thấy hóa đơn.")
            if inv["status"] not in {"pending_approval", "blocked", "approved", "scheduled", "payment_failed"}:
                raise ProblemError(
                    409, "INVALID_STATE", "Action not allowed in current state",
                    "Không thể thêm nhà cung cấp ở trạng thái hiện tại của hóa đơn.", current_status=inv["status"],
                )
            tax_id = inv["seller_tax_id"].strip()
            name = (inv["untrusted"].get("seller_name", {}).get("text") or "").strip()
            missing = [{"field": field, "code": "required"} for field, value in (("tax_id", tax_id), ("name", name)) if not value]
            if missing:
                raise ProblemError(
                    400, "VALIDATION_FAILED", "Missing seller identity",
                    "Hóa đơn chưa có đủ tên và mã số thuế người bán.", errors=missing,
                )
            now = clk.now()
            phone = body.phone_on_file.strip()
            vendor = conn.execute(
                """
                INSERT INTO core.vendors
                    (vendor_id, tenant_id, name, tax_id, phone_on_file, phone_on_file_masked, email, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (tenant_id, tax_id) DO NOTHING RETURNING *
                """,
                (new_id("ven"), tenant_id, name, tax_id, phone, mask_phone(phone), body.email or "", now),
            ).fetchone()
            status_code = 201 if vendor else 200
            if vendor is None:
                vendor = conn.execute(
                    "SELECT * FROM core.vendors WHERE tenant_id = %s AND tax_id = %s", (tenant_id, tax_id),
                ).fetchone()
            updated = conn.execute(
                """
                UPDATE core.invoices SET vendor_id = %s, status = 'investigating', scheduled_for = NULL,
                    version = version + 1, updated_at = %s
                WHERE tenant_id = %s AND invoice_id = %s RETURNING *
                """,
                (vendor["vendor_id"], now, tenant_id, body.invoice_id),
            ).fetchone()
            _supersede_invoice_approval(conn, inv=inv, now=now, reason="NEW_JOB")
            queue_invoice_investigation(conn, tenant_id=tenant_id, invoice_id=body.invoice_id, now=now)
            actions = [("invoice.vendor_linked", "invoice", body.invoice_id)]
            if status_code == 201:
                actions.append(("vendor.created", "vendor", vendor["vendor_id"]))
            for action, resource_type, resource_id in actions:
                conn.execute(
                    "INSERT INTO core.audit_events "
                    "(audit_id, tenant_id, actor_type, actor_id, action, resource_type, resource_id, data, created_at) "
                    "VALUES (%s, %s, 'user', %s, %s, %s, %s, %s, %s)",
                    (new_id("aud"), tenant_id, principal.user_id, action, resource_type, resource_id,
                     Jsonb({"invoice_id": body.invoice_id, "vendor_id": vendor["vendor_id"]}), now),
                )
            emit_invoice_status_changed(
                conn, previous_status=inv["status"], inv=updated, now=now, trace_id=_extract_trace_id(traceparent),
            )
            response = _serialize_vendor(vendor)
            _store_idempotency(conn, **idem, status_code=status_code, response_body=response, now=now)
        return JSONResponse(status_code=status_code, content=response)

    @app.get("/m/vendors", response_model=merchant_models.VendorPage)
    def list_vendors(
        q: str | None = Query(default=None, max_length=64),
        status: list[Literal["active", "inactive"]] | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        cursor: str | None = Query(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> dict[str, Any]:
        clauses = ["tenant_id = %s"]
        params: list[Any] = [principal.tenant_id]
        if q:
            clauses.append("(name ILIKE %s OR tax_id ILIKE %s)")
            params.extend([f"%{q}%", f"%{q}%"])
        if status:
            clauses.append("status = ANY(%s)")
            params.append(status)
        offset = int(cursor) if (cursor and cursor.isdigit()) else 0
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            rows = conn.execute(
                f"""
                SELECT *, (
                    SELECT a.status FROM core.vendor_accounts a
                    WHERE a.tenant_id = core.vendors.tenant_id AND a.vendor_id = core.vendors.vendor_id
                      AND a.status IN ('verified', 'escrow_only')
                    ORDER BY a.status = 'verified' DESC LIMIT 1
                ) AS account_status
                FROM core.vendors WHERE {' AND '.join(clauses)}
                ORDER BY created_at DESC, vendor_id DESC LIMIT %s OFFSET %s
                """,
                (*params, limit + 1, offset),
            ).fetchall()
        return {
            "items": [{**_serialize_vendor(row), "account_status": row["account_status"]} for row in rows[:limit]],
            "next_cursor": str(offset + limit) if len(rows) > limit else None,
        }

    @app.get("/m/vendors/{vendor_id}", response_model=merchant_models.VendorDetail)
    def get_vendor(
        vendor_id: str,
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> dict[str, Any]:
        tenant_id = principal.tenant_id
        with database.connect(role="merchant", tenant_id=tenant_id) as conn:
            vendor = get_vendor_row(conn, tenant_id, vendor_id)
            accounts = conn.execute(
                """
                SELECT * FROM core.vendor_accounts WHERE tenant_id = %s AND vendor_id = %s
                ORDER BY verified_at DESC NULLS LAST, vendor_account_id DESC
                """,
                (tenant_id, vendor_id),
            ).fetchall()
            contracts = conn.execute(
                """
                SELECT contract_id, vendor_id, status, valid_from, valid_to, activated_by
                FROM core.vendor_contracts WHERE tenant_id = %s AND vendor_id = %s
                ORDER BY valid_from DESC, contract_id DESC
                """,
                (tenant_id, vendor_id),
            ).fetchall()
            items = conn.execute(
                """
                SELECT ci.contract_id, ci.item_id, ci.sku, ci.name, ci.base_unit,
                       ci.pack_spec, ci.pack_qty, ci.unit_price, ci.vat_rate
                FROM core.contract_items ci
                JOIN core.vendor_contracts vc ON vc.tenant_id = ci.tenant_id AND vc.contract_id = ci.contract_id
                WHERE vc.tenant_id = %s AND vc.vendor_id = %s
                ORDER BY ci.item_id
                """,
                (tenant_id, vendor_id),
            ).fetchall()

        items_by_contract: dict[str, list[dict[str, Any]]] = {}
        for item in items:
            items_by_contract.setdefault(item.pop("contract_id"), []).append(item)
        return {
            **_serialize_vendor(vendor),
            "accounts": [_serialize_vendor_account(account) for account in accounts],
            "contracts": [{**contract, "items": items_by_contract.get(contract["contract_id"], [])} for contract in contracts],
        }

    @app.post(
        "/m/vendors/{vendor_id}/account-changes", status_code=201, response_model=merchant_models.VendorVerification,
    )
    def create_vendor_account_change(
        vendor_id: str,
        body: merchant_models.CreateVendorAccountChangeRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> JSONResponse:
        tenant_id = principal.tenant_id
        idem = _post_idempotency_args(request, principal, idempotency_key, body.model_dump_json())
        with database.connect(role="merchant", tenant_id=tenant_id) as conn:
            vendor = get_vendor_row(conn, tenant_id, vendor_id, lock=True)
            cached = _check_idempotency(conn, **idem)
            if cached is not None:
                return JSONResponse(status_code=cached[0], content=cached[1])
            if not account_name_matches_vendor(vendor["name"], body.proposed_account.account_name):
                raise ProblemError(
                    422, "VALIDATION_FAILED", "Account name does not match vendor",
                    "Tên tài khoản phải trùng tên nhà cung cấp.",
                    errors=[{"field": "proposed_account", "code": "PERSONAL_ACCOUNT_NOT_ALLOWED"}],
                )
            now = clk.now()
            row = conn.execute(
                """
                INSERT INTO core.vendor_verifications (
                    verification_id, tenant_id, vendor_id, target_status, proposed_account, origin, status, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, 'pending', %s)
                RETURNING *
                """,
                (new_id("vvf"), tenant_id, vendor_id, body.target_status,
                 Jsonb(body.proposed_account.model_dump(mode="json")), Jsonb(body.origin.model_dump(mode="json")), now),
            ).fetchone()
            response = _serialize_vendor_verification(row)
            _store_idempotency(conn, **idem, status_code=201, response_body=response, now=now)
        return JSONResponse(status_code=201, content=response)

    @app.get("/m/vendor-verifications", response_model=merchant_models.VendorVerificationPage)
    def list_vendor_verifications(
        status: list[Literal["pending", "approved", "rejected"]] | None = Query(default=None),
        vendor_id: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        cursor: str | None = Query(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> dict[str, Any]:
        clauses = ["tenant_id = %s"]
        params: list[Any] = [principal.tenant_id]
        if status:
            clauses.append("status = ANY(%s)")
            params.append(status)
        if vendor_id:
            clauses.append("vendor_id = %s")
            params.append(vendor_id)
        offset = int(cursor) if (cursor and cursor.isdigit()) else 0
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM core.vendor_verifications WHERE {' AND '.join(clauses)}
                ORDER BY created_at DESC, verification_id DESC LIMIT %s OFFSET %s
                """,
                (*params, limit + 1, offset),
            ).fetchall()
        return {
            "items": [_serialize_vendor_verification(row) for row in rows[:limit]],
            "next_cursor": str(offset + limit) if len(rows) > limit else None,
        }

    @app.get("/m/vendor-verifications/{verification_id}", response_model=merchant_models.VendorVerification)
    def get_vendor_verification(
        verification_id: str,
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> dict[str, Any]:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            return _serialize_vendor_verification(get_verification_row(conn, principal.tenant_id, verification_id))

    @app.post("/m/vendor-verifications/{verification_id}:record-callback", response_model=merchant_models.VendorVerification)
    def record_vendor_verification_callback(
        verification_id: str,
        body: merchant_models.RecordVendorVerificationCallbackRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> JSONResponse:
        tenant_id = principal.tenant_id
        idem = _post_idempotency_args(request, principal, idempotency_key, body.model_dump_json())
        with database.connect(role="merchant", tenant_id=tenant_id) as conn:
            row = get_verification_row(conn, tenant_id, verification_id, lock=True)
            cached = _check_idempotency(conn, **idem)
            if cached is not None:
                return JSONResponse(status_code=cached[0], content=cached[1])
            _require_pending_verification(row)
            vendor = get_vendor_row(conn, tenant_id, row["vendor_id"])
            if not vendor["phone_on_file"].strip():
                raise ProblemError(
                    400, "VALIDATION_FAILED", "Vendor has no phone on file", "Nhà cung cấp chưa có số điện thoại lưu sẵn.",
                    errors=[{"field": "phone_on_file", "code": "required"}],
                )
            now = clk.now()
            callback = {
                "called_phone_on_file": True, "result": body.result.value, "note": body.note,
                "by_user_id": principal.user_id, "at": fmt_ts(now),
            }
            updated = conn.execute(
                """
                UPDATE core.vendor_verifications SET callback = %s
                WHERE tenant_id = %s AND verification_id = %s RETURNING *
                """,
                (Jsonb(callback), tenant_id, verification_id),
            ).fetchone()
            response = _serialize_vendor_verification(updated)
            _store_idempotency(conn, **idem, status_code=200, response_body=response, now=now)
        return JSONResponse(status_code=200, content=response)

    @app.post("/m/vendor-verifications/{verification_id}:reject", response_model=merchant_models.VendorVerification)
    def reject_vendor_verification(
        verification_id: str,
        body: merchant_models.RejectVendorVerificationRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: SessionPrincipal = Depends(require_roles("owner")),
    ) -> JSONResponse:
        tenant_id = principal.tenant_id
        idem = _post_idempotency_args(request, principal, idempotency_key, body.model_dump_json())
        with database.connect(role="merchant", tenant_id=tenant_id) as conn:
            row = get_verification_row(conn, tenant_id, verification_id, lock=True)
            cached = _check_idempotency(conn, **idem)
            if cached is not None:
                return JSONResponse(status_code=cached[0], content=cached[1])
            _require_pending_verification(row)
            now = clk.now()
            updated = conn.execute(
                """
                UPDATE core.vendor_verifications
                SET status = 'rejected', decided_by = %s, decided_at = %s, decision_note = %s
                WHERE tenant_id = %s AND verification_id = %s RETURNING *
                """,
                (principal.user_id, now, body.note, tenant_id, verification_id),
            ).fetchone()
            response = _serialize_vendor_verification(updated)
            _store_idempotency(conn, **idem, status_code=200, response_body=response, now=now)
        return JSONResponse(status_code=200, content=response)

    @app.post(
        "/m/vendor-verifications/{verification_id}:approve",
        response_model=merchant_models.ApproveVendorVerificationResponse,
    )
    def approve_vendor_verification(
        verification_id: str,
        body: merchant_models.ApproveVendorVerificationRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        traceparent: str | None = Header(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner")),
    ) -> JSONResponse:
        tenant_id = principal.tenant_id
        idem = _post_idempotency_args(request, principal, idempotency_key, body.model_dump_json())
        with database.connect(role="merchant", tenant_id=tenant_id) as conn:
            row = get_verification_row(conn, tenant_id, verification_id, lock=True)
            cached = _check_idempotency(conn, **idem)
            if cached is not None:
                return JSONResponse(status_code=cached[0], content=cached[1])
            _require_pending_verification(row)
            vendor_id = row["vendor_id"]
            # Serialize bank account replacement across different verifications of the same vendor.
            get_vendor_row(conn, tenant_id, vendor_id, lock=True)
            payload = vendor_verification_approval_payload(row, body.evidence_note)
            expected_hash = action_hash("approve_vendor_verification", verification_id, sha256_jcs(payload))
            proof_claims = _verify_step_up_proof(verifier, principal, body.auth_proof, expected_hash)

            target_status = row["target_status"]
            if target_status == "verified" and (
                payload["callback_result"] != "confirmed" or row["callback"].get("called_phone_on_file") is not True
            ):
                raise ProblemError(
                    400, "VALIDATION_FAILED", "Confirmed callback required", "Cần gọi lại số điện thoại lưu sẵn và xác nhận.",
                    errors=[{"field": "callback", "code": "required_confirmed"}],
                )
            if target_status == "escrow_only" and not (body.evidence_note or "").strip():
                raise ProblemError(
                    400, "VALIDATION_FAILED", "Evidence note required", "Cần ghi chú bằng chứng cho tài khoản chỉ nhận cọc.",
                    errors=[{"field": "evidence_note", "code": "required"}],
                )

            now = clk.now()
            _consume_step_up_proof(conn, principal, proof_claims["jti"], expected_hash, now)
            retired_id = None
            if target_status == "verified":
                retired = conn.execute(
                    """
                    WITH retired AS (
                        UPDATE core.vendor_accounts SET status = 'retired'
                        WHERE tenant_id = %s AND vendor_id = %s
                            AND kind = 'bank_account' AND status = 'verified'
                        RETURNING vendor_account_id, verified_at
                    )
                    SELECT vendor_account_id FROM retired
                    ORDER BY verified_at DESC NULLS LAST, vendor_account_id DESC LIMIT 1
                    """,
                    (tenant_id, vendor_id),
                ).fetchone()
                if retired:
                    retired_id = retired["vendor_account_id"]

            account_id = new_id("vac")
            proposed = payload["proposed_account"]
            account = conn.execute(
                """
                INSERT INTO core.vendor_accounts (
                    vendor_account_id, tenant_id, vendor_id, kind, bank_code, account_number,
                    account_number_masked, account_name, status, verified_at
                )
                VALUES (%s, %s, %s, 'bank_account', %s, %s, %s, %s, %s, %s)
                RETURNING *
                """,
                (account_id, tenant_id, vendor_id, proposed["bank_code"], proposed["account_number"],
                 mask_account_number(proposed["account_number"]), proposed["account_name"],
                 target_status, now if target_status == "verified" else None),
            ).fetchone()
            updated = conn.execute(
                """
                UPDATE core.vendor_verifications
                SET status = 'approved', vendor_account_id = %s, decided_by = %s, decided_at = %s, evidence_note = %s
                WHERE tenant_id = %s AND verification_id = %s RETURNING *
                """,
                (account_id, principal.user_id, now, body.evidence_note, tenant_id, verification_id),
            ).fetchone()
            conn.execute(
                """
                INSERT INTO core.outbox (event_id, type, schema_version, occurred_at, tenant_id, trace_id, data)
                VALUES (%s, 'vendor_account.changed', 1, %s, %s, %s, %s)
                """,
                (new_id("evt"), now, tenant_id, _extract_trace_id(traceparent), Jsonb({
                    "vendor_id": vendor_id, "vendor_account_id": account_id,
                    "status": target_status, "retired_account_id": retired_id,
                })),
            )
            response = {
                "verification": _serialize_vendor_verification(updated),
                "account": _serialize_vendor_account(account),
            }
            _store_idempotency(conn, **idem, status_code=200, response_body=response, now=now)
        return JSONResponse(status_code=200, content=response)

    # ---- Approval batches (merchant-api.md §4) ----

    def batch_mandate(conn: psycopg.Connection, tenant_id: str) -> dict[str, Any]:
        _require_payment_mandate(conn, tenant_id=tenant_id, status="pending_approval")
        return conn.execute(
            "SELECT * FROM core.mandates WHERE tenant_id = %s ORDER BY version DESC LIMIT 1",
            (tenant_id,),
        ).fetchone()

    def batch_evaluation(invoice_id: str, tenant_id: str):
        try:
            return gate_adapter.evaluate_invoice(invoice_id=invoice_id, tenant_id=tenant_id)
        except UpstreamToolError as exc:
            raise ProblemError(503, "UPSTREAM_UNAVAILABLE", "Payment Gate unavailable",
                               "Không kết nối được cổng thanh toán PayMatch.") from exc

    def batch_job(conn: psycopg.Connection, tenant_id: str, invoice_id: str) -> str | None:
        row = conn.execute(
            "SELECT job_id FROM core.jobs WHERE tenant_id = %s AND invoice_id = %s AND status = 'completed' "
            "ORDER BY completed_at DESC NULLS LAST, job_id DESC LIMIT 1", (tenant_id, invoice_id),
        ).fetchone()
        return row["job_id"] if row else None

    @app.post("/m/approval-batches:preview", status_code=201, response_model=merchant_models.ApprovalBatchPreview)
    def preview_approval_batch(
        body: merchant_models.ApprovalBatchPreviewRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: SessionPrincipal = Depends(require_roles("owner")),
    ) -> JSONResponse:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, body.model_dump_json())
            if cached := _check_idempotency(conn, **idem):
                return JSONResponse(status_code=cached[0], content=cached[1])
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("mandate:" + principal.tenant_id,))
            mandate = batch_mandate(conn, principal.tenant_id)
            items, snapshots = [], {}
            preview_id = new_id("prv")
            for invoice_id in dict.fromkeys(body.invoice_ids):
                inv = conn.execute(
                    "SELECT i.*, EXISTS (SELECT 1 FROM core.escrow_links l "
                    "WHERE l.tenant_id = i.tenant_id AND l.purchase_order_id = i.purchase_order_id "
                    "AND l.status = 'held') AS has_held_escrow FROM core.invoices i "
                    "WHERE i.tenant_id = %s AND i.invoice_id = %s",
                    (principal.tenant_id, invoice_id),
                ).fetchone()
                if inv is None:
                    raise ProblemError(404, "NOT_FOUND", "Invoice not found", "Không tìm thấy hóa đơn.")
                reason = bulk_exclusion(inv, mandate)
                intent = None
                if reason is None:
                    ev = batch_evaluation(invoice_id, principal.tenant_id)
                    intent = ev.intent_hash
                    if ev.channel == "escrow":
                        reason = "NOT_BULK_APPROVABLE"
                    elif ev.verification_required:
                        reason = "VERIFICATION_REQUIRED"
                    elif ev.decision == "DENY" or ev.payee_account_id is None or "bulk" not in ev.allowed_methods:
                        reason = "GATE_DENIED"
                    job_id = batch_job(conn, principal.tenant_id, invoice_id)
                    if reason is None and job_id is None:
                        reason = "INVALID_STATE"
                    snapshots[invoice_id] = {"version": inv["version"], "job_id": job_id}
                items.append({"invoice_id": invoice_id, "intent_hash": intent, "eligible": reason is None,
                              "excluded_reason": reason, "amount_vnd": inv["total_vnd"]})
            expected = action_hash("approve_batch", preview_id, payload_hash_batch(
                preview_id, [(item["invoice_id"], item["intent_hash"]) for item in items if item["eligible"]],
            ))
            now = sec_clk.now()
            expires_at = now + timedelta(seconds=cfg.approval_preview_ttl_seconds)
            conn.execute(
                "INSERT INTO core.approval_batch_previews "
                "(preview_id, tenant_id, user_id, mandate_version, items, snapshots, action_hash, created_at, expires_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (preview_id, principal.tenant_id, principal.user_id, mandate["version"], Jsonb(items),
                 Jsonb(snapshots), expected, now, expires_at),
            )
            result = {"preview_id": preview_id, "mandate_version": mandate["version"], "action_hash": expected,
                      "items": items, "eligible_total_vnd": sum(i["amount_vnd"] for i in items if i["eligible"]),
                      "expires_at": expires_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")}
            _store_idempotency(conn, **idem, status_code=201, response_body=result, now=clk.now())
        return JSONResponse(status_code=201, content=result)

    def load_batch_preview(conn: psycopg.Connection, principal: SessionPrincipal, preview_id: str) -> dict[str, Any]:
        row = conn.execute(
            "SELECT * FROM core.approval_batch_previews WHERE tenant_id = %s AND preview_id = %s "
            "AND user_id = %s FOR UPDATE", (principal.tenant_id, preview_id, principal.user_id),
        ).fetchone()
        if row is None or row["expires_at"] <= sec_clk.now():
            raise ProblemError(409, "INVALID_STATE", "Preview expired or consumed",
                               "Bản xem trước đã hết hạn hoặc đã được sử dụng.")
        return row

    def validate_batch_proof_time(claims: dict[str, Any], preview: dict[str, Any]) -> None:
        now = sec_clk.now()
        issued, expires = claims.get("iat"), claims.get("exp")
        created = preview["created_at"].timestamp()
        valid_issued = isinstance(issued, (int, float)) and not isinstance(issued, bool)
        if (not valid_issued or issued < (created if isinstance(issued, float) else int(created))
                or not isinstance(expires, (int, float)) or isinstance(expires, bool) or expires <= now.timestamp()):
            raise ProblemError(403, "STEP_UP_INVALID", "Invalid proof time", "Thời hạn xác thực không hợp lệ.")
        if preview["expires_at"] <= now:
            raise ProblemError(409, "INVALID_STATE", "Preview expired", "Bản xem trước đã hết hạn.")

    @app.post("/m/approval-batches", status_code=201, response_model=merchant_models.ApprovalBatch)
    def create_approval_batch(
        body: merchant_models.CreateApprovalBatchRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        traceparent: str | None = Header(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner")),
    ) -> JSONResponse:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, body.model_dump_json())
            if cached := _check_idempotency(conn, **idem):
                return JSONResponse(status_code=cached[0], content=cached[1])
            preview = load_batch_preview(conn, principal, body.preview_id)
            # Same lock as mandate signing: no version can be added during batch writes.
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("mandate:" + principal.tenant_id,))
            mandate = conn.execute(
                "SELECT * FROM core.mandates WHERE tenant_id = %s ORDER BY version DESC LIMIT 1",
                (principal.tenant_id,),
            ).fetchone()
            if mandate is None or mandate["version"] != preview["mandate_version"]:
                raise ProblemError(409, "INVALID_STATE", "Mandate changed", "Mandate đã thay đổi; hãy xem trước lại.",
                                   errors=[{"field": "mandate", "code": "MANDATE_CHANGED"}])
            _require_payment_mandate(conn, tenant_id=principal.tenant_id, status="pending_approval")
            expected = action_hash("approve_batch", body.preview_id, payload_hash_batch(
                body.preview_id, [(i["invoice_id"], i["intent_hash"]) for i in preview["items"] if i["eligible"]],
            ))
            claims = _verify_step_up_proof(verifier, principal, body.auth_proof, expected)
            if expected != preview["action_hash"]:
                raise ProblemError(403, "STEP_UP_INVALID", "Preview hash mismatch", "Bản xem trước không hợp lệ.")
            validate_batch_proof_time(claims, preview)
            batch_id, now, trace_id = new_id("bat"), clk.now(), _extract_trace_id(traceparent)
            items = []
            for item in preview["items"]:
                invoice_id = item["invoice_id"]
                result = {"invoice_id": invoice_id, "intent_hash": item["intent_hash"], "result": "excluded",
                          "excluded_reason": item["excluded_reason"], "approval_id": None}
                if item["eligible"]:
                    inv = conn.execute(
                        "SELECT i.*, EXISTS (SELECT 1 FROM core.escrow_links l "
                    "WHERE l.tenant_id = i.tenant_id AND l.purchase_order_id = i.purchase_order_id "
                    "AND l.status = 'held') AS has_held_escrow FROM core.invoices i "
                    "WHERE i.tenant_id = %s AND i.invoice_id = %s FOR UPDATE",
                        (principal.tenant_id, invoice_id),
                    ).fetchone()
                    reason = "INVALID_STATE" if inv is None else bulk_exclusion(inv, mandate)
                    snapshot = preview["snapshots"][invoice_id]
                    if reason is None and (inv["version"] != snapshot["version"] or
                                           batch_job(conn, principal.tenant_id, invoice_id) != snapshot["job_id"]):
                        reason = "INTENT_HASH_MISMATCH"
                    if reason is None:
                        ev = batch_evaluation(invoice_id, principal.tenant_id)
                        if ev.channel == "escrow":
                            reason = "NOT_BULK_APPROVABLE"
                        elif ev.verification_required:
                            reason = "VERIFICATION_REQUIRED"
                        elif ev.intent_hash != item["intent_hash"]:
                            reason = "INTENT_HASH_MISMATCH"
                        elif ev.decision == "DENY" or ev.payee_account_id is None or "bulk" not in ev.allowed_methods:
                            reason = "GATE_DENIED"
                    result["excluded_reason"] = reason
                    if reason is None:
                        approval_id = new_id("apv")
                        _supersede_invoice_approval(conn, inv=inv, now=now, reason="NEW_JOB")
                        conn.execute(
                            "INSERT INTO core.approvals (approval_id, tenant_id, invoice_id, job_id, status, "
                            "amount_vnd, payee_account_id, channel, intent_hash, approver_user_id, method, "
                            "mandate_version, bulk_batch_id, auth_proof_jti, created_at) "
                            "VALUES (%s, %s, %s, %s, 'active', %s, %s, %s, %s, %s, 'bulk', %s, %s, %s, %s)",
                            (approval_id, principal.tenant_id, invoice_id, snapshot["job_id"], ev.amount_vnd,
                             ev.payee_account_id, ev.channel, ev.intent_hash, principal.user_id, mandate["version"],
                             batch_id, claims["jti"], now),
                        )
                        updated = conn.execute(
                            "UPDATE core.invoices SET status = 'approved', version = version + 1, updated_at = %s "
                            "WHERE tenant_id = %s AND invoice_id = %s AND status = 'pending_approval' AND version = %s "
                            "RETURNING *", (now, principal.tenant_id, invoice_id, inv["version"]),
                        ).fetchone()
                        if updated is None:
                            raise ProblemError(409, "INVALID_STATE", "Concurrent update", "Hóa đơn đã thay đổi.")
                        conn.execute(
                            "INSERT INTO core.outbox (event_id, type, schema_version, occurred_at, tenant_id, trace_id, data) "
                            "VALUES (%s, 'approval.created', 1, %s, %s, %s, %s)",
                            (new_id("evt"), now, principal.tenant_id, trace_id, Jsonb({"approval_id": approval_id,
                             "invoice_id": invoice_id, "purchase_order_id": None, "method": "bulk", "reason": None})),
                        )
                        emit_invoice_status_changed(conn, previous_status=inv["status"], inv=updated, now=now, trace_id=trace_id)
                        result.update(result="approved", approval_id=approval_id)
                items.append(result)
            # Gate calls/row locks can take time; enforce wall-clock proof and preview validity again before commit.
            validate_batch_proof_time(claims, preview)
            _consume_step_up_proof(conn, principal, claims["jti"], expected, now)
            result = {"batch_id": batch_id, "preview_id": body.preview_id, "mandate_version": mandate["version"],
                      "created_by": principal.user_id, "created_at": fmt_ts(now), "items": items}
            conn.execute(
                "INSERT INTO core.approval_batches (batch_id, tenant_id, result) VALUES (%s, %s, %s)",
                (batch_id, principal.tenant_id, Jsonb(result)),
            )
            conn.execute("DELETE FROM core.approval_batch_previews WHERE tenant_id = %s AND preview_id = %s",
                         (principal.tenant_id, body.preview_id))
            _store_idempotency(conn, **idem, status_code=201, response_body=result, now=now)
        return JSONResponse(status_code=201, content=result)

    @app.get("/m/approval-batches/{batch_id}", response_model=merchant_models.ApprovalBatch)
    def get_approval_batch(
        batch_id: str,
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> dict[str, Any]:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            row = conn.execute("SELECT result FROM core.approval_batches WHERE tenant_id = %s AND batch_id = %s",
                               (principal.tenant_id, batch_id)).fetchone()
        if row is None:
            raise ProblemError(404, "NOT_FOUND", "Batch not found", "Không tìm thấy lượt duyệt.")
        return row["result"]

    # ---- Mandates and auto-pay suspensions (merchant-api.md §5) ----

    def platform_limits(conn: psycopg.Connection) -> dict[str, Any]:
        policy = conn.execute(
            "SELECT value, updated_at FROM control.policies "
            "WHERE kind = 'platform_limits' AND status = 'active' LIMIT 1"
        ).fetchone()
        if policy is None:
            raise ProblemError(503, "UPSTREAM_UNAVAILABLE", "Platform policy unavailable", "Không đọc được trần nền tảng.")
        return PlatformLimits.model_validate({
            **policy["value"], "updated_at": fmt_ts(policy["updated_at"]),
        }).model_dump(mode="json")

    def sign_mandate_payload(
        conn: psycopg.Connection, payload: dict[str, Any], *, preview: bool = False,
    ) -> dict[str, Any]:
        validated = merchant_models.SignMandatePayload.model_validate(payload).model_dump(mode="json")
        if code := mandate_validation_error(validated, platform_limits(conn)):
            raise ProblemError(
                400 if preview else 422, "VALIDATION_FAILED" if preview else code,
                "Invalid mandate", "Hạn mức vượt trần nền tảng hoặc danh sách có mã lý do đỏ.",
            )
        return validated

    def lift_suspension_payload(
        conn: psycopg.Connection, tenant_id: str, vendor_id: str, payload: dict[str, Any], *, lock: bool = False,
    ) -> dict[str, Any]:
        merchant_models.EmptyStepUpPayload.model_validate(payload)
        rows = conn.execute(
            "SELECT suspension_id FROM core.auto_pay_suspensions "
            "WHERE tenant_id = %s AND vendor_id = %s AND lifted_at IS NULL"
            + (" FOR UPDATE" if lock else ""), (tenant_id, vendor_id),
        ).fetchall()
        if not rows:
            raise ProblemError(404, "NOT_FOUND", "Active suspension not found", "Không có tạm ngưng tự chi đang hiệu lực.")
        return {}

    def mandate_data(row: dict[str, Any]) -> dict[str, Any]:
        return Mandate.model_validate({
            **{key: row[key] for key in Mandate.model_fields},
            "created_at": fmt_ts(row["created_at"]),
        }).model_dump(mode="json")

    def suspension_data(row: dict[str, Any]) -> dict[str, Any]:
        data = AutoPaySuspension.model_validate({
            key: row[key] for key in AutoPaySuspension.model_fields
        }).model_dump(mode="json")
        for field in ("suspended_at", "lifted_at"):
            if data[field] is not None:
                data[field] = datetime.fromisoformat(data[field]).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        return data

    @app.get("/m/platform-limits", response_model=merchant_models.PlatformLimits)
    def get_platform_limits(
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> dict[str, Any]:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            return platform_limits(conn)

    @app.get("/m/mandate", response_model=merchant_models.Mandate)
    def get_mandate(
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> dict[str, Any]:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            row = conn.execute(
                "SELECT * FROM core.mandates WHERE tenant_id = %s ORDER BY version DESC LIMIT 1",
                (principal.tenant_id,),
            ).fetchone()
        if row is None:
            raise ProblemError(404, "NOT_FOUND", "Mandate not found", "Chưa có mandate được ký.")
        return mandate_data(row)

    @app.get("/m/mandates", response_model=list[merchant_models.Mandate])
    def list_mandates(
        principal: SessionPrincipal = Depends(require_roles("owner")),
    ) -> list[dict[str, Any]]:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            rows = conn.execute(
                "SELECT * FROM core.mandates WHERE tenant_id = %s ORDER BY version DESC", (principal.tenant_id,),
            ).fetchall()
        return [mandate_data(row) for row in rows]

    @app.post("/m/mandates", status_code=201, response_model=merchant_models.Mandate)
    def sign_mandate(
        body: merchant_models.SignMandateRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: SessionPrincipal = Depends(require_roles("owner")),
    ) -> JSONResponse:
        now = clk.now()
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, body.model_dump_json())
            if existing := _check_idempotency(conn, **idem):
                return JSONResponse(status_code=existing[0], content=existing[1])
            # Serialize version allocation even when the tenant has no signed mandate yet.
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("mandate:" + principal.tenant_id,))
            payload = sign_mandate_payload(conn, body.model_dump(mode="json", exclude={"auth_proof"}))
            expected = action_hash("sign_mandate", principal.tenant_id, sha256_jcs(payload))
            claims = _verify_step_up_proof(verifier, principal, body.auth_proof, expected)
            _consume_step_up_proof(conn, principal, claims["jti"], expected, now)
            latest = conn.execute(
                "SELECT version FROM core.mandates WHERE tenant_id = %s ORDER BY version DESC LIMIT 1",
                (principal.tenant_id,),
            ).fetchone()
            result = {
                **payload, "mandate_id": new_id("man"), "version": latest["version"] + 1 if latest else 1,
                "signed": {"by_user_id": principal.user_id,
                           "method": next(method for method in claims["amr"] if method in ALLOWED_STRONG_AMR),
                           "auth_proof_jti": claims["jti"], "at": fmt_ts(now)},
                "created_at": fmt_ts(now),
            }
            conn.execute(
                """
                INSERT INTO core.mandates (
                    mandate_id, tenant_id, version, mode, limits, auto_pay_vendor_ids,
                    channel_rules, bulk_approvable, auto_pay_window, signed, created_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (result["mandate_id"], principal.tenant_id, result["version"], result["mode"],
                 Jsonb(result["limits"]), result["auto_pay_vendor_ids"], Jsonb(result["channel_rules"]),
                 Jsonb(result["bulk_approvable"]), Jsonb(result["auto_pay_window"]), Jsonb(result["signed"]), now),
            )
            _store_idempotency(conn, **idem, status_code=201, response_body=result, now=now)
        return JSONResponse(status_code=201, content=result)

    @app.get("/m/auto-pay-suspensions", response_model=list[merchant_models.AutoPaySuspension])
    def list_auto_pay_suspensions(
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> list[dict[str, Any]]:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            rows = conn.execute(
                "SELECT * FROM core.auto_pay_suspensions WHERE tenant_id = %s AND lifted_at IS NULL "
                "ORDER BY suspended_at DESC, suspension_id DESC", (principal.tenant_id,),
            ).fetchall()
        return [suspension_data(row) for row in rows]

    @app.post("/m/auto-pay-suspensions/{vendor_id}:lift", response_model=merchant_models.AutoPaySuspension)
    def lift_auto_pay_suspension(
        vendor_id: merchant_models.VendorId,
        body: merchant_models.LiftAutoPaySuspensionRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: SessionPrincipal = Depends(require_roles("owner")),
    ) -> JSONResponse:
        now = clk.now()
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, body.model_dump_json())
            if existing := _check_idempotency(conn, **idem):
                return JSONResponse(status_code=existing[0], content=existing[1])
            payload = lift_suspension_payload(conn, principal.tenant_id, vendor_id, {}, lock=True)
            expected = action_hash("lift_auto_pay_suspension", vendor_id, sha256_jcs(payload))
            claims = _verify_step_up_proof(verifier, principal, body.auth_proof, expected)
            _consume_step_up_proof(conn, principal, claims["jti"], expected, now)
            rows = conn.execute(
                "UPDATE core.auto_pay_suspensions SET lifted_at = %s, lifted_by = %s "
                "WHERE tenant_id = %s AND vendor_id = %s AND lifted_at IS NULL RETURNING *",
                (now, principal.user_id, principal.tenant_id, vendor_id),
            ).fetchall()
            result = suspension_data(max(rows, key=lambda row: (row["suspended_at"], row["suspension_id"])))
            _store_idempotency(conn, **idem, status_code=200, response_body=result, now=now)
        return JSONResponse(status_code=200, content=result)

    @app.post("/m/step-up-previews", response_model=merchant_models.StepUpPreview)
    def create_step_up_preview(
        body: merchant_models.StepUpPreviewRequest,
        principal: SessionPrincipal = Depends(require_roles("owner")),
    ) -> dict[str, str]:
        action = body.action.value
        try:
            with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
                if action == "sign_mandate":
                    if body.resource_id != principal.tenant_id:
                        raise ProblemError(404, "NOT_FOUND", "Tenant not found", "Không tìm thấy tenant.")
                    payload = sign_mandate_payload(conn, body.payload.model_dump(mode="json", exclude_unset=True), preview=True)
                elif action == "lift_auto_pay_suspension":
                    payload = lift_suspension_payload(
                        conn, principal.tenant_id, body.resource_id, body.payload.model_dump(mode="json", exclude_unset=True),
                    )
                else:
                    approval_body = merchant_models.VendorVerificationApprovalPayload.model_validate(
                        body.payload.model_dump(mode="json", exclude_unset=True),
                    )
                    row = get_verification_row(conn, principal.tenant_id, body.resource_id)
                    payload = vendor_verification_approval_payload(row, approval_body.evidence_note)
        except ValidationError as exc:
            raise ProblemError(400, "VALIDATION_FAILED", "Invalid preview payload", "Dữ liệu xem trước không hợp lệ.") from exc
        return {
            "action": action, "resource_id": body.resource_id,
            "action_hash": action_hash(action, body.resource_id, sha256_jcs(payload)),
        }

    # ---- Operational documents (merchant-api.md §7) ----

    def purchase_order_row(
        conn: psycopg.Connection, tenant_id: str, purchase_order_id: str, *, lock: bool = False,
    ) -> dict[str, Any]:
        row = conn.execute(
            "SELECT * FROM core.purchase_orders WHERE tenant_id = %s AND purchase_order_id = %s"
            + (" FOR UPDATE" if lock else ""),
            (tenant_id, purchase_order_id),
        ).fetchone()
        if row is None:
            raise ProblemError(404, "NOT_FOUND", "Purchase order not found", "Không tìm thấy đơn đặt hàng.")
        return row

    @app.get("/m/purchase-orders", response_model=merchant_models.PurchaseOrderPage)
    def list_purchase_orders(
        vendor_id: merchant_models.VendorId | None = Query(default=None),
        store_id: merchant_models.StoreId | None = Query(default=None),
        status: list[Literal["open", "received", "closed", "cancelled"]] | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        cursor: str | None = Query(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant", "store_manager")),
    ) -> dict[str, Any]:
        clauses, params = _document_scope(principal)
        for clause, value in (("vendor_id = %s", vendor_id), ("store_id = %s", store_id), ("status = ANY(%s)", status)):
            if value:
                clauses.append(clause)
                params.append(value)
        offset = int(cursor) if cursor and cursor.isdigit() else 0
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            rows = conn.execute(
                f"""
                SELECT *, {_PO_DISPLAY_COLUMNS} FROM core.purchase_orders WHERE {' AND '.join(clauses)}
                ORDER BY created_at DESC, purchase_order_id DESC LIMIT %s OFFSET %s
                """,
                (*params, limit + 1, offset),
            ).fetchall()
        return {
            "items": [_merchant_purchase_order(row) for row in rows[:limit]],
            "next_cursor": str(offset + limit) if len(rows) > limit else None,
        }

    @app.post("/m/purchase-orders", status_code=201, response_model=merchant_models.PurchaseOrder)
    def create_purchase_order(
        body: merchant_models.CreatePurchaseOrderRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant", "store_manager")),
    ) -> JSONResponse:
        tenant_id = principal.tenant_id
        _require_document_store(principal, body.store_id)
        now = clk.now()
        with database.connect(role="merchant", tenant_id=tenant_id) as conn:
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, body.model_dump_json())
            if existing := _check_idempotency(conn, **idem):
                return JSONResponse(status_code=existing[0], content=existing[1])

            store = conn.execute(
                "SELECT 1 FROM core.stores WHERE tenant_id = %s AND store_id = %s", (tenant_id, body.store_id),
            ).fetchone()
            if store is None:
                raise ProblemError(404, "NOT_FOUND", "Store not found", "Không tìm thấy quán.")
            get_vendor_row(conn, tenant_id, body.vendor_id)
            prices = load_effective_contract_prices(
                conn, tenant_id=tenant_id, vendor_id=body.vendor_id,
                skus=[line.sku for line in body.lines], effective_on=now.astimezone(VN_TZ).date(),
            )
            try:
                lines, total_vnd = price_purchase_order_lines([line.model_dump() for line in body.lines], prices)
                result = merchant_models.PurchaseOrder.model_validate({
                    "purchase_order_id": new_id("po"), "vendor_id": body.vendor_id, "store_id": body.store_id,
                    "lines": lines, "total_vnd": total_vnd, "status": "open",
                    "created_by": principal.user_id, "created_at": fmt_ts(now),
                }).model_dump(mode="json")
            except ValueError as exc:
                detail = (
                    "Đơn giá hoặc tổng tiền nằm ngoài định dạng được hỗ trợ."
                    if isinstance(exc, ValidationError) else str(exc)
                )
                raise ProblemError(400, "VALIDATION_FAILED", "Invalid purchase order lines", detail) from exc

            conn.execute(
                """
                INSERT INTO core.purchase_orders (
                    purchase_order_id, tenant_id, vendor_id, store_id, lines, total_vnd, status, created_by, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, 'open', %s, %s)
                """,
                (
                    result["purchase_order_id"], tenant_id, body.vendor_id, body.store_id,
                    Jsonb(lines), total_vnd, principal.user_id, now,
                ),
            )
            _store_idempotency(conn, **idem, status_code=201, response_body=result, now=now)
        return JSONResponse(status_code=201, content=result)

    @app.get("/m/purchase-orders/{purchase_order_id}", response_model=merchant_models.PurchaseOrderDetail)
    def get_purchase_order(
        purchase_order_id: merchant_models.PurchaseOrderId,
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant", "store_manager")),
    ) -> dict[str, Any]:
        clauses, params = _document_scope(principal)
        clauses.append("purchase_order_id = %s")
        params.append(purchase_order_id)
        where = " AND ".join(clauses)
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            po = conn.execute(
                f"SELECT *, {_PO_DISPLAY_COLUMNS} FROM core.purchase_orders WHERE {where}", params,
            ).fetchone()
            if po is None:
                raise ProblemError(404, "NOT_FOUND", "Purchase order not found", "Không tìm thấy đơn đặt hàng.")
            receipts = conn.execute(
                f"SELECT * FROM core.goods_receipts WHERE {where} ORDER BY confirmed_at DESC, goods_receipt_id DESC",
                params,
            ).fetchall()
            invoices = conn.execute(
                f"""
                SELECT i.*, (SELECT v.name FROM core.vendors v
                    WHERE v.tenant_id = i.tenant_id AND v.vendor_id = i.vendor_id) AS vendor_name_reg
                FROM core.invoices i WHERE {where}
                ORDER BY updated_at DESC, invoice_id DESC
                """,
                params,
            ).fetchall()
        return {
            **_merchant_purchase_order(po),
            "goods_receipts": [_document_data(row, "confirmed_at") for row in receipts],
            "invoices": [build_invoice_summary(row, vendor_name=row["vendor_name_reg"]) for row in invoices],
        }

    @app.post("/m/purchase-orders/{purchase_order_id}:cancel", response_model=merchant_models.PurchaseOrder)
    def cancel_purchase_order(
        purchase_order_id: merchant_models.PurchaseOrderId,
        body: merchant_models.CancelPurchaseOrderRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> JSONResponse:
        tenant_id = principal.tenant_id
        now = clk.now()
        with database.connect(role="merchant", tenant_id=tenant_id) as conn:
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, body.model_dump_json())
            if existing := _check_idempotency(conn, **idem):
                return JSONResponse(status_code=existing[0], content=existing[1])
            po = purchase_order_row(conn, tenant_id, purchase_order_id, lock=True)
            if po["status"] != "open" or conn.execute(
                "SELECT 1 FROM core.goods_receipts WHERE tenant_id = %s AND purchase_order_id = %s LIMIT 1",
                (tenant_id, purchase_order_id),
            ).fetchone() is not None:
                raise _invalid_order_state(po["status"])

            conn.execute(
                "UPDATE core.purchase_orders SET status = 'cancelled' WHERE tenant_id = %s AND purchase_order_id = %s",
                (tenant_id, purchase_order_id),
            )
            conn.execute(
                """
                INSERT INTO core.audit_events
                    (audit_id, tenant_id, actor_type, actor_id, action, resource_type, resource_id, data, created_at)
                VALUES (%s, %s, 'user', %s, 'purchase_order.cancelled', 'purchase_order', %s, %s, %s)
                """,
                (new_id("aud"), tenant_id, principal.user_id, purchase_order_id, Jsonb(body.model_dump()), now),
            )
            # A held escrow on this PO is refunded by core-worker (ORDER_CANCELLED) on its next tick.
            result = _document_data({**po, "status": "cancelled"}, "created_at")
            _store_idempotency(conn, **idem, status_code=200, response_body=result, now=now)
        return JSONResponse(content=result)

    # ---- Escrow (merchant-api.md §8) ----

    def escrow_inputs(
        conn: psycopg.Connection, tenant_id: str, purchase_order_id: str, vendor_account_id: str, amount_vnd: int,
    ) -> dict[str, Any]:
        po = purchase_order_row(conn, tenant_id, purchase_order_id)
        account = conn.execute(
            "SELECT status FROM core.vendor_accounts WHERE tenant_id = %s AND vendor_account_id = %s AND vendor_id = %s",
            (tenant_id, vendor_account_id, po["vendor_id"]),
        ).fetchone()
        problems = []
        if not 0 < amount_vnd <= int(po["total_vnd"]):
            problems.append(("amount_vnd", "out_of_range"))
        if account is None or account["status"] not in {"verified", "escrow_only"}:
            problems.append(("vendor_account_id", "not_allowed"))
        if problems:
            raise ProblemError(
                400, "VALIDATION_FAILED", "Invalid escrow request",
                "Số tiền cọc phải dương và không vượt tổng PO; tài khoản phải thuộc NCC của PO và ở trạng thái verified hoặc escrow_only.",
                errors=[{"field": field, "code": code} for field, code in problems],
            )
        return po

    def evaluate_escrow_for_preview(
        tenant_id: str, purchase_order_id: str, vendor_account_id: str, amount_vnd: int,
    ) -> tuple[Any, str]:
        try:
            ev = gate_adapter.evaluate_escrow(
                purchase_order_id=purchase_order_id, vendor_account_id=vendor_account_id,
                amount_vnd=amount_vnd, tenant_id=tenant_id,
            )
        except UpstreamToolError as exc:
            raise ProblemError(
                503, "UPSTREAM_UNAVAILABLE", "Payment Gate unavailable",
                f"Không kết nối được cổng thanh toán PayMatch: {exc.detail}",
            ) from exc
        return ev, action_hash("create_escrow", purchase_order_id, payload_hash_approval(ev.intent_hash, None))

    @app.get(
        "/m/purchase-orders/{purchase_order_id}/escrow-preview", response_model=merchant_models.EscrowPreview,
    )
    def get_escrow_preview(
        purchase_order_id: merchant_models.PurchaseOrderId,
        vendor_account_id: str = Query(pattern=r"^vac_[0-9A-HJKMNP-TV-Z]{26}$"),
        amount_vnd: int = Query(),
        principal: SessionPrincipal = Depends(require_roles("owner")),
    ) -> dict[str, Any]:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            escrow_inputs(conn, principal.tenant_id, purchase_order_id, vendor_account_id, amount_vnd)
        ev, ah = evaluate_escrow_for_preview(principal.tenant_id, purchase_order_id, vendor_account_id, amount_vnd)
        expires_at = sec_clk.now() + timedelta(seconds=cfg.approval_preview_ttl_seconds)
        return {
            "intent_hash": ev.intent_hash, "action_hash": ah, "gate_decision": ev.decision,
            "gate_reasons": ev.reasons, "expires_at": fmt_ts(expires_at),
        }

    def insert_escrow_approval(
        conn: psycopg.Connection, principal: SessionPrincipal, body: merchant_models.CreateEscrowRequest,
        ev: Any, proof_jti: str, now: datetime, trace_id: str | None,
    ) -> str:
        if body.source_invoice_id and conn.execute(
            "SELECT 1 FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s AND status = 'blocked'",
            (principal.tenant_id, body.source_invoice_id),
        ).fetchone() is None:
            raise ProblemError(
                409, "INVALID_STATE", "Source invoice not blocked", "Hóa đơn dẫn tới cọc phải đang ở trạng thái blocked.",
            )
        mandate = _require_payment_mandate(conn, tenant_id=principal.tenant_id, status="blocked")
        approval_id = new_id("apv")
        conn.execute(
            """
            INSERT INTO core.approvals (
                approval_id, tenant_id, purchase_order_id, source_invoice_id, status, amount_vnd, payee_account_id,
                channel, intent_hash, approver_user_id, method, mandate_version, auth_proof_jti, created_at
            )
            VALUES (%s, %s, %s, %s, 'active', %s, %s, 'escrow', %s, %s, 'single', %s, %s, %s)
            """,
            (
                approval_id, principal.tenant_id, body.purchase_order_id, body.source_invoice_id, body.amount_vnd,
                body.vendor_account_id, ev.intent_hash, principal.user_id, mandate["version"], proof_jti, now,
            ),
        )
        conn.execute(
            """
            INSERT INTO core.outbox (event_id, type, schema_version, occurred_at, tenant_id, trace_id, data)
            VALUES (%s, 'approval.created', 1, %s, %s, %s, %s)
            """,
            (
                new_id("evt"), now, principal.tenant_id, trace_id,
                Jsonb({
                    "approval_id": approval_id, "invoice_id": None, "purchase_order_id": body.purchase_order_id,
                    "method": "single", "reason": None,
                }),
            ),
        )
        return approval_id

    @app.post("/m/escrows", status_code=201, response_model=merchant_models.Escrow)
    def create_escrow(
        body: merchant_models.CreateEscrowRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        traceparent: str | None = Header(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner")),
    ) -> JSONResponse:
        tenant_id = principal.tenant_id
        now = clk.now()
        # Gate reads the approval from the DB, so it must be committed before Gate is called.
        with database.connect(role="merchant", tenant_id=tenant_id) as conn:
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, body.model_dump_json())
            if existing := _check_idempotency(conn, **idem):
                return JSONResponse(status_code=existing[0], content=existing[1])
            po = escrow_inputs(conn, tenant_id, body.purchase_order_id, body.vendor_account_id, body.amount_vnd)
            ev, expected_ah = evaluate_escrow_for_preview(
                tenant_id, body.purchase_order_id, body.vendor_account_id, body.amount_vnd,
            )
            if ev.decision == "DENY":
                raise ProblemError(
                    422, "GATE_DENIED", "Payment Gate denied escrow", "Cổng thanh toán PayMatch từ chối tạo cọc này.",
                    gate_reasons=ev.reasons,
                )
            claims = _verify_step_up_proof(verifier, principal, body.auth_proof, expected_ah)
            _consume_step_up_proof(conn, principal, claims["jti"], expected_ah, now)
            approval_id = insert_escrow_approval(
                conn, principal, body, ev, claims["jti"], now, _extract_trace_id(traceparent),
            )

        try:
            escrow = gate_adapter.create_escrow(
                approval_id=approval_id, expires_on=body.expires_on.isoformat(), tenant_id=tenant_id,
            )
        except UpstreamToolError as exc:
            # shortcut: an ambiguous Gate timeout can leave an escrow without a link; add reconciliation by approval_id.
            raise ProblemError(
                503, "UPSTREAM_UNAVAILABLE", "Payment Gate unavailable", f"Không kết nối được cổng thanh toán PayMatch: {exc.detail}",
            ) from exc
        with database.connect(role="merchant", tenant_id=tenant_id) as conn:
            if "escrow_id" not in escrow:
                conn.execute(
                    "UPDATE core.approvals SET status = 'superseded', superseded_at = %s WHERE approval_id = %s",
                    (now, approval_id),
                )
                conn.commit()
                raise ProblemError(
                    422, "GATE_DENIED", "Payment Gate denied escrow", "Cổng thanh toán PayMatch từ chối tạo cọc này.",
                    gate_reasons=escrow.get("gate_reasons", []),
                )
            conn.execute(
                """
                INSERT INTO core.escrow_links (
                    escrow_id, tenant_id, purchase_order_id, vendor_id, approval_id, status, expires_on, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (escrow_id) DO NOTHING
                """,
                (
                    escrow["escrow_id"], tenant_id, body.purchase_order_id, po["vendor_id"], approval_id,
                    escrow["status"], body.expires_on, now,
                ),
            )
            _store_idempotency(conn, **idem, status_code=201, response_body=escrow, now=now)
        return JSONResponse(status_code=201, content=escrow)

    def gate_escrow(escrow_id: str) -> dict[str, Any] | None:
        try:
            return gate_adapter.get_escrow(escrow_id=escrow_id)
        except UpstreamToolError as exc:
            raise ProblemError(
                503, "UPSTREAM_UNAVAILABLE", "Payment Gate unavailable", f"Không kết nối được cổng thanh toán PayMatch: {exc.detail}",
            ) from exc

    @app.get("/m/escrows", response_model=merchant_models.EscrowPage)
    def list_escrows(
        status: Literal["pending", "held", "released", "refunded", "failed"] | None = Query(default=None),
        vendor_id: merchant_models.VendorId | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        cursor: str | None = Query(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> dict[str, Any]:
        offset = int(cursor) if cursor and cursor.isdigit() else 0
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            links = conn.execute(
                """
                SELECT escrow_id FROM core.escrow_links
                WHERE tenant_id = %s AND (%s::text IS NULL OR status = %s) AND (%s::text IS NULL OR vendor_id = %s)
                ORDER BY created_at DESC, escrow_id DESC LIMIT %s OFFSET %s
                """,
                (principal.tenant_id, status, status, vendor_id, vendor_id, limit + 1, offset),
            ).fetchall()
        # shortcut: one Gate read per escrow; fine at demo volume, mirror Gate's fields into core if lists grow.
        items = [gate_escrow(row["escrow_id"]) for row in links[:limit]]
        return {
            "items": [item for item in items if item is not None],
            "next_cursor": str(offset + limit) if len(links) > limit else None,
        }

    @app.get("/m/escrows/{escrow_id}", response_model=merchant_models.Escrow)
    def get_escrow(
        escrow_id: str = Path(pattern=r"^esc_[0-9A-HJKMNP-TV-Z]{26}$"),
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> dict[str, Any]:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            link = conn.execute(
                "SELECT 1 FROM core.escrow_links WHERE tenant_id = %s AND escrow_id = %s",
                (principal.tenant_id, escrow_id),
            ).fetchone()
        escrow = gate_escrow(escrow_id) if link else None
        if escrow is None:
            raise ProblemError(404, "NOT_FOUND", "Escrow not found", "Không tìm thấy khoản cọc.")
        return escrow

    @app.get("/m/goods-receipts", response_model=merchant_models.GoodsReceiptPage)
    def list_goods_receipts(
        purchase_order_id: merchant_models.PurchaseOrderId | None = Query(default=None),
        store_id: merchant_models.StoreId | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        cursor: str | None = Query(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant", "store_manager")),
    ) -> dict[str, Any]:
        clauses, params = _document_scope(principal)
        for clause, value in (("purchase_order_id = %s", purchase_order_id), ("store_id = %s", store_id)):
            if value:
                clauses.append(clause)
                params.append(value)
        offset = int(cursor) if cursor and cursor.isdigit() else 0
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM core.goods_receipts WHERE {' AND '.join(clauses)}
                ORDER BY confirmed_at DESC, goods_receipt_id DESC LIMIT %s OFFSET %s
                """,
                (*params, limit + 1, offset),
            ).fetchall()
        return {
            "items": [_document_data(row, "confirmed_at") for row in rows[:limit]],
            "next_cursor": str(offset + limit) if len(rows) > limit else None,
        }

    @app.post("/m/goods-receipts", status_code=201, response_model=merchant_models.GoodsReceipt)
    def create_goods_receipt(
        body: merchant_models.CreateGoodsReceiptRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        traceparent: str | None = Header(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner", "store_manager")),
    ) -> JSONResponse:
        tenant_id = principal.tenant_id
        _require_document_store(principal, body.store_id)
        now = clk.now()
        with database.connect(role="merchant", tenant_id=tenant_id) as conn:
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, body.model_dump_json())
            po = purchase_order_row(conn, tenant_id, body.purchase_order_id, lock=True)
            _require_document_store(principal, po["store_id"])
            if existing := _check_idempotency(conn, **idem):
                return JSONResponse(status_code=existing[0], content=existing[1])
            if body.store_id != po["store_id"]:
                raise ProblemError(400, "VALIDATION_FAILED", "Store mismatch", "Phiếu nhập phải cùng quán với đơn đặt hàng.")
            if po["status"] != "open":
                raise _invalid_order_state(po["status"])
            ordered_skus = {line["sku"] for line in po["lines"]}
            lines = [line.model_dump() for line in body.lines]
            if any(line.sku not in ordered_skus or Decimal(line.quantity_received) <= 0 for line in body.lines):
                raise ProblemError(
                    400, "VALIDATION_FAILED", "Invalid goods receipt lines",
                    "SKU phải thuộc đơn đặt hàng và số lượng thực nhận phải dương.",
                )

            receipt_id = new_id("grn")
            conn.execute(
                """
                INSERT INTO core.goods_receipts (
                    goods_receipt_id, tenant_id, purchase_order_id, store_id, lines, confirmed_by, confirmed_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (receipt_id, tenant_id, body.purchase_order_id, body.store_id, Jsonb(lines), principal.user_id, now),
            )
            conn.execute(
                "UPDATE core.purchase_orders SET status = 'received' WHERE tenant_id = %s AND purchase_order_id = %s",
                (tenant_id, body.purchase_order_id),
            )
            conn.execute(
                """
                INSERT INTO core.outbox (event_id, type, schema_version, occurred_at, tenant_id, trace_id, data)
                VALUES (%s, 'goods_receipt.confirmed', 1, %s, %s, %s, %s)
                """,
                (
                    new_id("evt"), now, tenant_id, _extract_trace_id(traceparent),
                    Jsonb({"goods_receipt_id": receipt_id, "purchase_order_id": body.purchase_order_id}),
                ),
            )
            result = {
                "goods_receipt_id": receipt_id, "purchase_order_id": body.purchase_order_id, "store_id": body.store_id,
                "lines": lines, "confirmed_by": principal.user_id, "confirmed_at": fmt_ts(now),
            }
            _store_idempotency(conn, **idem, status_code=201, response_body=result, now=now)
        return JSONResponse(status_code=201, content=result)

    @app.get("/m/invoices")
    def list_invoices(
        status: list[str] | None = Query(default=None),
        severity: list[str] | None = Query(default=None),
        vendor_id: str | None = Query(default=None),
        store_id: str | None = Query(default=None),
        reason_code: list[str] | None = Query(default=None),
        invoice_type: list[str] | None = Query(default=None),
        issued_from: date | None = Query(default=None),
        issued_to: date | None = Query(default=None),
        q: str | None = Query(default=None, max_length=64),
        source_ref: str | None = Query(default=None, max_length=64),
        limit: int = Query(default=50, ge=1, le=200),
        cursor: str | None = Query(default=None),
        principal: SessionPrincipal = Depends(require_principal),
    ) -> dict[str, Any]:
        clauses = ["i.tenant_id = %s"]
        params: list[Any] = [principal.tenant_id]

        # Store manager scoping (merchant-api.md §0)
        if principal.role == "store_manager":
            clauses.append("i.store_id IS NOT NULL AND i.store_id = ANY(%s)")
            params.append(list(principal.store_ids))

        if status:
            clauses.append("i.status = ANY(%s)")
            params.append(status)
        if severity:
            clauses.append("i.severity = ANY(%s)")
            params.append(severity)
        if vendor_id:
            clauses.append("i.vendor_id = %s")
            params.append(vendor_id)
        if store_id:
            clauses.append("i.store_id = %s")
            params.append(store_id)
        if reason_code:
            clauses.append("i.reason_codes && %s::text[]")
            params.append(reason_code)
        if invoice_type:
            clauses.append("i.invoice_type = ANY(%s)")
            params.append(invoice_type)
        if issued_from:
            clauses.append("i.issued_on >= %s")
            params.append(issued_from)
        if issued_to:
            clauses.append("i.issued_on <= %s")
            params.append(issued_to)
        if q:
            clauses.append("(i.symbol ILIKE %s OR i.number ILIKE %s)")
            like = f"%{q}%"
            params.extend([like, like])
        if source_ref:
            # Email ingest records the sim message id. Bill-pay ingest names the document after the bill id;
            # that name is trusted only for source = 'bill_pay' (an upload can carry any file name).
            clauses.append(
                "(EXISTS (SELECT 1 FROM core.invoice_messages m WHERE m.tenant_id = i.tenant_id"
                " AND m.invoice_id = i.invoice_id AND m.external_message_id = %s)"
                " OR (i.source = 'bill_pay' AND d.filename = %s))"
            )
            params.extend([source_ref, f"{source_ref}.xml"])

        offset = int(cursor) if (cursor and cursor.isdigit()) else 0
        params.extend([limit + 1, offset])

        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            rows = conn.execute(
                f"""
                SELECT i.*, v.name AS vendor_name_reg, d.filename AS original_filename, d.received_at
                FROM core.invoices i
                LEFT JOIN core.vendors v ON v.vendor_id = i.vendor_id
                LEFT JOIN core.invoice_documents d ON d.document_id = i.document_id AND d.tenant_id = i.tenant_id
                WHERE {' AND '.join(clauses)}
                ORDER BY i.updated_at DESC, i.invoice_id DESC
                LIMIT %s OFFSET %s
                """,
                params,
            ).fetchall()

        has_more = len(rows) > limit
        page_rows = rows[:limit]
        return {
            "items": [build_invoice_summary(r, vendor_name=r.get("vendor_name_reg")) for r in page_rows],
            "next_cursor": str(offset + limit) if has_more else None,
        }

    @app.post("/m/invoices:upload")
    async def upload_invoice(
        request: Request,
        file: UploadFile = File(...),
        message_text: str | None = Form(default=None, max_length=4000),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        traceparent: str | None = Header(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> JSONResponse:
        # I10: stream upload in chunks and abort as soon as configured byte limit is exceeded
        buf = bytearray()
        while True:
            chunk = await file.read(65536)
            if not chunk:
                break
            buf.extend(chunk)
            if len(buf) > cfg.max_invoice_bytes:
                raise ProblemError(
                    413,
                    "PAYLOAD_TOO_LARGE",
                    "Uploaded file exceeds maximum size",
                    f"Kích thước tệp tải lên vượt quá giới hạn cho phép ({cfg.max_invoice_bytes} bytes).",
                )
        raw_bytes = bytes(buf)
        req_hash = _hash_request(raw_bytes + (message_text or "").encode("utf-8"))
        now = clk.now()

        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            cached = _check_idempotency(
                conn,
                tenant_id=principal.tenant_id,
                method="POST",
                path=request.url.path,
                key=idempotency_key,
                request_hash=req_hash,
            )
            if cached is not None:
                code, body = cached
                return JSONResponse(status_code=code, content=body)

            res = ingest_invoice(
                conn,
                IngestCommand(
                    tenant_id=principal.tenant_id,
                    raw_bytes=raw_bytes,
                    filename=file.filename or "upload.xml",
                    content_type=file.content_type or "application/xml",
                    source="upload",
                    message_text=message_text,
                    trace_id=_extract_trace_id(traceparent),
                ),
                clock=clk,
                max_invoice_bytes=cfg.max_invoice_bytes,
                max_xml_elements=cfg.max_xml_elements,
                default_due_days=cfg.default_due_days,
            )
            status_code = 200 if res.already_existed else 202
            resp_body = {
                "invoice_id": res.invoice_id,
                "job_id": res.job_id,
                "status": res.status,
            }
            with conn.transaction():
                _store_idempotency(
                    conn,
                    tenant_id=principal.tenant_id,
                    method="POST",
                    path=request.url.path,
                    key=idempotency_key or "",
                    request_hash=req_hash,
                    status_code=status_code,
                    response_body=resp_body,
                    now=now,
                )
        return JSONResponse(status_code=status_code, content=resp_body)

    @app.get("/m/invoices/{invoice_id}")
    def get_invoice(
        invoice_id: str,
        response: Response,
        principal: SessionPrincipal = Depends(require_principal),
    ) -> dict[str, Any]:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            inv = conn.execute(
                "SELECT * FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s",
                (principal.tenant_id, invoice_id),
            ).fetchone()
            if inv is None:
                raise ProblemError(404, "NOT_FOUND", "Invoice not found", "Không tìm thấy hóa đơn.")
            if principal.role == "store_manager" and (
                inv["store_id"] is None or inv["store_id"] not in principal.store_ids
            ):
                raise ProblemError(404, "NOT_FOUND", "Invoice not found", "Không tìm thấy hóa đơn.")
            m = conn.execute(
                "SELECT mode FROM core.mandates WHERE tenant_id = %s ORDER BY version DESC LIMIT 1",
                (principal.tenant_id,),
            ).fetchone()
            # As in the worker, Gate timestamps take precedence over local cache order. A settled intent wins over a
            # newer denied or failed one, so the receipt names the payment that actually moved money.
            links = conn.execute(
                """
                SELECT payment_intent_id FROM core.payment_intent_links
                WHERE tenant_id = %s AND invoice_id = %s
                ORDER BY gate_created_at DESC NULLS LAST, created_at DESC
                LIMIT %s
                """,
                # Only a paid invoice looks past the newest intent; otherwise the newest one is the current payment.
                (principal.tenant_id, invoice_id, 10 if inv["status"] == "paid" else 1),
            ).fetchall()
            payment = None
            for link in links:
                intent_id = link["payment_intent_id"]
                try:
                    intent = gate_adapter.get_intent(payment_intent_id=intent_id)
                except UpstreamToolError as exc:
                    logger.warning("Gate intent %s unavailable for invoice %s: %s", intent_id, invoice_id, exc.code)
                    break
                if intent is None:
                    logger.warning("Gate intent %s missing for invoice %s", intent_id, invoice_id)
                    continue
                current = {
                    "payment_intent_id": intent["payment_intent_id"],
                    "status": intent["status"],
                    "channel": intent["channel"],
                    "settled_at": intent["settled_at"],
                }
                payment = payment or current
                if intent["status"] == "settled":
                    payment = current
                    break
            full = build_full_invoice(
                conn, inv, role=principal.role, mandate_mode=m["mode"] if m else None, payment=payment,
                include_upload_metadata=True
            )
        response.headers["ETag"] = full["etag"]
        return full

    @app.get("/m/invoices/{invoice_id}/trace")
    def get_invoice_trace(
        invoice_id: str,
        principal: SessionPrincipal = Depends(require_principal),
    ) -> dict[str, Any]:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            invoice = conn.execute(
                "SELECT * FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s",
                (principal.tenant_id, invoice_id),
            ).fetchone()
            if invoice is None or (principal.role == "store_manager" and (
                invoice["store_id"] is None or invoice["store_id"] not in principal.store_ids
            )):
                raise ProblemError(404, "NOT_FOUND", "Invoice not found", "Không tìm thấy hóa đơn.")
            return invoice_trace(conn, tenant_id=principal.tenant_id, invoice=invoice, gate=gate_adapter)

    @app.get("/m/invoices/{invoice_id}/document")
    def get_invoice_document(
        invoice_id: str,
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> Response:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            doc = conn.execute(
                "SELECT d.raw_bytes, d.content_type FROM core.invoice_documents d JOIN core.invoices i "
                "ON i.document_id = d.document_id AND i.tenant_id = d.tenant_id "
                "WHERE i.tenant_id = %s AND i.invoice_id = %s",
                (principal.tenant_id, invoice_id),
            ).fetchone()
        if doc is None:
            raise ProblemError(404, "NOT_FOUND", "Document not found", "Không tìm thấy chứng từ gốc.")
        raw = bytes(doc["raw_bytes"])
        return Response(content=raw, media_type=doc["content_type"], headers={
            "Digest": "sha-256=" + base64.b64encode(hashlib.sha256(raw).digest()).decode("ascii"),
            "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store",
            "Content-Security-Policy": "sandbox; default-src 'none'",
        })

    @app.post("/m/invoices/{invoice_id}:link-purchase-order")
    def link_invoice_purchase_order(
        invoice_id: str,
        body: merchant_models.LinkInvoicePurchaseOrderRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: SessionPrincipal = Depends(require_roles("owner")),
    ) -> JSONResponse:
        """F7: the owner ties a delivery invoice to the vendor's escrow-held purchase order when ingest could not."""
        tenant = principal.tenant_id
        with database.connect(role="merchant", tenant_id=tenant) as conn, conn.transaction():
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, body.model_dump_json())
            if cached := _check_idempotency(conn, **idem):
                return JSONResponse(content=cached[1], headers={"ETag": cached[1]["etag"]})
            inv = conn.execute(
                "SELECT * FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s FOR UPDATE", (tenant, invoice_id),
            ).fetchone()
            if inv is None:
                raise ProblemError(404, "NOT_FOUND", "Invoice not found", "Không tìm thấy hóa đơn.")
            source_escrow_held = inv["status"] == "escrow_held"
            editable = _escrow_link_editable(conn, inv)
            if source_escrow_held:
                editable = conn.execute(
                    "SELECT 1 FROM core.approvals WHERE tenant_id = %s AND invoice_id = %s AND status = 'active' LIMIT 1",
                    (tenant, invoice_id),
                ).fetchone() is None
            if inv.get("purchase_order_id") or not editable:
                raise ProblemError(409, "INVALID_STATE", "Invoice cannot be linked",
                                   "Hóa đơn đã gắn đơn đặt hàng, đã được duyệt hoặc không còn ở trạng thái gắn được.", current_status=inv["status"])
            escrows = conn.execute(
                "SELECT p.store_id, a.amount_vnd, a.source_invoice_id FROM core.purchase_orders p "
                "JOIN core.escrow_links l ON l.tenant_id = p.tenant_id AND l.purchase_order_id = p.purchase_order_id "
                "JOIN core.approvals a ON a.tenant_id = l.tenant_id AND a.approval_id = l.approval_id "
                "WHERE p.tenant_id = %s AND p.purchase_order_id = %s AND p.status = 'open' AND p.vendor_id = %s AND l.status = 'held'",
                (tenant, body.purchase_order_id, inv.get("vendor_id")),
            ).fetchall()
            def not_eligible(detail: str) -> ProblemError:
                return ProblemError(400, "VALIDATION_FAILED", "Purchase order not eligible", detail,
                                    errors=[{"field": "purchase_order_id", "code": "not_eligible"}])
            if len(escrows) != 1:
                raise not_eligible("Chỉ gắn được đơn đặt hàng đang mở, cùng người bán và đang giữ đúng một khoản cọc.")
            escrow = escrows[0]
            if source_escrow_held and escrow["source_invoice_id"] != invoice_id:
                raise ProblemError(
                    409, "INVALID_STATE", "Invoice is not the escrow source",
                    "Chỉ gắn khoản cọc được tạo từ chính hóa đơn này.", current_status=inv["status"],
                )
            if inv.get("store_id") and escrow["store_id"] != inv["store_id"]:
                raise not_eligible("Đơn đặt hàng này thuộc quán khác với hóa đơn.")
            if inv.get("total_vnd") != escrow["amount_vnd"]:
                diff = (inv.get("total_vnd") or 0) - escrow["amount_vnd"]
                raise not_eligible(f"Tổng hóa đơn lệch số tiền đang giữ cọc {diff:+,} đ; cổng thanh toán chỉ giải ngân khi hai số bằng nhau.".replace(",", "."))
            now = clk.now()
            updated = conn.execute(
                "UPDATE core.invoices SET purchase_order_id = %s, version = version + 1, updated_at = %s "
                "WHERE tenant_id = %s AND invoice_id = %s RETURNING *",
                (body.purchase_order_id, now, tenant, invoice_id),
            ).fetchone()
            conn.execute(
                "INSERT INTO core.audit_events "
                "(audit_id, tenant_id, actor_type, actor_id, action, resource_type, resource_id, data, created_at) "
                "VALUES (%s, %s, 'user', %s, 'invoice.purchase_order_linked', 'invoice', %s, %s, %s)",
                (new_id("aud"), tenant, principal.user_id, invoice_id, Jsonb({"purchase_order_id": body.purchase_order_id}), now),
            )
            full = build_full_invoice(conn, updated, role=principal.role, include_upload_metadata=True)
            _store_idempotency(conn, **idem, status_code=200, response_body=full, now=now)
        return JSONResponse(content=full, headers={"ETag": full["etag"]})

    @app.post("/m/invoices/{invoice_id}:unlink-purchase-order")
    def unlink_invoice_purchase_order(
        invoice_id: str,
        body: merchant_models.EmptyInvoiceActionRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: SessionPrincipal = Depends(require_roles("owner")),
    ) -> JSONResponse:
        """F7: undo a wrong link before approval so the owner can pick the right order."""
        tenant = principal.tenant_id
        with database.connect(role="merchant", tenant_id=tenant) as conn, conn.transaction():
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, body.model_dump_json())
            if cached := _check_idempotency(conn, **idem):
                return JSONResponse(content=cached[1], headers={"ETag": cached[1]["etag"]})
            inv = conn.execute(
                "SELECT * FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s FOR UPDATE", (tenant, invoice_id),
            ).fetchone()
            if inv is None:
                raise ProblemError(404, "NOT_FOUND", "Invoice not found", "Không tìm thấy hóa đơn.")
            if not inv.get("purchase_order_id") or not _escrow_link_editable(conn, inv):
                raise ProblemError(409, "INVALID_STATE", "Invoice cannot be unlinked",
                                   "Hóa đơn chưa gắn đơn đặt hàng, đã được duyệt hoặc không còn ở trạng thái gỡ được.", current_status=inv["status"])
            now = clk.now()
            updated = conn.execute(
                "UPDATE core.invoices SET purchase_order_id = NULL, version = version + 1, updated_at = %s "
                "WHERE tenant_id = %s AND invoice_id = %s RETURNING *",
                (now, tenant, invoice_id),
            ).fetchone()
            conn.execute(
                "INSERT INTO core.audit_events "
                "(audit_id, tenant_id, actor_type, actor_id, action, resource_type, resource_id, data, created_at) "
                "VALUES (%s, %s, 'user', %s, 'invoice.purchase_order_unlinked', 'invoice', %s, %s, %s)",
                (new_id("aud"), tenant, principal.user_id, invoice_id, Jsonb({"purchase_order_id": inv["purchase_order_id"]}), now),
            )
            full = build_full_invoice(conn, updated, role=principal.role, include_upload_metadata=True)
            _store_idempotency(conn, **idem, status_code=200, response_body=full, now=now)
        return JSONResponse(content=full, headers={"ETag": full["etag"]})

    @app.patch("/m/invoices/{invoice_id}/manual-fields")
    def update_invoice_manual_fields(
        invoice_id: str,
        body: ManualInvoiceFields,
        request: Request,
        if_match: str | None = Header(default=None, alias="If-Match"),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        traceparent: str | None = Header(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> JSONResponse:
        tenant = principal.tenant_id
        with database.connect(role="merchant", tenant_id=tenant) as conn:
            # Use the same lock as upload so concurrent manual/upload duplicates serialize.
            seller, symbol, number = body.seller_tax_id.strip(), re.sub(r"\s+", "", body.symbol).upper(), body.number
            norm = str(int(number))
            lock = f"paymatch:ingest:key:{tenant}|{seller}|{symbol}|{norm}"
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (lock,))
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key,
                                                json.dumps([principal.user_id, body.model_dump(mode="json")], sort_keys=True))
            idem["method"] = "PATCH"
            if cached := _check_idempotency(conn, **idem):
                return JSONResponse(content=cached[1], headers={"ETag": cached[1]["etag"]})
            inv = conn.execute(
                "SELECT * FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s FOR UPDATE",
                (tenant, invoice_id),
            ).fetchone()
            if inv is None:
                raise ProblemError(404, "NOT_FOUND", "Invoice not found", "Không tìm thấy hóa đơn.")
            if if_match != f'"{invoice_id}:v{inv["version"]}"':
                raise ProblemError(412, "PRECONDITION_FAILED", "Invoice changed", "Hóa đơn đã thay đổi. Vui lòng tải lại trước khi lưu.")
            active_job = conn.execute(
                "SELECT job_id FROM core.jobs WHERE tenant_id = %s AND invoice_id = %s "
                "AND status IN ('queued', 'running') LIMIT 1", (tenant, invoice_id),
            ).fetchone()
            if "NON_XML_SOURCE" not in inv["reason_codes"] or inv["status"] not in {
                "new", "investigating", "pending_approval", "blocked", "approved", "scheduled", "payment_failed",
            } or active_job:
                raise ProblemError(409, "INVALID_STATE", "Manual entry unavailable",
                                   "Chỉ nhập số liệu cho hóa đơn ảnh hoặc PDF chưa chi và đã hoàn tất lần kiểm tra trước.")
            duplicate = conn.execute(
                "SELECT invoice_id FROM core.invoices WHERE tenant_id = %s AND seller_tax_id = %s "
                "AND symbol = %s AND number_norm = %s AND invoice_id <> %s LIMIT 1",
                (tenant, seller, symbol, norm, invoice_id),
            ).fetchone()
            if duplicate:
                raise ProblemError(409, "DUPLICATE_INVOICE", "Duplicate invoice", "Số hóa đơn của người bán đã tồn tại.",
                                   existing_invoice_id=duplicate["invoice_id"])
            try:
                subtotal = TypeAdapter(SignedMoneyVnd).validate_python(body.total_vnd - body.vat_total_vnd)
            except ValidationError as exc:
                raise ProblemError(400, "VALIDATION_FAILED", "Invalid subtotal",
                                   "Tiền hàng sau khi trừ thuế vượt phạm vi số tiền được hỗ trợ.") from exc
            vendor = conn.execute(
                "SELECT vendor_id FROM core.vendors WHERE tenant_id = %s AND tax_id = %s LIMIT 1",
                (tenant, seller),
            ).fetchone()
            # Preserve the full previous entry before replacing the current line set.
            before = conn.execute(
                "SELECT to_jsonb(i) AS invoice, "
                "COALESCE((SELECT jsonb_agg(to_jsonb(l) ORDER BY l.position, l.line_id) "
                "FROM core.invoice_lines l WHERE l.tenant_id = i.tenant_id AND l.invoice_id = i.invoice_id), "
                "'[]'::jsonb) AS lines FROM core.invoices i WHERE i.tenant_id = %s AND i.invoice_id = %s",
                (tenant, invoice_id),
            ).fetchone()
            now = clk.now()
            updated = conn.execute(
                "UPDATE core.invoices SET vendor_id = %s, seller_tax_id = %s, symbol = %s, number = %s, number_norm = %s, "
                "issued_on = %s, total_vnd = %s, vat_total_vnd = %s, subtotal_vnd = %s, manual_fields = %s, "
                "updated_at = %s, status = 'investigating', scheduled_for = NULL, version = version + 1 "
                "WHERE tenant_id = %s AND invoice_id = %s RETURNING *",
                (vendor["vendor_id"] if vendor else None, seller, symbol, number, norm, body.issued_on, body.total_vnd, body.vat_total_vnd,
                 subtotal,
                 Jsonb({"entered_by": principal.user_id, "entered_at": fmt_ts(now)}), now, tenant, invoice_id),
            ).fetchone()
            if body.lines is not None:
                conn.execute("DELETE FROM core.invoice_lines WHERE tenant_id = %s AND invoice_id = %s", (tenant, invoice_id))
                for line in body.lines:
                    data = line.model_dump(mode="json")
                    arithmetic_ok = (line.quantity is not None and line.unit_price is not None and line.amount_vnd is not None
                                     and abs(Decimal(line.quantity) * Decimal(line.unit_price)
                                             - (line.discount_vnd or 0) - line.amount_vnd) <= 1)
                    conn.execute(
                        "INSERT INTO core.invoice_lines (line_id, tenant_id, invoice_id, position, kind, item_code, name, "
                        "unit, quantity, unit_price, discount_vnd, amount_vnd, vat_rate, arithmetic_ok) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                        (new_id("lin"), tenant, invoice_id, line.position, data["kind"],
                         Jsonb(data["item_code"]) if data["item_code"] else None, Jsonb(data["name"]),
                         Jsonb(data["unit"]) if data["unit"] else None, line.quantity, line.unit_price,
                         line.discount_vnd, line.amount_vnd, line.vat_rate, arithmetic_ok),
                    )
            conn.execute(
                "INSERT INTO core.audit_events "
                "(audit_id, tenant_id, actor_type, actor_id, action, resource_type, resource_id, data, created_at) "
                "VALUES (%s, %s, 'user', %s, 'invoice.manual_fields_updated', 'invoice', %s, %s, %s)",
                (new_id("aud"), tenant, principal.user_id, invoice_id,
                 Jsonb({"before": before, "entered": body.model_dump(mode="json", exclude_unset=True),
                        "invoice_version": updated["version"]}), now),
            )
            _supersede_invoice_approval(conn, inv=inv, now=now, reason="NEW_JOB")
            queue_invoice_investigation(conn, tenant_id=tenant, invoice_id=invoice_id, now=now)
            emit_invoice_status_changed(conn, previous_status=inv["status"], inv=updated, now=now,
                                        trace_id=_extract_trace_id(traceparent))
            full = build_full_invoice(conn, updated, role=principal.role, include_upload_metadata=True)
            _store_idempotency(conn, **idem, status_code=200, response_body=full, now=now)
        return JSONResponse(content=full, headers={"ETag": full["etag"]})

    @app.get("/m/invoices/{invoice_id}/findings")
    def get_invoice_findings(
        invoice_id: str,
        job_id: str | None = Query(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> list[dict[str, Any]]:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            inv = conn.execute(
                "SELECT invoice_id, store_id, vendor_id, status FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s",
                (principal.tenant_id, invoice_id),
            ).fetchone()
            if inv is None:
                raise ProblemError(404, "NOT_FOUND", "Invoice not found", "Không tìm thấy hóa đơn.")

            target_job: dict[str, Any] | None = None
            if job_id is not None:
                target_job = conn.execute(
                    """
                    SELECT job_id, attempt, status FROM core.jobs
                    WHERE tenant_id = %s AND invoice_id = %s AND job_id = %s
                    """,
                    (principal.tenant_id, invoice_id, job_id),
                ).fetchone()
            else:
                target_job = conn.execute(
                    """
                    SELECT job_id, attempt, status FROM core.jobs
                    WHERE tenant_id = %s AND invoice_id = %s AND status = 'completed'
                    ORDER BY completed_at DESC NULLS LAST, job_id DESC
                    LIMIT 1
                    """,
                    (principal.tenant_id, invoice_id),
                ).fetchone()

            if target_job is not None:
                # I5: derive current findings from the completed attempt only (preserving prior attempts as history)
                rows = conn.execute(
                    """
                    SELECT * FROM core.findings
                    WHERE tenant_id = %s AND invoice_id = %s
                      AND superseded = FALSE
                      AND (
                        (job_id = %s AND attempt = %s)
                        OR bot_id = 'ingest'
                        OR (job_id IS NULL AND bot_id = 'system')
                      )
                    ORDER BY created_at ASC
                    """,
                    (principal.tenant_id, invoice_id, target_job["job_id"], int(target_job["attempt"])),
                ).fetchall()
            elif job_id is not None:
                rows = []
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM core.findings
                    WHERE tenant_id = %s AND invoice_id = %s
                      AND superseded = FALSE
                      AND (bot_id = 'ingest' OR (job_id IS NULL AND bot_id = 'system'))
                    ORDER BY created_at ASC
                    """,
                    (principal.tenant_id, invoice_id),
                ).fetchall()
            approval = conn.execute(
                """SELECT method FROM core.approvals
                WHERE tenant_id = %s AND invoice_id = %s AND status IN ('active', 'consumed')
                ORDER BY created_at DESC, approval_id DESC LIMIT 1""",
                (principal.tenant_id, invoice_id),
            ).fetchone()
            notes = []
            if cfg.memory_agent_enabled and target_job and target_job["status"] == "completed":
                current = _question_principal(conn, principal)
                if current.role in {"owner", "accountant"}:
                    notes = memory_references(
                        conn, tenant_id=principal.tenant_id, bot_ids=list({r["bot_id"] for r in rows}),
                        vendor_id=inv["vendor_id"], store_id=inv["store_id"],
                        now=clk.now(), limit=cfg.memory_max_references,
                    )
        findings = [serialize_finding(
            row,
            approval_method=approval["method"] if approval and job_id is None and (
                approval["method"] == "mandate" or inv["status"] in {"approved", "scheduled", "paying", "paid"}
            ) else None,
            invoice_status=inv["status"] if job_id is None else None,
        ) for row in rows]
        for finding in findings:
            refs = [note for note in notes if note["bot_id"] == finding["bot_id"]]
            if refs:
                finding["memory_references"] = refs
        return findings

    @app.get("/m/invoices/{invoice_id}/jobs")
    def list_invoice_jobs(
        invoice_id: str,
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> list[dict[str, Any]]:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            inv = conn.execute(
                "SELECT invoice_id FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s",
                (principal.tenant_id, invoice_id),
            ).fetchone()
            if inv is None:
                raise ProblemError(404, "NOT_FOUND", "Invoice not found", "Không tìm thấy hóa đơn.")

            rows = conn.execute(
                """
                SELECT * FROM core.jobs
                WHERE tenant_id = %s AND invoice_id = %s
                ORDER BY created_at ASC, job_id ASC
                """,
                (principal.tenant_id, invoice_id),
            ).fetchall()
        return [serialize_job(row) for row in rows]

    @app.get("/m/invoices/{invoice_id}/approval-preview")
    def get_approval_preview(
        invoice_id: str,
        principal: SessionPrincipal = Depends(require_roles("owner")),
    ) -> dict[str, Any]:
        return _approval_preview(invoice_id, principal, verification=None)

    @app.post("/m/invoices/{invoice_id}/approval-preview")
    def post_approval_preview(
        invoice_id: str,
        body: merchant_models.ApprovalPreviewRequest,
        principal: SessionPrincipal = Depends(require_roles("owner")),
    ) -> dict[str, Any]:
        """Same preview, but action_hash covers the entered verification so the client never hashes (D-27/11)."""
        ver = body.verification.model_dump(mode="json") if body.verification is not None else None
        return _approval_preview(invoice_id, principal, verification=ver)

    def _approval_preview(
        invoice_id: str, principal: SessionPrincipal, *, verification: dict[str, Any] | None
    ) -> dict[str, Any]:
        now = clk.now()
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            inv = conn.execute(
                "SELECT * FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s",
                (principal.tenant_id, invoice_id),
            ).fetchone()
            if inv is None:
                raise ProblemError(404, "NOT_FOUND", "Invoice not found", "Không tìm thấy hóa đơn.")

            latest_job = conn.execute(
                """
                SELECT job_id FROM core.jobs
                WHERE tenant_id = %s AND invoice_id = %s AND status = 'completed'
                ORDER BY completed_at DESC NULLS LAST, job_id DESC
                LIMIT 1
                """,
                (principal.tenant_id, invoice_id),
            ).fetchone()
            if latest_job is None:
                raise ProblemError(
                    409,
                    "INVALID_STATE",
                    "Investigation not completed",
                    "Hóa đơn chưa có kết quả điều tra hoàn tất.",
                    current_status=inv["status"],
                )

            try:
                ev = gate_adapter.evaluate_invoice(invoice_id=invoice_id, tenant_id=principal.tenant_id)
            except UpstreamToolError as exc:
                raise ProblemError(
                    503,
                    "UPSTREAM_UNAVAILABLE",
                    "Payment Gate unavailable",
                    f"Không kết nối được cổng thanh toán PayMatch để xem trước điều kiện chi: {exc.detail}",
                ) from exc

            payee_obj = None
            if ev.payee_account_id:
                va = conn.execute(
                    """
                    SELECT vendor_account_id, bank_name, account_number_masked, account_number,
                           merchant_id, account_name
                    FROM core.vendor_accounts
                    WHERE tenant_id = %s AND vendor_account_id = %s
                    """,
                    (principal.tenant_id, ev.payee_account_id),
                ).fetchone()
                if va:
                    payee_obj = {
                        "vendor_account_id": va["vendor_account_id"],
                        "bank_name": va["bank_name"],
                        "account_number_masked": va["account_number_masked"]
                        or mask_account_number(va["account_number"]),
                        "merchant_id": va["merchant_id"],
                        "account_name": va["account_name"],
                    }

            # I3: compute effective_ver_req BEFORE querying phone_on_file_masked (covers Core-only verification_required!)
            effective_ver_req = bool(ev.verification_required or inv.get("verification_required"))
            phone_masked: str | None = None
            if effective_ver_req and inv.get("vendor_id"):
                v = conn.execute(
                    "SELECT phone_on_file_masked FROM core.vendors WHERE tenant_id = %s AND vendor_id = %s",
                    (principal.tenant_id, inv["vendor_id"]),
                ).fetchone()
                if v:
                    phone_masked = v["phone_on_file_masked"]

        # The stored preview always binds the verification-less hash; :approve recomputes it with the verification.
        ph = payload_hash_approval(ev.intent_hash, None)
        ah = action_hash("approve_invoice", invoice_id, ph)
        response_ah = (
            ah
            if verification is None
            else action_hash("approve_invoice", invoice_id, payload_hash_approval(ev.intent_hash, verification))
        )
        sec_now = sec_clk.now()
        expires_at = sec_now + timedelta(seconds=cfg.approval_preview_ttl_seconds)

        # I3 & Nit 1: Replace prior unconsumed previews for this (user, invoice) so only the latest preview
        # is valid, prune expired rows, and store sub-second created_at.
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            with conn.transaction():
                conn.execute(
                    """
                    DELETE FROM core.approval_previews
                    WHERE tenant_id = %s
                      AND invoice_id = %s
                      AND (expires_at < %s OR user_id = %s)
                    """,
                    (principal.tenant_id, invoice_id, sec_now, principal.user_id),
                )
                conn.execute(
                    """
                    INSERT INTO core.approval_previews (
                        preview_id, tenant_id, invoice_id, user_id, job_id,
                        intent_hash, action_hash, verification_required, invoice_version, expires_at, created_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        new_id("prv"),
                        principal.tenant_id,
                        invoice_id,
                        principal.user_id,
                        latest_job["job_id"],
                        ev.intent_hash,
                        ah,
                        effective_ver_req,
                        int(inv["version"]),
                        expires_at,
                        sec_now,
                    ),
                )

        return {
            "invoice_id": invoice_id,
            "job_id": latest_job["job_id"],
            "intent_hash": ev.intent_hash,
            "payee": payee_obj,
            "amount_vnd": ev.amount_vnd,
            "channel": ev.channel,
            "gate_decision": ev.decision,
            "allowed_methods": ev.allowed_methods,
            "verification_required": effective_ver_req,
            "phone_on_file_masked": phone_masked if effective_ver_req else None,
            "gate_reasons": ev.reasons,
            "action_hash": response_ah,
            "expires_at": fmt_ts(expires_at),
        }

    @app.post("/m/invoices/{invoice_id}:approve")
    def approve_invoice(
        invoice_id: str,
        body: merchant_models.ApproveInvoiceRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        traceparent: str | None = Header(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner")),
    ) -> JSONResponse:
        now = clk.now()
        sec_now = sec_clk.now()
        trace_id = _extract_trace_id(traceparent)
        req_hash = _hash_request(body.model_dump_json())

        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            cached = _check_idempotency(
                conn,
                tenant_id=principal.tenant_id,
                method="POST",
                path=request.url.path,
                key=idempotency_key,
                request_hash=req_hash,
            )
            if cached is not None:
                return JSONResponse(status_code=cached[0], content=cached[1])

            inv = conn.execute(
                "SELECT * FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s",
                (principal.tenant_id, invoice_id),
            ).fetchone()
            if inv is None:
                raise ProblemError(404, "NOT_FOUND", "Invoice not found", "Không tìm thấy hóa đơn.")

            if inv.get("total_vnd") is None:
                raise ProblemError(409, "INVALID_STATE", "Missing invoice total",
                                   "Nhập số liệu từ ảnh hoặc PDF trước khi duyệt hoặc chi tiền.")

            mandate = _require_payment_mandate(conn, tenant_id=principal.tenant_id, status=inv["status"])

            if inv["status"] not in {"pending_approval", "escrow_held"}:
                raise ProblemError(
                    409,
                    "INVALID_STATE",
                    "Invalid invoice state for approval",
                    f"Không thể duyệt hóa đơn ở trạng thái '{inv['status']}'.",
                    current_status=inv["status"],
                )

            latest_job = conn.execute(
                """
                SELECT job_id FROM core.jobs
                WHERE tenant_id = %s AND invoice_id = %s AND status = 'completed'
                ORDER BY completed_at DESC NULLS LAST, job_id DESC
                LIMIT 1
                """,
                (principal.tenant_id, invoice_id),
            ).fetchone()
            if latest_job is None or latest_job["job_id"] != body.job_id:
                raise ProblemError(
                    409,
                    "INTENT_HASH_MISMATCH",
                    "Invoice changed since preview",
                    "Job điều tra hoàn tất mới nhất đã thay đổi; vui lòng xem trước lại.",
                    errors=[{"field": "job_id", "code": "stale"}],
                )

            try:
                ev = gate_adapter.evaluate_invoice(invoice_id=invoice_id, tenant_id=principal.tenant_id)
            except UpstreamToolError as exc:
                raise ProblemError(
                    503,
                    "UPSTREAM_UNAVAILABLE",
                    "Payment Gate unavailable",
                    f"Không kết nối được cổng thanh toán PayMatch: {exc.detail}",
                ) from exc

            if ev.decision == "DENY":
                raise ProblemError(
                    422,
                    "GATE_DENIED",
                    "Payment Gate denied approval",
                    "Cổng thanh toán PayMatch từ chối cho phép duyệt hóa đơn này.",
                    gate_reasons=ev.reasons,
                )

            # I3: escrow_held can ONLY be approved when channel == 'escrow'
            if inv["status"] == "escrow_held" and ev.channel != "escrow":
                raise ProblemError(
                    409,
                    "INVALID_STATE",
                    "Escrow channel required",
                    "Hóa đơn ở trạng thái escrow_held chỉ được duyệt cho kênh escrow.",
                    current_status=inv["status"],
                )

            if ev.intent_hash != body.intent_hash:
                raise ProblemError(
                    409,
                    "INTENT_HASH_MISMATCH",
                    "Invoice changed since preview",
                    "Dữ liệu hóa đơn, số tiền, người nhận hoặc kênh chi đã thay đổi; vui lòng xem trước lại.",
                    errors=[{"field": "intent_hash", "code": "stale"}],
                )

            # I7: Enforce fresh (<5m) server-issued preview bound to user, job, intent_hash, invoice_version, and verification_required
            effective_ver_req = bool(ev.verification_required or inv.get("verification_required"))
            fresh_preview = conn.execute(
                """
                SELECT preview_id, invoice_version, verification_required
                FROM core.approval_previews
                WHERE tenant_id = %s
                  AND invoice_id = %s
                  AND user_id = %s
                  AND job_id = %s
                  AND intent_hash = %s
                  AND expires_at >= %s
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (principal.tenant_id, invoice_id, principal.user_id, body.job_id, body.intent_hash, sec_now),
            ).fetchone()
            if (
                fresh_preview is None
                or int(fresh_preview["invoice_version"]) != int(inv["version"])
                or bool(fresh_preview["verification_required"]) != effective_ver_req
            ):
                raise ProblemError(
                    409,
                    "INTENT_HASH_MISMATCH",
                    "Approval preview expired or stale",
                    "Bản xem trước duyệt đã hết hạn hoặc hóa đơn đã cập nhật; vui lòng xem trước lại.",
                    errors=[{"field": "preview", "code": "expired_or_stale"}],
                )

            if effective_ver_req:
                if (
                    body.verification is None
                    or body.verification.called_phone_on_file is not True
                    or body.verification.result.value != "confirmed"
                ):
                    raise ProblemError(
                        400,
                        "VALIDATION_FAILED",
                        "Verification required",
                        "Hóa đơn yêu cầu xác minh gọi lại qua SĐT lưu sẵn với kết quả confirmed.",
                        errors=[{"field": "verification", "code": "required_confirmed"}],
                    )

            # Verify step-up auth_proof (action_hash computed via paymatch_hashing; I7 checks iss/exp/iat/amr)
            ver_dict = body.verification.model_dump(mode="json") if body.verification is not None else None
            expected_ph = payload_hash_approval(body.intent_hash, ver_dict)
            expected_ah = action_hash("approve_invoice", invoice_id, expected_ph)

            proof_claims = _verify_step_up_proof(verifier, principal, body.auth_proof, expected_ah)
            proof_jti = proof_claims["jti"]

            if ev.payee_account_id is None:
                raise ProblemError(
                    422, "GATE_DENIED", "Missing verified payee", "Chưa có tài khoản nhận tiền hợp lệ."
                )

            approval_id = new_id("apv")
            next_status = "escrow_held" if inv["status"] == "escrow_held" else "approved"

            with conn.transaction():
                # I3: Lock invoice row and re-verify version, status, latest job, and verification_required under lock
                locked_inv = conn.execute(
                    """
                    SELECT * FROM core.invoices
                    WHERE tenant_id = %s AND invoice_id = %s
                    FOR UPDATE
                    """,
                    (principal.tenant_id, invoice_id),
                ).fetchone()
                if (
                    locked_inv is None
                    or locked_inv["status"] != inv["status"]
                    or int(locked_inv["version"]) != int(inv["version"])
                    or bool(locked_inv["verification_required"]) != bool(inv["verification_required"])
                ):
                    raise ProblemError(
                        409,
                        "INTENT_HASH_MISMATCH",
                        "Concurrent invoice update",
                        "Hóa đơn đã thay đổi đồng thời (ví dụ cảnh báo chéo mới); vui lòng xem trước lại.",
                    )
                latest_job_locked = conn.execute(
                    """
                    SELECT job_id FROM core.jobs
                    WHERE tenant_id = %s AND invoice_id = %s AND status = 'completed'
                    ORDER BY completed_at DESC NULLS LAST, job_id DESC
                    LIMIT 1
                    """,
                    (principal.tenant_id, invoice_id),
                ).fetchone()
                if latest_job_locked is None or latest_job_locked["job_id"] != body.job_id:
                    raise ProblemError(
                        409,
                        "INTENT_HASH_MISMATCH",
                        "Investigation superseded concurrently",
                        "Job điều tra hoàn tất mới nhất đã thay đổi; vui lòng xem trước lại.",
                    )

                # I3: Re-check proof expiry, latest unconsumed preview TTL/binding/action_hash, and full-precision iat AFTER invoice lock!
                post_lock_sec_now = sec_clk.now()
                post_lock_ts = post_lock_sec_now.timestamp()
                proof_exp = proof_claims.get("exp")
                proof_iat = proof_claims.get("iat")
                if not isinstance(proof_exp, (int, float)) or isinstance(proof_exp, bool) or proof_exp <= post_lock_ts:
                    raise ProblemError(
                        403,
                        "STEP_UP_INVALID",
                        "Step-up proof expired",
                        "auth_proof đã hết hạn trước khi hoàn tất duyệt.",
                    )

                # Select the LATEST unconsumed preview for this (user, invoice) without pre-filtering job/intent
                locked_preview = conn.execute(
                    """
                    SELECT preview_id, job_id, intent_hash, action_hash, invoice_version,
                           verification_required, created_at, expires_at
                    FROM core.approval_previews
                    WHERE tenant_id = %s
                      AND invoice_id = %s
                      AND user_id = %s
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (principal.tenant_id, invoice_id, principal.user_id),
                ).fetchone()
                if (
                    locked_preview is None
                    or locked_preview["expires_at"] < post_lock_sec_now
                    or locked_preview["job_id"] != body.job_id
                    or locked_preview["intent_hash"] != body.intent_hash
                    or int(locked_preview["invoice_version"]) != int(locked_inv["version"])
                    or bool(locked_preview["verification_required"]) != effective_ver_req
                ):
                    raise ProblemError(
                        409,
                        "INTENT_HASH_MISMATCH",
                        "Approval preview expired or stale",
                        "Bản xem trước duyệt đã hết hạn hoặc hóa đơn đã cập nhật; vui lòng xem trước lại.",
                        errors=[{"field": "preview", "code": "expired_or_stale"}],
                    )

                # Verify stored preview action_hash matches the previewed intent (and exact expected_ah when verification is None)
                expected_preview_ah = action_hash(
                    "approve_invoice",
                    invoice_id,
                    payload_hash_approval(locked_preview["intent_hash"], None),
                )
                if locked_preview["action_hash"] != expected_preview_ah or (
                    ver_dict is None and locked_preview["action_hash"] != expected_ah
                ):
                    raise ProblemError(
                        403,
                        "STEP_UP_INVALID",
                        "Approval preview hash mismatch",
                        "action_hash của bản xem trước duyệt không khớp.",
                    )

                # Full-precision iat comparison: sub-second float iat must be >= preview.created_at;
                # whole-second JWT int iat must be >= int(preview.created_at) on the latest unconsumed preview.
                preview_created_ts = locked_preview["created_at"].timestamp()
                if not isinstance(proof_iat, (int, float)) or isinstance(proof_iat, bool):
                    raise ProblemError(
                        403,
                        "STEP_UP_INVALID",
                        "Missing step-up iat",
                        "auth_proof thiếu thời điểm cấp phát hợp lệ (iat).",
                    )
                if isinstance(proof_iat, float):
                    iat_ok = proof_iat >= preview_created_ts
                else:
                    iat_ok = proof_iat >= int(preview_created_ts)
                if not iat_ok:
                    raise ProblemError(
                        403,
                        "STEP_UP_INVALID",
                        "Step-up proof predates preview",
                        "auth_proof được cấp trước bản xem trước duyệt hiện tại; vui lòng xác thực lại.",
                    )

                # Consume the preview once (serialized by core.invoices FOR UPDATE lock) and prune expired rows
                consumed_prev = conn.execute(
                    """
                    DELETE FROM core.approval_previews
                    WHERE tenant_id = %s AND preview_id = %s
                    RETURNING preview_id
                    """,
                    (principal.tenant_id, locked_preview["preview_id"]),
                ).fetchone()
                if consumed_prev is None:
                    raise ProblemError(
                        409,
                        "INTENT_HASH_MISMATCH",
                        "Approval preview already consumed",
                        "Bản xem trước duyệt đã được sử dụng; vui lòng xem trước lại.",
                        errors=[{"field": "preview", "code": "already_consumed"}],
                    )
                conn.execute(
                    """
                    DELETE FROM core.approval_previews
                    WHERE tenant_id = %s AND invoice_id = %s AND expires_at < %s
                    """,
                    (principal.tenant_id, invoice_id, post_lock_sec_now),
                )

                _consume_step_up_proof(conn, principal, proof_jti, expected_ah, now)

                # Supersede any prior active approval
                conn.execute(
                    """
                    UPDATE core.approvals
                    SET status = 'superseded', superseded_at = %s, superseded_reason = 'NEW_JOB'
                    WHERE tenant_id = %s AND invoice_id = %s AND status = 'active'
                    """,
                    (now, principal.tenant_id, invoice_id),
                )

                apv_row = conn.execute(
                    """
                    INSERT INTO core.approvals (
                        approval_id, tenant_id, invoice_id, job_id, status,
                        amount_vnd, payee_account_id, channel, intent_hash,
                        approver_user_id, method, mandate_version, verification, auth_proof_jti, created_at
                    )
                    VALUES (%s, %s, %s, %s, 'active', %s, %s, %s, %s, %s, 'single', %s, %s, %s, %s)
                    RETURNING *
                    """,
                    (
                        approval_id,
                        principal.tenant_id,
                        invoice_id,
                        body.job_id,
                        ev.amount_vnd,
                        ev.payee_account_id,
                        ev.channel,
                        ev.intent_hash,
                        principal.user_id,
                        mandate["version"],
                        Jsonb(ver_dict) if ver_dict is not None else None,
                        proof_jti,
                        now,
                    ),
                ).fetchone()

                updated_inv = conn.execute(
                    """
                    UPDATE core.invoices
                    SET status = %s, version = version + 1, updated_at = %s
                    WHERE tenant_id = %s AND invoice_id = %s
                      AND status = %s AND version = %s AND verification_required = %s
                    RETURNING *
                    """,
                    (
                        next_status,
                        now,
                        principal.tenant_id,
                        invoice_id,
                        inv["status"],
                        int(inv["version"]),
                        bool(inv["verification_required"]),
                    ),
                ).fetchone()
                if updated_inv is None:
                    raise ProblemError(
                        409, "INVALID_STATE", "Concurrent status change", "Trạng thái hóa đơn đã thay đổi đồng thời."
                    )

                # Outbox: approval.created + invoice.status_changed
                conn.execute(
                    """
                    INSERT INTO core.outbox (event_id, type, schema_version, occurred_at, tenant_id, trace_id, data)
                    VALUES (%s, 'approval.created', 1, %s, %s, %s, %s)
                    """,
                    (
                        new_id("evt"),
                        now,
                        principal.tenant_id,
                        trace_id,
                        Jsonb(
                            {
                                "approval_id": approval_id,
                                "invoice_id": invoice_id,
                                "purchase_order_id": None,
                                "method": "single",
                                "reason": None,
                            }
                        ),
                    ),
                )

                if next_status != inv["status"]:
                    sc_evt_id = new_id("evt")
                    sc_data = {
                        "invoice_id": invoice_id,
                        "from": inv["status"],
                        "to": next_status,
                        "severity": updated_inv["severity"],
                    }
                    conn.execute(
                        """
                        INSERT INTO core.outbox (event_id, type, schema_version, occurred_at, tenant_id, trace_id, data)
                        VALUES (%s, 'invoice.status_changed', 1, %s, %s, %s, %s)
                        """,
                        (sc_evt_id, now, principal.tenant_id, trace_id, Jsonb(sc_data)),
                    )
                    conn.execute(
                        """
                        INSERT INTO core.sse_events (event_id, stream_type, stream_key, tenant_id, store_id, event_type, data, created_at)
                        VALUES (%s, 'tenant', %s, %s, %s, 'invoice.status_changed', %s, %s)
                        """,
                        (sc_evt_id, principal.tenant_id, principal.tenant_id, updated_inv.get("store_id"), Jsonb(sc_data), now),
                    )

                vname = None
                if updated_inv.get("vendor_id"):
                    v = conn.execute(
                        "SELECT name FROM core.vendors WHERE tenant_id = %s AND vendor_id = %s",
                        (principal.tenant_id, updated_inv["vendor_id"]),
                    ).fetchone()
                    vname = v["name"] if v else None

                resp_body = {
                    "approval": serialize_approval(apv_row),
                    "invoice": build_invoice_summary(updated_inv, vendor_name=vname),
                }
                _store_idempotency(
                    conn,
                    tenant_id=principal.tenant_id,
                    method="POST",
                    path=request.url.path,
                    key=idempotency_key or "",
                    request_hash=req_hash,
                    status_code=200,
                    response_body=resp_body,
                    now=now,
                )
        return JSONResponse(status_code=200, content=resp_body)

    def _generate_or_load_adjustment_request(
        conn: psycopg.Connection,
        *,
        tenant_id: str,
        inv: dict[str, Any],
        reason_code: str,
        note: str | None,
        now: datetime,
        persist: bool,
    ) -> dict[str, Any] | None:
        existing = conn.execute(
            """
            SELECT adjustment_request_id, invoice_id, to_vendor_id, channel_hint, subject, body, cited_lines
            FROM core.adjustment_requests
            WHERE tenant_id = %s AND invoice_id = %s
            ORDER BY created_at DESC LIMIT 1
            """,
            (tenant_id, inv["invoice_id"]),
        ).fetchone()
        if existing and not persist and inv["status"] == "rejected":
            return {
                "adjustment_request_id": existing["adjustment_request_id"],
                "invoice_id": existing["invoice_id"],
                "to_vendor_id": existing["to_vendor_id"],
                "channel_hint": existing["channel_hint"],
                "subject": existing["subject"],
                "body": existing["body"],
                "cited_lines": list(existing["cited_lines"]),
            }

        tenant = conn.execute(
            "SELECT name, short_name FROM core.tenants WHERE tenant_id = %s", (tenant_id,)
        ).fetchone()
        vendor = None
        if inv.get("vendor_id"):
            vendor = conn.execute(
                "SELECT vendor_id, name FROM core.vendors WHERE tenant_id = %s AND vendor_id = %s",
                (tenant_id, inv["vendor_id"]),
            ).fetchone()

        # Pull latest price_check & three_way_match tool_calls for deterministic trusted numbers
        pc_row = conn.execute(
            """
            SELECT tc.output FROM core.tool_calls tc
            JOIN core.jobs j ON j.job_id = tc.job_id
            WHERE tc.tenant_id = %s AND j.invoice_id = %s AND tc.tool_id = 'price_check' AND tc.error IS NULL
            ORDER BY tc.created_at DESC LIMIT 1
            """,
            (tenant_id, inv["invoice_id"]),
        ).fetchone()
        tw_row = conn.execute(
            """
            SELECT tc.output FROM core.tool_calls tc
            JOIN core.jobs j ON j.job_id = tc.job_id
            WHERE tc.tenant_id = %s AND j.invoice_id = %s AND tc.tool_id = 'three_way_match' AND tc.error IS NULL
            ORDER BY tc.created_at DESC LIMIT 1
            """,
            (tenant_id, inv["invoice_id"]),
        ).fetchone()

        adj_id = new_id("adj")
        adj = build_adjustment_request_template(
            adjustment_request_id=adj_id,
            tenant_name=(tenant["short_name"] or tenant["name"]) if tenant else "Chuỗi cửa hàng",
            invoice=inv,
            vendor=vendor,
            reason_code=reason_code,
            price_check_items=(pc_row["output"].get("items", []) if pc_row else []),
            three_way_match=(tw_row["output"] if tw_row else None),
            note=note,
            line_names=[{"line_id": r["line_id"], "name": (r["name"] or {}).get("text")} for r in conn.execute(
                "SELECT line_id, name FROM core.invoice_lines WHERE tenant_id = %s AND invoice_id = %s",
                (inv.get("tenant_id"), inv.get("invoice_id")),
            ).fetchall()] if inv.get("invoice_id") else [],
        )
        if persist:
            conn.execute(
                """
                INSERT INTO core.adjustment_requests (
                    adjustment_request_id, tenant_id, invoice_id, to_vendor_id,
                    channel_hint, subject, body, cited_lines, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    adj["adjustment_request_id"],
                    tenant_id,
                    adj["invoice_id"],
                    adj["to_vendor_id"],
                    adj["channel_hint"],
                    adj["subject"],
                    adj["body"],
                    adj["cited_lines"],
                    now,
                ),
            )
        return adj

    @app.post("/m/invoices/{invoice_id}:reject")
    def reject_invoice(
        invoice_id: str,
        body: merchant_models.RejectInvoiceRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        traceparent: str | None = Header(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner")),
    ) -> JSONResponse:
        now = clk.now()
        trace_id = _extract_trace_id(traceparent)
        req_hash = _hash_request(body.model_dump_json())

        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            cached = _check_idempotency(
                conn,
                tenant_id=principal.tenant_id,
                method="POST",
                path=request.url.path,
                key=idempotency_key,
                request_hash=req_hash,
            )
            if cached is not None:
                return JSONResponse(status_code=cached[0], content=cached[1])

            inv = conn.execute(
                "SELECT * FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s",
                (principal.tenant_id, invoice_id),
            ).fetchone()
            if inv is None:
                raise ProblemError(404, "NOT_FOUND", "Invoice not found", "Không tìm thấy hóa đơn.")
            if inv["status"] not in {"pending_approval", "blocked", "approved", "scheduled"}:
                raise ProblemError(
                    409,
                    "INVALID_STATE",
                    "Cannot reject invoice in current state",
                    f"Không thể từ chối hóa đơn ở trạng thái '{inv['status']}'.",
                    current_status=inv["status"],
                )

            with conn.transaction():
                updated_inv = conn.execute(
                    """
                    UPDATE core.invoices
                    SET status = 'rejected', version = version + 1, updated_at = %s, rejection_reason_code = %s
                    WHERE tenant_id = %s AND invoice_id = %s AND status = %s
                    RETURNING *
                    """,
                    (now, body.reason_code.value, principal.tenant_id, invoice_id, inv["status"]),
                ).fetchone()
                if updated_inv is None:
                    raise ProblemError(409, "INVALID_STATE", "Concurrent state change", "Trạng thái hóa đơn đã đổi.")

                _supersede_invoice_approval(conn, inv=inv, now=now, reason="OWNER_CANCELLED")

                adj = None
                if adjustment_request_applies(
                    vendor_id=updated_inv.get("vendor_id"), rejection_reason_code=body.reason_code.value, reason_codes=updated_inv.get("reason_codes") or [],
                ):
                    adj = _generate_or_load_adjustment_request(
                        conn,
                        tenant_id=principal.tenant_id,
                        inv=updated_inv,
                        reason_code=body.reason_code.value,
                        note=body.note,
                        now=now,
                        persist=True,
                    )

                emit_invoice_status_changed(
                    conn, previous_status=inv["status"], inv=updated_inv, now=now, trace_id=trace_id,
                )

                vname = None
                if updated_inv.get("vendor_id"):
                    v = conn.execute(
                        "SELECT name FROM core.vendors WHERE tenant_id = %s AND vendor_id = %s",
                        (principal.tenant_id, updated_inv["vendor_id"]),
                    ).fetchone()
                    vname = v["name"] if v else None

                resp_body = {
                    "invoice": build_invoice_summary(updated_inv, vendor_name=vname),
                    "adjustment_request": adj,
                }
                _store_idempotency(
                    conn,
                    tenant_id=principal.tenant_id,
                    method="POST",
                    path=request.url.path,
                    key=idempotency_key or "",
                    request_hash=req_hash,
                    status_code=200,
                    response_body=resp_body,
                    now=now,
                )
        return JSONResponse(status_code=200, content=resp_body)

    def update_invoice_action(
        invoice_id: str,
        body: merchant_models.ScheduleInvoicePaymentRequest | merchant_models.EmptyInvoiceActionRequest,
        request: Request,
        idempotency_key: str | None,
        traceparent: str | None,
        principal: SessionPrincipal,
        *,
        allowed_states: set[str],
        target_status: str,
        status_code: int,
        scheduled_for: date | None = None,
        superseded_reason: str | None = None,
    ) -> JSONResponse:
        tenant_id = principal.tenant_id
        req_hash = _hash_request(body.model_dump_json())
        with database.connect(role="merchant", tenant_id=tenant_id) as conn:
            # Serialize invoice actions and their idempotency lookups with concurrent changes.
            inv = conn.execute(
                "SELECT * FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s FOR UPDATE",
                (tenant_id, invoice_id),
            ).fetchone()
            cached = _check_idempotency(
                conn, tenant_id=tenant_id, method="POST", path=request.url.path,
                key=idempotency_key, request_hash=req_hash,
            )
            if cached is not None:
                return JSONResponse(status_code=cached[0], content=cached[1])
            if inv is None:
                raise ProblemError(404, "NOT_FOUND", "Invoice not found", "Không tìm thấy hóa đơn.")

            if target_status == "scheduled" and inv.get("total_vnd") is None:
                raise ProblemError(409, "INVALID_STATE", "Missing invoice total",
                                   "Nhập số liệu từ ảnh hoặc PDF trước khi duyệt hoặc chi tiền.")
            if target_status == "scheduled":
                _require_payment_mandate(conn, tenant_id=tenant_id, status=inv["status"])
            if target_status == "scheduled" and invoice_escrow_linked(conn, tenant_id, inv.get("purchase_order_id")):
                # D-ESCROW-AUTO: an escrow-backed invoice is paid by releasing the escrow after the goods receipt.
                raise ProblemError(409, "INVALID_STATE", "Escrow invoice is paid by release",
                                   "Hóa đơn này được trả bằng giải ngân cọc tạm giữ khi quán xác nhận nhận hàng; "
                                   "không đặt lịch hay trả ngay được.", current_status=inv["status"])
            if inv["status"] not in allowed_states:
                raise ProblemError(
                    409, "INVALID_STATE", "Action not allowed in current state",
                    "Không thể thực hiện thao tác ở trạng thái hiện tại của hóa đơn.",
                    current_status=inv["status"],
                )

            now = clk.now()
            updated_inv = conn.execute(
                """
                UPDATE core.invoices
                SET status = %s, scheduled_for = %s, version = version + 1, updated_at = %s
                WHERE tenant_id = %s AND invoice_id = %s AND status = %s
                RETURNING *
                """,
                (target_status, scheduled_for, now, tenant_id, invoice_id, inv["status"]),
            ).fetchone()
            if updated_inv is None:
                raise ProblemError(
                    409, "INVALID_STATE", "Concurrent state change", "Trạng thái hóa đơn đã đổi.",
                    current_status=inv["status"],
                )

            if superseded_reason is not None:
                _supersede_invoice_approval(conn, inv=inv, now=now, reason=superseded_reason)
            if target_status == "investigating":
                job_id = queue_invoice_investigation(conn, tenant_id=tenant_id, invoice_id=invoice_id, now=now)
                response = {"job_id": job_id}
            else:
                vendor = conn.execute(
                    "SELECT name FROM core.vendors WHERE tenant_id = %s AND vendor_id = %s",
                    (tenant_id, updated_inv["vendor_id"]),
                ).fetchone()
                response = build_invoice_summary(updated_inv, vendor_name=vendor["name"] if vendor else None)

            emit_invoice_status_changed(
                conn, previous_status=inv["status"], inv=updated_inv, now=now,
                trace_id=_extract_trace_id(traceparent),
            )
            _store_idempotency(
                conn, tenant_id=tenant_id, method="POST", path=request.url.path,
                key=idempotency_key or "", request_hash=req_hash, status_code=status_code,
                response_body=response, now=now,
            )
        return JSONResponse(status_code=status_code, content=response)

    @app.post("/m/invoices/{invoice_id}:schedule", status_code=200)
    def schedule_invoice_payment(
        invoice_id: str,
        body: ScheduleInvoicePaymentRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        traceparent: str | None = Header(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> JSONResponse:
        return update_invoice_action(
            invoice_id, body, request, idempotency_key, traceparent, principal,
            allowed_states={"approved", "scheduled"}, target_status="scheduled", status_code=200,
            scheduled_for=body.scheduled_for,
        )

    @app.post("/m/invoices/{invoice_id}:pay-now", status_code=202)
    def pay_invoice_now(
        invoice_id: str,
        body: merchant_models.EmptyInvoiceActionRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        traceparent: str | None = Header(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner")),
    ) -> JSONResponse:
        return update_invoice_action(
            invoice_id, body, request, idempotency_key, traceparent, principal,
            allowed_states={"approved", "scheduled"}, target_status="scheduled", status_code=202,
            scheduled_for=clk.today(),
        )

    @app.post("/m/invoices/{invoice_id}:cancel-payment", status_code=200)
    def cancel_invoice_payment(
        invoice_id: str,
        body: merchant_models.EmptyInvoiceActionRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        traceparent: str | None = Header(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner")),
    ) -> JSONResponse:
        return update_invoice_action(
            invoice_id, body, request, idempotency_key, traceparent, principal,
            allowed_states={"approved", "scheduled"}, target_status="pending_approval", status_code=200,
            superseded_reason="OWNER_CANCELLED",
        )

    @app.post("/m/invoices/{invoice_id}:reinvestigate", status_code=202)
    def reinvestigate_invoice(
        invoice_id: str,
        body: merchant_models.EmptyInvoiceActionRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        traceparent: str | None = Header(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> JSONResponse:
        return update_invoice_action(
            invoice_id, body, request, idempotency_key, traceparent, principal,
            allowed_states={"pending_approval", "blocked", "approved", "scheduled", "payment_failed"},
            target_status="investigating", status_code=202, superseded_reason="NEW_JOB",
        )

    @app.get("/m/invoices/{invoice_id}/adjustment-request")
    def get_adjustment_request(
        invoice_id: str,
        reason_code: merchant_models.ReasonCode1 | None = Query(default=None),
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> dict[str, Any]:
        now = clk.now()
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            inv = conn.execute(
                "SELECT * FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s",
                (principal.tenant_id, invoice_id),
            ).fetchone()
            if inv is None:
                raise ProblemError(404, "NOT_FOUND", "Invoice not found", "Không tìm thấy hóa đơn.")
            primary_rc = (
                inv.get("rejection_reason_code") if inv["status"] == "rejected"
                else reason_code.value if reason_code else (inv.get("reason_codes") or ["OTHER"])[0]
            )
            if primary_rc is None or not adjustment_request_applies(
                vendor_id=inv.get("vendor_id"), rejection_reason_code=primary_rc, reason_codes=inv.get("reason_codes") or [],
            ):
                raise ProblemError(404, "NOT_FOUND", "Adjustment request not found", "Không có thư yêu cầu điều chỉnh.")
            adj = _generate_or_load_adjustment_request(
                conn,
                tenant_id=principal.tenant_id,
                inv=inv,
                reason_code=primary_rc,
                note=None,
                now=now,
                persist=False,
            )
            assert adj is not None
        return adj

    # ---- Conversations (merchant-api.md §3a) ----

    @app.get("/m/bots", response_model=list[merchant_models.Bot])
    def list_bots(
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant", "store_manager")),
    ) -> list[dict[str, Any]]:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            rows = conn.execute(
                """
                SELECT d.*, COALESCE(
                    jsonb_agg(jsonb_build_object(
                        'version', v.version, 'status', v.status, 'manifest', v.manifest,
                        'created_by', v.created_by, 'created_at', v.created_at, 'reviewed_by', v.reviewed_by
                    ) ORDER BY v.version DESC) FILTER (WHERE v.version IS NOT NULL), '[]'::jsonb
                ) AS versions
                FROM control.bot_definitions d
                LEFT JOIN control.bot_versions v ON v.bot_id = d.bot_id AND v.tenant_id = d.tenant_id
                WHERE (d.tenant_id = '' OR d.tenant_id = %s)
                GROUP BY d.bot_id, d.tenant_id
                ORDER BY d.bot_id, d.tenant_id
                """,
                (principal.tenant_id,),
            ).fetchall()
        return [{key: row[key] for key in (
            "bot_id", "scope", "enabled", "archived", "active_version", "versions", "updated_at",
        )} for row in rows]

    @app.post("/m/conversations", status_code=201)
    def create_conversation(
        body: merchant_models.CreateConversationRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: SessionPrincipal = Depends(require_principal),
    ) -> JSONResponse:
        now = clk.now()
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, body.model_dump_json())
            if existing := _check_idempotency(conn, **idem):
                if existing[1].get("user_id") != principal.user_id:
                    raise ProblemError(
                        409, "IDEMPOTENCY_KEY_REUSED", "Idempotency key reused with different payload",
                        "Idempotency-Key đã được dùng cho một yêu cầu khác trong 24 giờ qua.",
                    )
                return JSONResponse(status_code=existing[0], content=existing[1])
            context = _validate_conversation_context(conn, principal, body.context)
            row = conn.execute(
                """
                INSERT INTO core.conversations (
                    conversation_id, tenant_id, user_id, title, context, status, created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, 'open', %s, %s)
                RETURNING *
                """,
                (
                    new_id("cnv"), principal.tenant_id, principal.user_id, body.title,
                    Jsonb(context) if context else None, now, now,
                ),
            ).fetchone()
            result = _serialize_conversation(row)
            _store_idempotency(conn, **idem, status_code=201, response_body=result, now=now)
        return JSONResponse(status_code=201, content=result)

    @app.get("/m/conversations")
    def list_conversations(
        limit: int = Query(default=50, ge=1, le=200),
        cursor: str | None = Query(default=None),
        principal: SessionPrincipal = Depends(require_principal),
    ) -> dict[str, Any]:
        offset = int(cursor) if cursor and cursor.isdigit() else 0
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            rows = conn.execute(
                """
                SELECT * FROM core.conversations WHERE tenant_id = %s AND user_id = %s
                ORDER BY updated_at DESC, conversation_id DESC LIMIT %s OFFSET %s
                """,
                (principal.tenant_id, principal.user_id, limit + 1, offset),
            ).fetchall()
        return {
            "items": [_serialize_conversation(row) for row in rows[:limit]],
            "next_cursor": str(offset + limit) if len(rows) > limit else None,
        }

    @app.get("/m/conversations/{conversation_id}")
    def get_conversation(
        conversation_id: str,
        principal: SessionPrincipal = Depends(require_principal),
    ) -> dict[str, Any]:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            conversation = _own_conversation(conn, principal, conversation_id)
            messages = _conversation_messages(conn, principal.tenant_id, conversation_id)
            if cfg.question_context_enabled:
                principal = _question_principal(conn, principal)
                _restrict_conversation_messages(conn, principal, messages)
                context = dict(conversation["context"] or {})
                stores = list(principal.store_ids) if principal.role == "store_manager" else None
                if context.get("invoice_id") and not invoice_visible(conn, principal.tenant_id, context["invoice_id"], stores):
                    context.pop("invoice_id")
                if context.get("purchase_order_id") and not purchase_order_visible(
                    conn, principal.tenant_id, context["purchase_order_id"], stores
                ):
                    context.pop("purchase_order_id")
                conversation["context"] = context or None
            for message in messages:
                calls = conn.execute(
                    """SELECT tc.tool_call_id, tc.tool_id, tc.input, tc.output
                    FROM core.tool_calls tc JOIN core.jobs j ON j.job_id = tc.job_id AND j.tenant_id = tc.tenant_id
                    WHERE tc.tenant_id = %s AND tc.job_id = %s AND tc.attempt = j.attempt""",
                    (principal.tenant_id, message['job_id']),
                ).fetchall() if message['citations'] else []
                by_id = {call['tool_call_id']: call for call in calls}

                def visible(kind: str, key: str) -> bool:
                    if kind in {'stats', 'payments', 'cashflow'}:
                        return principal.role != 'store_manager'
                    if kind == 'vendor':
                        return principal.role != 'store_manager' and conn.execute(
                            "SELECT 1 FROM core.vendors WHERE tenant_id = %s AND vendor_id = %s",
                            (principal.tenant_id, key),
                        ).fetchone() is not None
                    if kind == 'purchase_order':
                        return purchase_order_visible(conn, principal.tenant_id, key,
                            list(principal.store_ids) if principal.role == 'store_manager' else None)
                    row = conn.execute(
                        "SELECT store_id FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s",
                        (principal.tenant_id, key),
                    ).fetchone()
                    return row is not None and (principal.role != 'store_manager' or row['store_id'] in principal.store_ids)

                message['citations'] = [
                    dict(c, source=citation_source(by_id.get(c['tool_call_id']), visible, c.get('values')))
                    for c in message['citations']
                ]
                if (
                    cfg.memory_agent_enabled and cfg.question_context_enabled and not message.get("scope_hidden")
                    and message["role"] == "assistant" and message["status"] == "completed" and message["turn_refs"]
                ):
                    memory_calls = conn.execute(
                        """
                        SELECT tc.output FROM core.tool_calls tc JOIN core.jobs j
                          ON (tc.tenant_id, tc.job_id, tc.attempt) = (j.tenant_id, j.job_id, j.attempt)
                        WHERE tc.tenant_id = %s AND tc.job_id = %s AND tc.tool_id = 'bot_memory' AND tc.error IS NULL
                        """,
                        (principal.tenant_id, message["job_id"]),
                    ).fetchall()
                    ids = list(dict.fromkeys(
                        ref["memory_id"] for call in memory_calls for ref in call["output"].get("memories", [])
                    ))
                    if ids:
                        message["memory_references"] = memory_references(
                            conn, tenant_id=principal.tenant_id, limit=cfg.memory_max_references, now=clk.now(),
                            allowed_stores=question_stores({"role": principal.role, "store_ids": list(principal.store_ids)}),
                            memory_ids=ids,
                        )
        return _serialize_conversation(conversation) | {"messages": [_serialize_message(m) for m in messages]}

    @app.post("/m/conversations/{conversation_id}/messages", status_code=202)
    def post_conversation_message(
        conversation_id: str,
        body: merchant_models.PostConversationMessageRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: SessionPrincipal = Depends(require_principal),
    ) -> JSONResponse:
        now = clk.now()
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, body.model_dump_json())
            conversation = _own_conversation(conn, principal, conversation_id, lock=True)
            if existing := _check_idempotency(conn, **idem):
                return JSONResponse(status_code=existing[0], content=existing[1])
            messages = _conversation_messages(conn, principal.tenant_id, conversation_id)
            # One question at a time: the next turn's history must include the previous answer.
            if conversation["status"] != "open" or any(m["status"] == "pending" for m in messages):
                raise ProblemError(
                    409, "INVALID_STATE", "Conversation cannot take a message",
                    "Hội thoại đã lưu trữ hoặc còn câu trả lời đang chờ.",
                    current_status=conversation["status"],
                )
            message_id, reply_id, job_id = new_id("cmg"), new_id("cmg"), new_id("job")
            context = conversation["context"] or {}
            if cfg.question_context_enabled:
                principal = _question_principal(conn, principal)
                _restrict_conversation_messages(conn, principal, messages)
            subject: dict[str, Any] = {
                "conversation_id": conversation_id,
                "message_id": reply_id,
                "messages": _question_history(messages, body.text, cfg),
                "user": {"role": principal.role, "store_ids": list(principal.store_ids)},
            }
            if cfg.question_context_enabled:
                subject["question_context_enabled"] = True
            for key in ("bot_id", "invoice_id", "purchase_order_id"):
                if context.get(key):
                    subject[key] = context[key]
            conn.execute(
                """
                INSERT INTO core.jobs (job_id, tenant_id, task_type, subject, status, attempt, created_at, updated_at)
                VALUES (%s, %s, 'question', %s, 'queued', 0, %s, %s)
                """,
                (job_id, principal.tenant_id, Jsonb(subject), now, now),
            )
            conn.execute(
                """
                INSERT INTO core.conversation_messages
                    (message_id, tenant_id, conversation_id, role, text, status, job_id, created_at)
                VALUES (%s, %s, %s, 'user', %s, NULL, %s, %s), (%s, %s, %s, 'assistant', '', 'pending', %s, %s)
                """,
                (
                    message_id, principal.tenant_id, conversation_id, body.text, job_id, now,
                    reply_id, principal.tenant_id, conversation_id, job_id, now,
                ),
            )
            conn.execute(
                "UPDATE core.conversations SET updated_at = %s WHERE tenant_id = %s AND conversation_id = %s",
                (now, principal.tenant_id, conversation_id),
            )
            result = {"message_id": message_id, "reply_message_id": reply_id, "job_id": job_id}
            _store_idempotency(conn, **idem, status_code=202, response_body=result, now=now)
        return JSONResponse(status_code=202, content=result)

    @app.post("/m/conversations/{conversation_id}:archive")
    def archive_conversation(
        conversation_id: str,
        body: merchant_models.ArchiveConversationRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: SessionPrincipal = Depends(require_principal),
    ) -> JSONResponse:
        now = clk.now()
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, body.model_dump_json())
            _own_conversation(conn, principal, conversation_id, lock=True)
            if existing := _check_idempotency(conn, **idem):
                return JSONResponse(status_code=existing[0], content=existing[1])
            row = conn.execute(
                """
                UPDATE core.conversations SET status = 'archived', updated_at = %s
                WHERE tenant_id = %s AND conversation_id = %s
                RETURNING *
                """,
                (now, principal.tenant_id, conversation_id),
            ).fetchone()
            result = _serialize_conversation(row)
            _store_idempotency(conn, **idem, status_code=200, response_body=result, now=now)
        return JSONResponse(status_code=200, content=result)

    # ---- Jobs & SSE ----

    @app.get("/m/jobs/{job_id}")
    def get_job(
        job_id: str,
        principal: SessionPrincipal = Depends(require_principal),
    ) -> dict[str, Any]:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            row = conn.execute(
                "SELECT * FROM core.jobs WHERE tenant_id = %s AND job_id = %s",
                (principal.tenant_id, job_id),
            ).fetchone()
            _require_job_reader(conn, principal, row)
        return serialize_job(row)

    def _format_sse(event_type: str, event_id: str, data: dict[str, Any]) -> str:
        return f"event: {event_type}\nid: {event_id}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    def _open_stream_conn_into(
        holder: list[psycopg.Connection[dict[str, Any]]],
    ) -> psycopg.Connection[dict[str, Any]]:
        conn = psycopg.connect(database.dsn, row_factory=dict_row)
        holder.append(conn)
        return conn

    def _close_stream_holder(holder: list[psycopg.Connection[dict[str, Any]]]) -> None:
        while holder:
            c = holder.pop()
            try:
                c.close()
            except Exception:
                pass

    @app.get("/m/jobs/{job_id}/events")
    async def stream_job_events(
        job_id: str,
        request: Request,
        last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
        principal: SessionPrincipal = Depends(require_principal),
    ) -> StreamingResponse:
        # I2 & N5: Run clk.now() (which may call sim-world HTTP in DEMO_MODE) AND initial DB checks
        # inside asyncio.to_thread so no synchronous HTTP or DB I/O blocks the async event loop.
        def _init_job_stream() -> tuple[bool, int, datetime]:
            min_time = clk.now() - timedelta(seconds=cfg.sse_replay_window_seconds)
            with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
                job = conn.execute(
                    "SELECT tenant_id, job_id, status, task_type, subject FROM core.jobs WHERE tenant_id = %s AND job_id = %s",
                    (principal.tenant_id, job_id),
                ).fetchone()
                _require_job_reader(conn, principal, job)
                if last_event_id:
                    anchor = conn.execute(
                        """
                        SELECT seq, created_at FROM core.sse_events
                        WHERE stream_type = 'job' AND stream_key = %s AND event_id = %s
                        """,
                        (job_id, last_event_id),
                    ).fetchone()
                    if anchor is None or anchor["created_at"] < min_time:
                        return True, 0, min_time
                    return False, int(anchor["seq"]), min_time
                return False, 0, min_time

        resync_needed, start_seq, min_time = await asyncio.to_thread(_init_job_stream)

        # I2: Single-statement CTE reads events + job status in ONE MVCC snapshot (LIMIT 100),
        # reusing one connection per stream with short read-only transactions.
        batch_limit = 100

        def _poll_job_batch(
            stream_conn: psycopg.Connection[dict[str, Any]], after_seq: int
        ) -> tuple[list[dict[str, Any]], str]:
            with stream_conn.transaction():
                stream_conn.execute("SET LOCAL ROLE merchant")
                stream_conn.execute("SELECT set_config('app.tenant_id', %s, true)", (principal.tenant_id,))
                rows = stream_conn.execute(
                    """
                    WITH j AS (
                        SELECT tenant_id, status, task_type, subject FROM core.jobs WHERE tenant_id = %s AND job_id = %s
                    ),
                    evs AS (
                        SELECT seq, event_id, event_type, data
                        FROM core.sse_events
                        WHERE stream_type = 'job' AND stream_key = %s AND seq > %s AND created_at >= %s
                        ORDER BY seq ASC
                        LIMIT %s
                    )
                    SELECT j.tenant_id, j.task_type, j.subject, j.status AS job_status, e.seq, e.event_id, e.event_type, e.data
                    FROM j
                    LEFT JOIN evs e ON TRUE
                    ORDER BY e.seq ASC NULLS LAST
                    """,
                    (principal.tenant_id, job_id, job_id, after_seq, min_time, batch_limit),
                ).fetchall()
                if rows and not question_scope_current(stream_conn, rows[0]):
                    return [], "scope_changed"
            if not rows:
                return [], "failed"
            status = str(rows[0]["job_status"])
            evs = [r for r in rows if r["seq"] is not None]
            return evs, status

        async def _gen():
            if resync_needed:
                yield _format_sse("resync", new_id("evt"), {"reason": "cursor_expired"})
                return

            conn_holder: list[psycopg.Connection[dict[str, Any]]] = []
            try:
                stream_conn = await asyncio.to_thread(_open_stream_conn_into, conn_holder)
                last_seq = start_seq
                last_yield = time.monotonic()
                last_activity = last_yield

                # I2/N5: Tail job SSE live in single-snapshot batches until terminal event, session expiry, idle cap, or disconnect
                while True:
                    if principal.session_exp and int(sec_clk.now().timestamp()) >= principal.session_exp:
                        return

                    batch, status = await asyncio.to_thread(_poll_job_batch, stream_conn, last_seq)
                    if status == "scope_changed":
                        yield _format_sse("resync", new_id("evt"), {"reason": status})
                        return
                    for ev in batch:
                        last_seq = int(ev["seq"])
                        last_yield = time.monotonic()
                        last_activity = last_yield
                        yield _format_sse(ev["event_type"], ev["event_id"], ev["data"])
                        if ev["event_type"] in {"job.completed", "job.failed"}:
                            return

                    # If a full batch was returned, immediately drain the next page before checking terminal status
                    if len(batch) == batch_limit:
                        continue
                    if status in {"completed", "failed"}:
                        return
                    if await request.is_disconnected():
                        return

                    mono_now = time.monotonic()
                    if mono_now - last_yield >= cfg.sse_keepalive_interval_s:
                        last_yield = mono_now
                        yield ": keep-alive\n\n"
                    if cfg.sse_max_idle_seconds is not None and (mono_now - last_activity) >= cfg.sse_max_idle_seconds:
                        return

                    await asyncio.sleep(cfg.sse_poll_interval_s)
            finally:
                await asyncio.to_thread(_close_stream_holder, conn_holder)

        return StreamingResponse(
            _gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/m/events")
    async def stream_tenant_events(
        request: Request,
        last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
        principal: SessionPrincipal = Depends(require_principal),
    ) -> StreamingResponse:
        # I2 & N5: Run clk.now() and initial cursor lookup in worker thread (no sync HTTP/DB on async loop)
        def _init_tenant_stream() -> tuple[bool, int, datetime]:
            min_time = clk.now() - timedelta(seconds=cfg.sse_replay_window_seconds)
            if not last_event_id:
                return False, 0, min_time
            with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
                anchor = conn.execute(
                    """
                    SELECT seq, created_at FROM core.sse_events
                    WHERE stream_type = 'tenant' AND stream_key = %s AND event_id = %s
                    """,
                    (principal.tenant_id, last_event_id),
                ).fetchone()
                if anchor is None or anchor["created_at"] < min_time:
                    return True, 0, min_time
                return False, int(anchor["seq"]), min_time

        resync_needed, start_seq, min_time = await asyncio.to_thread(_init_tenant_stream)
        batch_limit = 100
        store_ids_list = list(principal.store_ids)

        # I2: One connection per stream, store_manager filter in SQL, bounded LIMIT 100,
        # and lookback + delivered_ids set so reversed-commit lower-seq events are never skipped.
        def _poll_tenant_batch(
            stream_conn: psycopg.Connection[dict[str, Any]],
            floor_seq: int,
            delivered_ids: list[str],
        ) -> list[dict[str, Any]]:
            with stream_conn.transaction():
                stream_conn.execute("SET LOCAL ROLE merchant")
                stream_conn.execute("SELECT set_config('app.tenant_id', %s, true)", (principal.tenant_id,))
                return stream_conn.execute(
                    """
                    SELECT seq, event_id, event_type, store_id, data
                    FROM core.sse_events
                    WHERE stream_type = 'tenant'
                      AND stream_key = %s
                      AND seq > %s
                      AND created_at >= %s
                      AND NOT (event_id = ANY(%s))
                      AND (%s != 'store_manager' OR (store_id IS NOT NULL AND store_id = ANY(%s)))
                    ORDER BY seq ASC
                    LIMIT %s
                    """,
                    (
                        principal.tenant_id,
                        floor_seq,
                        min_time,
                        delivered_ids,
                        principal.role,
                        store_ids_list,
                        batch_limit,
                    ),
                ).fetchall()

        async def _gen():
            if resync_needed:
                yield _format_sse("resync", new_id("evt"), {"reason": "cursor_expired"})
                return

            conn_holder: list[psycopg.Connection[dict[str, Any]]] = []
            try:
                stream_conn = await asyncio.to_thread(_open_stream_conn_into, conn_holder)
                floor_seq = start_seq
                delivered_window: list[tuple[int, str, float]] = []  # (seq, event_id, delivered_mono)
                delivered_set: set[str] = set()
                last_yield = time.monotonic()
                last_activity = last_yield

                # I2/N5: Tail tenant SSE live until session expiry, idle cap, or disconnect
                while True:
                    if principal.session_exp and int(sec_clk.now().timestamp()) >= principal.session_exp:
                        return

                    batch = await asyncio.to_thread(
                        _poll_tenant_batch, stream_conn, floor_seq, list(delivered_set)
                    )
                    mono_now = time.monotonic()
                    for ev in batch:
                        ev_id = str(ev["event_id"])
                        if ev_id in delivered_set:
                            continue
                        delivered_set.add(ev_id)
                        delivered_window.append((int(ev["seq"]), ev_id, mono_now))
                        last_yield = mono_now
                        last_activity = mono_now
                        yield _format_sse(ev["event_type"], ev_id, ev["data"])

                    # Prune settled items (>60s old or beyond 500-item window) and advance floor_seq safely
                    if len(delivered_window) > 500 or (
                        delivered_window and (mono_now - delivered_window[0][2]) > 60.0
                    ):
                        keep: list[tuple[int, str, float]] = []
                        settled_seqs: list[int] = []
                        for seq_val, eid, dmono in delivered_window:
                            if (mono_now - dmono) > 60.0 or len(delivered_window) - len(settled_seqs) > 500:
                                settled_seqs.append(seq_val)
                                delivered_set.discard(eid)
                            else:
                                keep.append((seq_val, eid, dmono))
                        if settled_seqs:
                            floor_seq = max(floor_seq, max(settled_seqs))
                        delivered_window = keep

                    if len(batch) == batch_limit:
                        continue
                    if await request.is_disconnected():
                        return

                    mono_now = time.monotonic()
                    if mono_now - last_yield >= cfg.sse_keepalive_interval_s:
                        last_yield = mono_now
                        yield ": keep-alive\n\n"
                    if cfg.sse_max_idle_seconds is not None and (mono_now - last_activity) >= cfg.sse_max_idle_seconds:
                        return

                    await asyncio.sleep(cfg.sse_poll_interval_s)
            finally:
                await asyncio.to_thread(_close_stream_holder, conn_holder)

        return StreamingResponse(
            _gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # ---- Approval Queue ----

    @app.get("/m/approval-queue")
    def get_approval_queue(
        group_by: str = Query(default="vendor", pattern="^(vendor|reason_code)$"),
        principal: SessionPrincipal = Depends(require_roles("owner", "accountant")),
    ) -> dict[str, Any]:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            mandate = conn.execute(
                "SELECT * FROM core.mandates WHERE tenant_id = %s ORDER BY version DESC LIMIT 1",
                (principal.tenant_id,),
            ).fetchone()
            rows = conn.execute(
                """
                SELECT i.*, v.name AS vendor_name_reg,
                       EXISTS (SELECT 1 FROM core.escrow_links l
                               WHERE l.tenant_id = i.tenant_id AND l.purchase_order_id = i.purchase_order_id
                                 AND l.status = 'held') AS has_held_escrow
                FROM core.invoices i
                LEFT JOIN core.vendors v ON v.vendor_id = i.vendor_id
                WHERE i.tenant_id = %s AND i.status IN ('pending_approval', 'blocked')
                ORDER BY i.updated_at DESC
                """,
                (principal.tenant_id,),
            ).fetchall()

        groups_map: dict[str, dict[str, Any]] = {}
        for r in rows:
            summary = build_invoice_summary(r, vendor_name=r.get("vendor_name_reg"))
            bulk_ok = bulk_exclusion(r, mandate) is None
            if group_by == "vendor":
                if r.get("vendor_id"):
                    key = r["vendor_id"]
                    label = r["vendor_name_reg"] or r["vendor_id"]
                else:
                    key = f"unknown:{r.get('seller_tax_id') or 'none'}"
                    label = f"NCC chưa đăng ký (MST {r.get('seller_tax_id') or 'không rõ'})"
            else:
                # Primary reason code (highest severity floor first)
                codes = list(r.get("reason_codes") or ["OTHER"])
                codes.sort(
                    key=lambda c: SEVERITY_RANK.get(
                        REASON_CODE_RULES[c].floor if c in REASON_CODE_RULES else "yellow", 1
                    ),
                    reverse=True,
                )
                key = codes[0]
                label = REASON_CODE_RULES[key].label_vi if key in REASON_CODE_RULES else key

            grp = groups_map.setdefault(
                key,
                {
                    "key": key,
                    "label": label,
                    "count": 0,
                    "total_vnd": 0,
                    "bulk_approvable_count": 0,
                    "invoices": [],
                },
            )
            grp["count"] += 1
            grp["total_vnd"] += int(r.get("total_vnd") or 0)
            if bulk_ok:
                grp["bulk_approvable_count"] += 1
            grp["invoices"].append(summary)

        groups = sorted(groups_map.values(), key=lambda g: g["total_vnd"], reverse=True)
        return {"groups": groups}

    # ---- Notifications ----

    @app.get("/m/stores")
    def list_stores(principal: SessionPrincipal = Depends(require_principal)) -> list[dict[str, Any]]:
        clauses, params = ["tenant_id = %s"], [principal.tenant_id]
        if principal.role == "store_manager":
            clauses.append("store_id = ANY(%s)")
            params.append(list(principal.store_ids))
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            return conn.execute(
                f"SELECT store_id, name, kind, address FROM core.stores WHERE {' AND '.join(clauses)} ORDER BY name",
                params,
            ).fetchall()

    @app.get("/m/notifications")
    def list_notifications(
        unread: bool | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        cursor: str | None = Query(default=None),
        principal: SessionPrincipal = Depends(require_principal),
    ) -> dict[str, Any]:
        clauses = ["tenant_id = %s", "(array_length(user_ids, 1) IS NULL OR %s = ANY(user_ids))"]
        params: list[Any] = [principal.tenant_id, principal.user_id]
        if unread is True:
            clauses.append("read_at IS NULL")
        elif unread is False:
            clauses.append("read_at IS NOT NULL")

        offset = int(cursor) if (cursor and cursor.isdigit()) else 0
        params.extend([limit + 1, offset])

        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            rows = conn.execute(
                f"""
                SELECT notification_id, kind, invoice_ids, title, body, read_at, created_at
                FROM core.notifications
                WHERE {' AND '.join(clauses)}
                ORDER BY created_at DESC, notification_id DESC
                LIMIT %s OFFSET %s
                """,
                params,
            ).fetchall()

        has_more = len(rows) > limit
        page = rows[:limit]
        return {
            "items": [
                {
                    "notification_id": r["notification_id"],
                    "kind": r["kind"],
                    "invoice_ids": list(r["invoice_ids"]),
                    "title": r["title"],
                    "body": r["body"],
                    "read_at": fmt_ts(r["read_at"]),
                    "created_at": fmt_ts(r["created_at"]),
                }
                for r in page
            ],
            "next_cursor": str(offset + limit) if has_more else None,
        }

    @app.post("/m/notifications/{notification_id}:read", status_code=204)
    def mark_notification_read(
        notification_id: str,
        principal: SessionPrincipal = Depends(require_principal),
    ) -> Response:
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            row = conn.execute(
                """
                SELECT read_at FROM core.notifications
                WHERE notification_id = %s AND tenant_id = %s
                  AND (array_length(user_ids, 1) IS NULL OR %s = ANY(user_ids))
                FOR UPDATE
                """,
                (notification_id, principal.tenant_id, principal.user_id),
            ).fetchone()
            if row is None:
                raise ProblemError(
                    404, "NOT_FOUND", "Notification not found", "Không tìm thấy thông báo."
                )
            if row["read_at"] is None:
                conn.execute(
                    "UPDATE core.notifications SET read_at = %s WHERE notification_id = %s",
                    (clk.now(), notification_id),
                )
        return Response(status_code=204)

    # ---- Demo Reset (mounted ONLY when DEMO_MODE=true) ----

    if cfg.demo_mode:

        @app.post("/m/demo:reset")
        def reset_demo(
            request: Request,
            body: merchant_models.DemoResetRequest | None = None,
            idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
            principal: SessionPrincipal = Depends(require_roles("owner")),
        ) -> JSONResponse:
            if not idempotency_key or len(idempotency_key) > 64:
                raise ProblemError(
                    400,
                    "VALIDATION_FAILED",
                    "Missing Idempotency-Key",
                    "Header Idempotency-Key là bắt buộc.",
                )
            # Reset DB using dedicated narrow demo_reset connection (I7: no migrator DSN on merchant-api)
            if admin_database is None:
                raise ProblemError(
                    503,
                    "SERVICE_MISCONFIGURED",
                    "Demo reset database not configured",
                    "DEMO_RESET_DATABASE_URL chưa được cấu hình.",
                )
            replay_key = (principal.tenant_id, principal.user_id, idempotency_key)
            if not demo_reset_lock.acquire(blocking=False):
                raise ProblemError(
                    409, "INVALID_STATE", "Demo reset running", "Đang khôi phục dữ liệu demo; chờ lần này xong rồi thử lại."
                )
            try:  # cache lookup and record stay inside the lock: one key never runs twice
                now_s = time.monotonic()
                for key in [k for k, (until, _) in demo_reset_done.items() if until < now_s]:
                    del demo_reset_done[key]
                if replay_key not in demo_reset_done:
                    demo_reset_done[replay_key] = (time.monotonic() + DEMO_RESET_REPLAY_SECONDS, _run_demo_reset())
                content = demo_reset_done[replay_key][1]
            finally:
                demo_reset_lock.release()
            return JSONResponse(status_code=200, content=content)

        # ponytail: per-process lock and replay memory; move both to the DB if merchant-api scales out.
        demo_reset_lock = threading.Lock()
        demo_reset_done: dict[tuple[str, str, str], tuple[float, dict[str, Any]]] = {}

        def _reseed_core() -> dict[str, Any]:
            """Truncate + reseed core in one transaction. core-worker may hold row locks on the tables (it keeps
            investigating seed invoices), so wait a bounded time for TRUNCATE's lock and retry on lock timeout
            or deadlock instead of failing the whole reset on the first click."""
            for attempt in range(1, cfg.demo_reset_core_attempts + 1):
                try:
                    with admin_database.connect() as conn:
                        conn.execute(f"SET LOCAL lock_timeout = {int(cfg.demo_reset_lock_timeout_ms)}")
                        return load_core_seed(conn, seed_dir=cfg.seed_dir, reset=True, living=True)
                except (psycopg.errors.LockNotAvailable, psycopg.errors.DeadlockDetected):
                    if attempt == cfg.demo_reset_core_attempts:
                        raise
                    logger.warning("Demo reset: core tables busy (attempt %s), retrying", attempt, exc_info=True)
                    time.sleep(0.2 * attempt)
            raise AssertionError("unreachable")

        def _run_demo_reset() -> dict[str, Any]:
            # Refuse in-flight payments before restoring sim, Gate, then core. Collection may replay
            # the morning batch during reset; SHA idempotency and the core transaction arbitrate it.
            try:
                gate_adapter.reset_demo(check_only=True)
            except UpstreamToolError as exc:
                if exc.code == "INVALID_STATE":
                    raise ProblemError(
                        409, "INVALID_STATE", "Payment in flight",
                        "Còn khoản chi đang chờ kết quả ngân hàng; chưa phần nào được đặt lại. Chờ khoản chi xong rồi thử lại.",
                    ) from exc
                raise _demo_reset_failed("Không kiểm được cổng thanh toán; chưa phần nào được đặt lại.") from exc
            try:
                sim_res = sim_adapter.reset_scenario(dataset="demo", seed=42, empty_inbox=True, living_demo=True)
            except UpstreamToolError as exc:
                raise _demo_reset_failed(
                    "Chưa rõ đã đặt lại hộp thư mô phỏng hay chưa; dữ liệu PayMatch và cổng thanh toán chưa bị đụng tới."
                    if _timed_out(exc) else
                    "Không đặt lại được thế giới mô phỏng (hộp thư, đồng hồ); chưa phần nào được đặt lại."
                ) from exc
            except Exception as exc:  # the call went out but the answer is unreadable
                raise _demo_reset_failed(
                    "Chưa rõ đã đặt lại hộp thư mô phỏng hay chưa; dữ liệu PayMatch và cổng thanh toán chưa bị đụng tới."
                ) from exc
            try:
                sim_counts = {k: int(v) for k, v in sim_res["counts"].items()}
                expected = len(json.loads((cfg.seed_dir.parent / "living_demo.json").read_text())["morning"])
                delivered = {key: sim_counts[key] for key in DEMO_RESET_EMPTY_SIM_COUNTS}
                leftover = int(
                    sim_counts["living_documents"] != expected
                    or delivered["delivered_inbox_messages"] + delivered["delivered_bills"] != expected
                )
            except Exception as exc:
                raise _demo_reset_failed(
                    "Chưa rõ đã đặt lại hộp thư mô phỏng hay chưa; dữ liệu PayMatch và cổng thanh toán chưa bị đụng tới."
                ) from exc
            if leftover:
                raise _demo_reset_failed(
                    "Lô chứng từ của thế giới mô phỏng chưa khớp dữ liệu khôi phục; cổng thanh toán và dữ liệu PayMatch chưa bị đụng tới."
                )
            try:
                gate_adapter.reset_demo()
            except UpstreamToolError as exc:
                if exc.code == "INVALID_STATE":  # a payment started between the check and the reset
                    raise ProblemError(
                        409, "INVALID_STATE", "Payment in flight",
                        "Đã làm trống hộp thư mô phỏng nhưng còn khoản chi đang chờ kết quả ngân hàng; "
                        "cổng thanh toán và dữ liệu PayMatch chưa bị đặt lại. Chờ khoản chi xong rồi thử lại.",
                    ) from exc
                raise _demo_reset_failed(
                    "Đã làm trống hộp thư mô phỏng nhưng chưa rõ cổng thanh toán đã được đặt lại hay chưa; "
                    "dữ liệu PayMatch chưa bị đụng tới." if _timed_out(exc) else
                    "Đã làm trống hộp thư mô phỏng nhưng không đặt lại được cổng thanh toán; "
                    "lệnh chi và dữ liệu PayMatch cũ vẫn còn."
                ) from exc
            try:
                counts = _reseed_core()
            except Exception as exc:
                logger.exception("Demo reset: core truncate + reseed failed")
                raise _demo_reset_failed(
                    "Đã đặt lại thế giới mô phỏng và cổng thanh toán nhưng không đặt lại được dữ liệu PayMatch "
                    "(hóa đơn, hội thoại cũ vẫn còn)."
                ) from exc
            if "scenarios" in sim_counts:
                counts["scenarios"] = sim_counts["scenarios"]
            return {"reset_at": fmt_ts(clk.now()), "counts": counts}

    from core.entrypoints.merchant_money import install_money_routes
    install_money_routes(app, settings=cfg, database=database, gate=gate_adapter, sim=sim_adapter, clock=clk, require_roles=require_roles)

    from core.entrypoints.merchant_analysis import install_analysis_routes
    install_analysis_routes(app, database=database, clock=clk, security_clock=sec_clk, settings=cfg, require_roles=require_roles)

    from core.entrypoints.merchant_memory import install_memory_routes
    install_memory_routes(app, database=database, clock=clk, settings=cfg, require_roles=require_roles)

    return app


DEMO_RESET_REPLAY_SECONDS = 600
DEMO_RESET_EMPTY_SIM_COUNTS = ("delivered_inbox_messages", "delivered_bills", "delivered_chat_messages")


def _timed_out(exc: BaseException) -> bool:
    return isinstance(exc, UpstreamToolError) and exc.code == "UPSTREAM_TIMEOUT"


def _demo_reset_failed(detail: str) -> ProblemError:
    return ProblemError(503, "UPSTREAM_UNAVAILABLE", "Demo reset incomplete", f"{detail} Hãy thử lại.")


def main() -> None:
    cfg = CoreSettings.from_env()
    uvicorn.run(create_merchant_app(cfg), host="0.0.0.0", port=cfg.merchant_port)


if __name__ == "__main__":
    main()
