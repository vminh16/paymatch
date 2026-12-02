"""Live scope checks and verified conversation focus for question jobs."""

from typing import Any

import psycopg

from core.merchant.application.order_context import purchase_order_visible
from core.merchant.domain.question_context import cited_document_rows, question_text, resolve_question
from core.shared.errors import ProblemError


_ROLE_RANK = {"store_manager": 0, "accountant": 1, "owner": 2}


def question_stores(scope: dict[str, Any]) -> list[str] | None:
    return scope.get("store_ids", []) if scope["role"] == "store_manager" else None


def scope_contains(current: dict[str, Any] | None, captured: dict[str, Any] | None) -> bool:
    if current is None or captured is None or _ROLE_RANK[current["role"]] < _ROLE_RANK[captured["role"]]:
        return False
    current_stores = question_stores(current)
    return current_stores is None or set(question_stores(captured) or []) <= set(current_stores)


def current_question_user(
    conn: psycopg.Connection, tenant_id: str, user_id: str, *, lock: bool = False,
) -> dict[str, Any] | None:
    return conn.execute(
        "SELECT role, store_ids FROM core.users WHERE tenant_id = %s AND user_id = %s" + (" FOR SHARE" if lock else ""),
        (tenant_id, user_id),
    ).fetchone()


def context_enabled(job: dict[str, Any]) -> bool:
    return job["task_type"] == "question" and job["subject"].get("question_context_enabled") is True


def question_scope_current(conn: psycopg.Connection, job: dict[str, Any]) -> bool:
    if not context_enabled(job):
        return True
    subject = job["subject"]
    user = conn.execute(
        """
        SELECT u.role, u.store_ids FROM core.conversations c
        JOIN core.users u ON u.tenant_id = c.tenant_id AND u.user_id = c.user_id
        WHERE c.tenant_id = %s AND c.conversation_id = %s
        """,
        (job["tenant_id"], subject["conversation_id"]),
    ).fetchone()
    return scope_contains(user, subject.get("user"))


def require_question_scope(conn: psycopg.Connection, job: dict[str, Any]) -> None:
    if not question_scope_current(conn, job):
        raise ProblemError(403, "FORBIDDEN", "Question scope changed", "Quyền đọc đã thay đổi. Hãy gửi câu hỏi mới.")


def invoice_visible(
    conn: psycopg.Connection, tenant_id: str, invoice_id: str | None, store_ids: list[str] | None,
) -> bool:
    if not invoice_id:
        return False
    row = conn.execute(
        "SELECT store_id FROM core.invoices WHERE tenant_id = %s AND invoice_id = %s", (tenant_id, invoice_id)
    ).fetchone()
    return row is not None and (store_ids is None or row["store_id"] in store_ids)


def _visible(conn: psycopg.Connection, job: dict[str, Any], ref: dict[str, str]) -> bool:
    check = invoice_visible if ref["kind"] == "invoice" else purchase_order_visible
    return check(conn, job["tenant_id"], ref["id"], question_stores(job["subject"]["user"]))


def question_focus(
    conn: psycopg.Connection, job: dict[str, Any],
) -> tuple[str, dict[str, str] | None]:
    if not question_scope_current(conn, job):
        return "needs_clarification", None
    subject = job["subject"]
    messages = subject.get("messages", [])
    attached = None
    for kind, key in (("invoice", "invoice_id"), ("purchase_order", "purchase_order_id")):
        if subject.get(key):
            attached = {"kind": kind, "id": subject[key]}
            break
    selected_turn = next((m for m in reversed(messages) if m["role"] == "assistant"), {})
    resolution, ref = resolve_question(question_text(messages), selected_turn.get("turn_refs") or [], attached)
    if ref and not _visible(conn, job, ref):
        return "needs_clarification", None
    return resolution, ref


def verified_turn_refs(
    conn: psycopg.Connection,
    job: dict[str, Any],
    calls: list[dict[str, Any]],
    citations: list[dict[str, Any]],
    focus: dict[str, str] | None,
    max_refs: int,
) -> list[dict[str, str]]:
    if focus:
        return [focus]
    trusted = {c["tool_call_id"]: c for c in calls if c["provenance"] == "trusted" and c["error"] is None}
    refs: list[dict[str, str]] = []
    for citation in citations:
        call = trusted.get(citation["tool_call_id"])
        if not call:
            continue
        for kind, doc_id in cited_document_rows(call, citation["values"]):
            ref = {"kind": kind, "id": doc_id}
            if ref not in refs and _visible(conn, job, ref):
                refs.append(ref)
            if len(refs) >= max_refs:
                return refs
    return refs


def visible_turn_refs(
    conn: psycopg.Connection, job: dict[str, Any], refs: list[dict[str, str]],
) -> list[dict[str, str]]:
    return [ref for ref in refs if _visible(conn, job, ref)]
