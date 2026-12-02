"""Approved reference reads and proposal materialization for agent jobs."""

import re
from datetime import datetime
from typing import Any

import psycopg
from paymatch_contracts import MemoryProposalInput
from psycopg.types.json import Jsonb

from core.merchant.application.serializers import fmt_ts
from core.merchant.domain.memory import compute_expires_at, validate_memory_content
from core.shared.config import CoreSettings
from core.shared.ids import new_id


_SENSITIVE = re.compile(r"\d(?:[\s().-]*\d){5}|[\w.+-]+@[\w.-]+\.[\w-]+|(?:https?://|<[^>]+>)", re.I)


def prepare_finding_proposals(
    proposals: list[MemoryProposalInput],
    evidence: list[dict[str, Any]],
    calls: dict[str, dict[str, Any]],
    cfg: CoreSettings,
) -> list[dict[str, Any]]:
    verified = {item["tool_call_id"] for item in evidence}
    clean = []
    for proposal in proposals:
        ids = list(dict.fromkeys(proposal.tool_call_ids))
        if not ids or any(
            tcl not in verified or calls[tcl]["error"] is not None or calls[tcl]["tool_id"] == "bot_memory"
            for tcl in ids
        ):
            continue
        try:
            content, content_hash = validate_memory_content(proposal.content, max_chars=cfg.memory_max_content_chars)
        except ValueError:
            continue
        if not _SENSITIVE.search(content):
            clean.append({
                "subject_type": proposal.subject_type.value, "content": content,
                "content_hash": content_hash, "tool_call_ids": ids,
            })
    return clean


def enqueue_finding_proposals(
    conn: psycopg.Connection, job: dict[str, Any], now: datetime, cfg: CoreSettings,
) -> None:
    findings = conn.execute(
        """
        SELECT f.finding_id, f.bot_id, f.memory_proposals, i.vendor_id, i.store_id
        FROM core.findings f JOIN core.invoices i ON (f.tenant_id, f.invoice_id) = (i.tenant_id, i.invoice_id)
        WHERE f.tenant_id = %s AND f.job_id = %s AND f.attempt = %s AND NOT f.superseded
          AND f.memory_proposals <> '[]'::jsonb
          AND EXISTS (
              SELECT FROM control.bot_definitions b WHERE b.bot_id = f.bot_id AND b.tenant_id IN ('', f.tenant_id)
                AND b.enabled AND NOT b.archived
          )
        """,
        (job["tenant_id"], job["job_id"], job["attempt"]),
    ).fetchall()
    for row in findings:
        for proposal in row["memory_proposals"]:
            _enqueue_finding_proposal(conn, job, row, proposal, now, cfg.memory_proposal_ttl_days)


def _enqueue_finding_proposal(
    conn: psycopg.Connection,
    job: dict[str, Any],
    finding: dict[str, Any],
    proposal: dict[str, Any],
    now: datetime,
    ttl_days: int,
) -> None:
    kind = proposal["subject_type"]
    vendor_id = finding["vendor_id"] if kind == "vendor" else None
    store_id = finding["store_id"] if kind == "store" else None
    subject_id = vendor_id or store_id
    if not subject_id:
        return
    tenant_id, bot_id = job["tenant_id"], finding["bot_id"]
    key = (tenant_id, bot_id, kind, subject_id, proposal["content_hash"])
    conn.execute(
        """
        UPDATE core.memory_proposals SET status = 'expired', version = version + 1, updated_at = %s
        WHERE (tenant_id, bot_id, subject_type, subject_id, content_hash) = (%s, %s, %s, %s, %s)
          AND status = 'pending' AND expires_at <= %s
        """, (now, *key, now),
    )
    refs = [
        {"label": "Bằng chứng đã đối chiếu", "finding_id": finding["finding_id"], "tool_call_id": ref}
        for ref in proposal["tool_call_ids"]
    ]
    inserted = conn.execute(
        """
        INSERT INTO core.memory_proposals (
            proposal_id, tenant_id, bot_id, subject_type, subject_id, content_hash, vendor_id, store_id, content,
            provenance, source_kind, source_finding_id, source_job_id, source_attempt, source_evidence_refs,
            proposed_by_type, proposed_by_id, expires_at, created_at, updated_at
        )
        SELECT %s, %s, %s, %s, %s, %s, %s, %s, %s, 'untrusted', 'finding_proposal', %s, %s, %s, %s,
               'bot', %s, %s, %s, %s
        WHERE NOT EXISTS (
            SELECT FROM core.bot_memories
            WHERE (tenant_id, bot_id, subject_type, subject_id, content_hash) = (%s, %s, %s, %s, %s)
              AND status = 'active' AND expires_at > %s
        )
        ON CONFLICT (tenant_id, bot_id, subject_type, subject_id, content_hash) WHERE status = 'pending'
        DO NOTHING RETURNING proposal_id
        """,
        (
            new_id("mpr"), *key, vendor_id, store_id, proposal["content"],
            finding["finding_id"], job["job_id"], job["attempt"], Jsonb(refs),
            bot_id, compute_expires_at(now, ttl_days), now, now, *key, now,
        ),
    ).fetchone()
    if inserted:
        conn.execute(
            """
            INSERT INTO core.audit_events (audit_id, tenant_id, actor_type, actor_id, action,
                                          resource_type, resource_id, data, created_at)
            VALUES (%s, %s, 'bot', %s, 'memory_proposal.created', 'memory_proposal', %s, %s, %s)
            """,
            (new_id("aud"), tenant_id, bot_id, inserted["proposal_id"], Jsonb({
                "subject_type": kind, "subject_id": subject_id, "source_finding_id": finding["finding_id"],
            }), now),
        )


def memory_references(
    conn: psycopg.Connection,
    *,
    tenant_id: str,
    now: datetime,
    limit: int,
    bot_ids: list[str] | None = None,
    vendor_id: str | None = None,
    store_id: str | None = None,
    allowed_stores: list[str] | None = None,
    memory_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT m.memory_id, m.bot_id, m.subject_type, m.subject_id, m.content, m.expires_at
        FROM core.bot_memories m
        WHERE m.tenant_id = %s AND m.status = 'active' AND m.expires_at > %s
          AND (m.vendor_id = %s OR m.store_id = %s OR m.memory_id = ANY(%s))
          AND (%s::text[] IS NULL OR m.bot_id = ANY(%s))
          AND (%s::text[] IS NULL OR m.store_id = ANY(%s))
          AND EXISTS (
              SELECT FROM control.bot_definitions b WHERE b.bot_id = m.bot_id AND b.tenant_id IN ('', m.tenant_id)
                AND b.enabled AND NOT b.archived
          )
        ORDER BY m.seq DESC LIMIT %s
        """,
        (tenant_id, now, vendor_id, store_id, memory_ids, bot_ids, bot_ids, allowed_stores, allowed_stores, limit),
    ).fetchall()
    return [{**row, "provenance": "untrusted", "expires_at": fmt_ts(row["expires_at"])} for row in rows]
