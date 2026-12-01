"""Read a conversation's stored membership against authoritative invoice/job state."""
from core.merchant.domain.bulk_approval import bulk_exclusion
from core.merchant.domain.analysis import analysis_proposal, analysis_row


def new_invoices(conn, tenant_id: str, *, lock: bool = False) -> list[dict]:
    return conn.execute(
        "SELECT * FROM core.invoices WHERE tenant_id = %s AND status = 'new' ORDER BY invoice_id"
        + (' FOR UPDATE' if lock else ''), (tenant_id,),
    ).fetchall()


def conversation_analysis(conn, conversation: dict, *, role: str, has_questions: bool) -> dict:
    tenant = conversation['tenant_id']
    records = conversation.get('analysis_batches') or []
    members = [m for b in records for m in b['members']]
    ids = [m['invoice_id'] for m in members]
    jobs = {}
    invoices = {}
    if ids:
        invoices = {i['invoice_id']: i for i in conn.execute(
            """SELECT i.*, v.name AS vendor_name,
                (SELECT a.method FROM core.approvals a WHERE a.tenant_id = i.tenant_id AND a.invoice_id = i.invoice_id
                 ORDER BY a.created_at DESC, a.approval_id DESC LIMIT 1) AS approval_method,
                EXISTS (SELECT 1 FROM core.escrow_links l WHERE l.tenant_id = i.tenant_id
                    AND l.purchase_order_id = i.purchase_order_id AND l.status = 'held') AS has_held_escrow,
                (SELECT mode FROM core.mandates WHERE tenant_id = i.tenant_id ORDER BY version DESC LIMIT 1) AS mandate_mode
            FROM core.invoices i LEFT JOIN core.vendors v ON v.tenant_id = i.tenant_id AND v.vendor_id = i.vendor_id
            WHERE i.tenant_id = %s AND i.invoice_id = ANY(%s)""", (tenant, ids),
        ).fetchall()}
        jobs = {j['job_id']: j for j in conn.execute(
            'SELECT * FROM core.jobs WHERE tenant_id = %s AND job_id = ANY(%s)',
            (tenant, [m['job_id'] for m in members]),
        ).fetchall()}
    mandate = conn.execute(
        'SELECT * FROM core.mandates WHERE tenant_id = %s ORDER BY version DESC LIMIT 1', (tenant,),
    ).fetchone() if ids else None
    batches = []
    for record in records:
        rows = [analysis_row(invoices[m['invoice_id']], jobs[m['job_id']], role) for m in record['members']]
        candidates = [m['invoice_id'] for m in record['members']
                      if jobs[m['job_id']]['status'] == 'completed'
                      and bulk_exclusion(invoices[m['invoice_id']], mandate) is None]
        batches.append(dict(bulk_candidate_invoice_ids=candidates, batch_id=record['batch_id'], created_at=record['created_at'], rows=rows,
                            total_count=len(rows), completed_count=sum(r['job_status'] in {'completed', 'failed'} for r in rows)))
    context = conversation.get('context') or {}
    coordinator = not any(context.get(k) for k in ('invoice_id', 'purchase_order_id')) and context.get('bot_id') in (None, 'chief-accountant')
    proposal = analysis_proposal(new_invoices(conn, tenant)) if coordinator and has_questions and conversation['status'] == 'open' else None
    return dict(proposal=proposal, batches=batches)
