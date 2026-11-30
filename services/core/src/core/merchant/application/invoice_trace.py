"""Read existing Core records and Gate resources; no writes or model calls."""
from core.merchant.domain.invoice_trace import project_trace
from core.shared.errors import ProblemError
from core.tools.ports import UpstreamToolError


def invoice_trace(conn, *, tenant_id, invoice, gate):
    invoice_id = invoice['invoice_id']
    params = (tenant_id, invoice_id)
    records = {}
    for table, key in (('jobs', 'job_id'), ('findings', 'finding_id')):
        records[table] = conn.execute(
            f'SELECT * FROM core.{table} WHERE tenant_id = %s AND invoice_id = %s ORDER BY created_at, {key}', params
        ).fetchall()
    records['tool_calls'] = conn.execute(
        "SELECT t.* FROM core.tool_calls t JOIN core.jobs j ON j.job_id=t.job_id AND j.tenant_id=t.tenant_id "
        "WHERE t.tenant_id=%s AND j.invoice_id=%s AND j.task_type='investigate_invoice' ORDER BY t.created_at, t.tool_call_id", params
    ).fetchall()
    records['users'] = conn.execute('SELECT user_id, name FROM core.users WHERE tenant_id=%s', (tenant_id,)).fetchall()
    records['invoice_documents'] = conn.execute(
        'SELECT filename, received_at FROM core.invoice_documents WHERE tenant_id=%s AND document_id=%s',
        (tenant_id, invoice['document_id']),
    ).fetchall()
    records['approvals'] = conn.execute(
        'SELECT * FROM core.approvals WHERE tenant_id=%s AND (invoice_id=%s OR source_invoice_id=%s) ORDER BY created_at, approval_id',
        (tenant_id, invoice_id, invoice_id),
    ).fetchall()
    records['vendor_verifications'] = conn.execute(
        "SELECT * FROM core.vendor_verifications WHERE tenant_id=%s AND origin->>'kind'='invoice' AND origin->>'ref_id'=%s ORDER BY created_at, verification_id", params
    ).fetchall()
    records['audit_events'] = conn.execute(
        "SELECT * FROM core.audit_events WHERE tenant_id=%s AND resource_type='invoice' AND resource_id=%s ORDER BY created_at, audit_id", params
    ).fetchall()
    records['outbox'] = conn.execute(
        "SELECT * FROM core.outbox WHERE tenant_id=%s AND data->>'invoice_id'=%s ORDER BY seq", params
    ).fetchall()
    links = conn.execute('SELECT * FROM core.payment_intent_links WHERE tenant_id=%s AND invoice_id=%s ORDER BY created_at, payment_intent_id', params).fetchall()
    escrow_links = conn.execute(
        'SELECT * FROM core.escrow_links WHERE tenant_id=%s AND purchase_order_id=%s ORDER BY created_at, escrow_id',
        (tenant_id, invoice.get('purchase_order_id')),
    ).fetchall()
    records['intents'], records['escrows'] = [], []
    try:
        for link in links:
            intent = gate.get_intent(payment_intent_id=link['payment_intent_id'])
            if intent is None or intent.get('tenant_id') != tenant_id or intent.get('invoice_id') != invoice_id:
                raise UpstreamToolError('UPSTREAM_UNAVAILABLE', 'Missing linked intent')
            records['intents'].append(intent)
        for link in escrow_links:
            escrow = gate.get_escrow(escrow_id=link['escrow_id'])
            if escrow is None or escrow.get('purchase_order_id') != invoice.get('purchase_order_id'):
                raise UpstreamToolError('UPSTREAM_UNAVAILABLE', 'Missing linked escrow')
            records['escrows'].append(escrow)
    except UpstreamToolError as exc:
        raise ProblemError(503, 'UPSTREAM_UNAVAILABLE', 'Trace unavailable', 'Không tải được truy vết hóa đơn. Vui lòng thử lại.') from exc
    return {'items': project_trace(invoice, records)}
