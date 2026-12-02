"""Merchant HTTP routes for Phase 2 E1 bot memory store and proposal approval."""

from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Any

from fastapi import Depends, Header, Query, Request
from fastapi.responses import JSONResponse
from paymatch_contracts import merchant as models

from core.merchant.application.memory import (
    approve_memory_proposal,
    create_bot_memory,
    create_memory_proposal,
    get_bot_memory_detail,
    list_bot_memories,
    list_memory_proposals,
    reject_memory_proposal,
    revoke_bot_memory,
    update_bot_memory,
)
from core.merchant.application.question_context import current_question_user, scope_contains
from core.shared.errors import ProblemError


def install_memory_routes(app: Any, *, database: Any, clock: Any, settings: Any, require_roles: Any) -> None:
    """Mount /m/bots/{bot_id}/memories* and /memory-proposals* only when MEMORY_ENABLED=true."""
    if not settings.memory_enabled:
        return

    from core.entrypoints.merchant_api import (
        _check_idempotency,
        _lock_operational_idempotency,
        _store_idempotency,
    )

    owner_or_accountant = require_roles("owner", "accountant")
    owner_only = require_roles("owner")

    def _idem_payload(principal: Any, body: Any) -> str:
        return json.dumps([principal.user_id, body.model_dump(mode="json")], sort_keys=True)

    @contextmanager
    def _memory_connection(principal: Any):
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            current = current_question_user(conn, principal.tenant_id, principal.user_id, lock=True)
            captured = {"role": principal.role, "store_ids": list(principal.store_ids)}
            if not scope_contains(current, captured):
                raise ProblemError(403, "FORBIDDEN", "Memory access changed", "Quyền đọc hoặc quản lý ghi nhớ đã thay đổi.")
            yield conn

    @app.get("/m/bots/{bot_id}/memories", response_model=models.BotMemoryListResponse)
    def get_bot_memories(
        bot_id: str,
        status: models.BotMemoryStatus | None = Query(default=None),
        subject_type: models.MemorySubjectType | None = Query(default=None),
        subject_id: str | None = Query(default=None),
        limit: int | None = Query(default=None, ge=1),
        cursor: str | None = Query(default=None),
        principal: Any = Depends(owner_or_accountant),
    ) -> dict[str, Any]:
        now = clock.now()
        with _memory_connection(principal) as conn:
            return list_bot_memories(
                conn,
                tenant_id=principal.tenant_id,
                bot_id=bot_id,
                now=now,
                settings=settings,
                status=status.value if status is not None else None,
                subject_type=subject_type.value if subject_type is not None else None,
                subject_id=subject_id,
                limit=limit,
                cursor=cursor,
            )

    @app.post("/m/bots/{bot_id}/memories", status_code=201, response_model=models.BotMemory)
    def post_bot_memory(
        bot_id: str,
        body: models.CreateBotMemoryRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: Any = Depends(owner_only),
    ) -> JSONResponse:
        now = clock.now()
        with _memory_connection(principal) as conn:
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, _idem_payload(principal, body))
            if cached := _check_idempotency(conn, **idem):
                return JSONResponse(status_code=cached[0], content=cached[1], headers={"ETag": cached[1]["etag"]})
            created = create_bot_memory(
                conn,
                tenant_id=principal.tenant_id,
                bot_id=bot_id,
                actor_user_id=principal.user_id,
                subject_type=body.subject_type.value,
                subject_id=body.subject_id,
                content=body.content,
                ttl_days=body.ttl_days,
                supersedes_memory_id=body.supersedes_memory_id,
                now=now,
                settings=settings,
            )
            _store_idempotency(conn, **idem, status_code=201, response_body=created, now=now)
        return JSONResponse(status_code=201, content=created, headers={"ETag": created["etag"]})

    @app.get("/m/bots/{bot_id}/memories/{memory_id}", response_model=models.BotMemoryDetail)
    def get_bot_memory(
        bot_id: str,
        memory_id: str,
        principal: Any = Depends(owner_or_accountant),
    ) -> JSONResponse:
        now = clock.now()
        with _memory_connection(principal) as conn:
            detail = get_bot_memory_detail(
                conn,
                tenant_id=principal.tenant_id,
                bot_id=bot_id,
                memory_id=memory_id,
                now=now,
            )
        return JSONResponse(status_code=200, content=detail, headers={"ETag": detail["etag"]})

    @app.patch("/m/bots/{bot_id}/memories/{memory_id}", response_model=models.BotMemoryDetail)
    def patch_bot_memory(
        bot_id: str,
        memory_id: str,
        body: models.UpdateBotMemoryRequest,
        request: Request,
        if_match: str | None = Header(default=None, alias="If-Match"),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: Any = Depends(owner_only),
    ) -> JSONResponse:
        now = clock.now()
        with _memory_connection(principal) as conn:
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, _idem_payload(principal, body))
            idem["method"] = "PATCH"
            if cached := _check_idempotency(conn, **idem):
                return JSONResponse(status_code=cached[0], content=cached[1], headers={"ETag": cached[1]["etag"]})
            updated = update_bot_memory(
                conn,
                tenant_id=principal.tenant_id,
                bot_id=bot_id,
                memory_id=memory_id,
                actor_user_id=principal.user_id,
                if_match=if_match,
                content=body.content,
                ttl_days=body.ttl_days,
                note=body.note,
                now=now,
                settings=settings,
            )
            _store_idempotency(conn, **idem, status_code=200, response_body=updated, now=now)
        return JSONResponse(status_code=200, content=updated, headers={"ETag": updated["etag"]})

    @app.post("/m/bots/{bot_id}/memories/{memory_id}:revoke", response_model=models.BotMemory)
    def post_revoke_bot_memory(
        bot_id: str,
        memory_id: str,
        body: models.RevokeBotMemoryRequest,
        request: Request,
        if_match: str | None = Header(default=None, alias="If-Match"),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: Any = Depends(owner_only),
    ) -> JSONResponse:
        now = clock.now()
        with _memory_connection(principal) as conn:
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, _idem_payload(principal, body))
            if cached := _check_idempotency(conn, **idem):
                return JSONResponse(status_code=cached[0], content=cached[1], headers={"ETag": cached[1]["etag"]})
            revoked = revoke_bot_memory(
                conn,
                tenant_id=principal.tenant_id,
                bot_id=bot_id,
                memory_id=memory_id,
                actor_user_id=principal.user_id,
                if_match=if_match,
                reason=body.reason,
                now=now,
            )
            _store_idempotency(conn, **idem, status_code=200, response_body=revoked, now=now)
        return JSONResponse(status_code=200, content=revoked, headers={"ETag": revoked["etag"]})

    @app.get("/m/bots/{bot_id}/memory-proposals", response_model=models.MemoryProposalListResponse)
    def get_memory_proposals(
        bot_id: str,
        status: models.MemoryProposalStatus | None = Query(default=None),
        subject_type: models.MemorySubjectType | None = Query(default=None),
        subject_id: str | None = Query(default=None),
        limit: int | None = Query(default=None, ge=1),
        cursor: str | None = Query(default=None),
        principal: Any = Depends(owner_or_accountant),
    ) -> dict[str, Any]:
        now = clock.now()
        with _memory_connection(principal) as conn:
            return list_memory_proposals(
                conn,
                tenant_id=principal.tenant_id,
                bot_id=bot_id,
                now=now,
                settings=settings,
                status=status.value if status is not None else None,
                subject_type=subject_type.value if subject_type is not None else None,
                subject_id=subject_id,
                limit=limit,
                cursor=cursor,
            )

    @app.post("/m/bots/{bot_id}/memory-proposals", status_code=201, response_model=models.MemoryProposal)
    def post_memory_proposal(
        bot_id: str,
        body: models.CreateMemoryProposalRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: Any = Depends(owner_or_accountant),
    ) -> JSONResponse:
        now = clock.now()
        with _memory_connection(principal) as conn:
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, _idem_payload(principal, body))
            if cached := _check_idempotency(conn, **idem):
                return JSONResponse(status_code=cached[0], content=cached[1], headers={"ETag": cached[1]["etag"]})
            created = create_memory_proposal(
                conn,
                tenant_id=principal.tenant_id,
                bot_id=bot_id,
                actor_user_id=principal.user_id,
                subject_type=body.subject_type.value,
                subject_id=body.subject_id,
                content=body.content,
                ttl_days=body.ttl_days,
                supersedes_memory_id=body.supersedes_memory_id,
                now=now,
                settings=settings,
            )
            _store_idempotency(conn, **idem, status_code=201, response_body=created, now=now)
        return JSONResponse(status_code=201, content=created, headers={"ETag": created["etag"]})

    @app.post(
        "/m/bots/{bot_id}/memory-proposals/{proposal_id}:approve",
        response_model=models.MemoryProposalDecisionResponse,
    )
    def post_approve_memory_proposal(
        bot_id: str,
        proposal_id: str,
        body: models.ApproveMemoryProposalRequest,
        request: Request,
        if_match: str | None = Header(default=None, alias="If-Match"),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: Any = Depends(owner_only),
    ) -> JSONResponse:
        now = clock.now()
        with _memory_connection(principal) as conn:
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, _idem_payload(principal, body))
            if cached := _check_idempotency(conn, **idem):
                return JSONResponse(
                    status_code=cached[0],
                    content=cached[1],
                    headers={"ETag": cached[1]["proposal"]["etag"]},
                )
            decided = approve_memory_proposal(
                conn,
                tenant_id=principal.tenant_id,
                bot_id=bot_id,
                proposal_id=proposal_id,
                actor_user_id=principal.user_id,
                if_match=if_match,
                ttl_days=body.ttl_days,
                note=body.note,
                now=now,
                settings=settings,
            )
            _store_idempotency(conn, **idem, status_code=200, response_body=decided, now=now)
        return JSONResponse(
            status_code=200,
            content=decided,
            headers={"ETag": decided["proposal"]["etag"]},
        )

    @app.post(
        "/m/bots/{bot_id}/memory-proposals/{proposal_id}:reject",
        response_model=models.MemoryProposalDecisionResponse,
    )
    def post_reject_memory_proposal(
        bot_id: str,
        proposal_id: str,
        body: models.RejectMemoryProposalRequest,
        request: Request,
        if_match: str | None = Header(default=None, alias="If-Match"),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: Any = Depends(owner_only),
    ) -> JSONResponse:
        now = clock.now()
        with _memory_connection(principal) as conn:
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, _idem_payload(principal, body))
            if cached := _check_idempotency(conn, **idem):
                return JSONResponse(
                    status_code=cached[0],
                    content=cached[1],
                    headers={"ETag": cached[1]["proposal"]["etag"]},
                )
            decided = reject_memory_proposal(
                conn,
                tenant_id=principal.tenant_id,
                bot_id=bot_id,
                proposal_id=proposal_id,
                actor_user_id=principal.user_id,
                if_match=if_match,
                note=body.note,
                now=now,
            )
            _store_idempotency(conn, **idem, status_code=200, response_body=decided, now=now)
        return JSONResponse(
            status_code=200,
            content=decided,
            headers={"ETag": decided["proposal"]["etag"]},
        )
