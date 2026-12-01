"""Restore committed demo records; called only by demo bootstrap/reset, never business flows."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb
from paymatch_hashing import intent_hash_invoice

from core.ingest.domain.einvoice import parse_einvoice
from core.ingest.application.ingest_invoice import _serialize_untrusted, _match_store_id, _default_store_id
from core.risk.domain.aggregation import compute_finding_severity


def _insert(conn, table, row):
    conn.execute(
        sql.SQL('INSERT INTO core.{} ({}) VALUES ({}) ON CONFLICT DO NOTHING').format(
            sql.Identifier(table), sql.SQL(',').join(map(sql.Identifier, row)),
            sql.SQL(',').join(sql.Placeholder() for _ in row),
        ), tuple(Jsonb(v) if isinstance(v, dict) else v for v in row.values()),
    )


def load_living_demo(conn: psycopg.Connection, dataset_dir: Path) -> dict[str, int]:
    """Idempotent, atomic restore using the owning core tables and code severity floors."""
    path = dataset_dir / 'living_demo.json'
    if not path.is_file():
        return {}
    data = json.loads(path.read_text())
    tenants = json.loads((dataset_dir / 'core_seed/tenant_and_stores.json').read_text())
    with conn.transaction():
        for tenant in tenants['tenants']:
            conn.execute('UPDATE core.tenants SET auto_investigate=%s WHERE tenant_id=%s',
                         (data['spec']['auto_investigate'], tenant['tenant_id']))
            conn.execute("UPDATE core.mandates SET created_at=%s, signed=jsonb_set(signed, '{at}', to_jsonb(%s::text)) WHERE tenant_id=%s",
                         (data['spec']['mandate_effective_at'], data['spec']['mandate_effective_at'], tenant['tenant_id']))
        for historical, rows in ((True, data['history']), (False, data['morning'])):
            for row in rows:
                _load_invoice(conn, dataset_dir, row, historical=historical)
        _load_approval_batches(conn, dataset_dir, data["history"])
    return dict(history_invoices=len(data['history']), collected_invoices=len(data['morning']))


def _load_invoice(conn, dataset_dir, row, *, historical):
    raw = (dataset_dir / row['file_path']).read_bytes()
    parsed = parse_einvoice(raw)
    sha = hashlib.sha256(raw).hexdigest()
    tid, iid = row['tenant_id'], row['invoice_id']
    stamp = row['recorded_at']
    codes = row.get('reason_codes', [])
    severity = compute_finding_severity('green', codes) if historical else None
    status = ('rejected' if severity == 'red' else 'paid') if historical else 'new'
    vendor = conn.execute('SELECT vendor_id, category FROM core.vendors WHERE tenant_id=%s AND tax_id=%s', (tid, parsed.seller_tax_id)).fetchone()
    store_id = _match_store_id(conn, tenant_id=tid, store_id_hint=row['store_id'], parsed=parsed) or _default_store_id(conn, tid)
    purchase_order_id = None
    if historical and vendor and vendor['category'] != 'utility':
        purchase_order_id = 'po_' + iid[4:]
        _insert(conn, 'purchase_orders', dict(
            purchase_order_id=purchase_order_id, tenant_id=tid, vendor_id=vendor['vendor_id'], store_id=store_id,
            lines=Jsonb([dict(sku=line.item_code.text if line.item_code else '', quantity=line.quantity, unit_price=line.unit_price) for line in parsed.lines]),
            total_vnd=parsed.total_vnd, status='received' if codes == ['OK'] else 'open',
            created_by=row['owner_id'], created_at=stamp,
        ))
        if codes == ['OK']:
            _insert(conn, 'goods_receipts', dict(
                goods_receipt_id='grn_' + iid[4:], tenant_id=tid, purchase_order_id=purchase_order_id,
                store_id=store_id, lines=Jsonb([dict(sku=line.item_code.text if line.item_code else '', quantity_received=line.quantity) for line in parsed.lines]),
                confirmed_by=row['owner_id'], confirmed_at=stamp,
            ))
    _insert(conn, 'invoice_documents', dict(document_id=row['document_id'], tenant_id=tid, format='xml', sha256=sha, raw_bytes=raw,
                                           content_type='application/xml', filename=f"{row['bill']['bill_id']}.xml" if row.get('bill') else Path(row['file_path']).name, received_at=stamp))
    _insert(conn, 'invoices', dict(invoice_id=iid, tenant_id=tid, document_id=row['document_id'], document_sha256=sha,
                                  store_id=store_id, purchase_order_id=purchase_order_id, vendor_id=vendor['vendor_id'] if vendor else None,
                                  seller_tax_id=parsed.seller_tax_id, buyer_tax_id=parsed.buyer_tax_id,
                                  symbol=parsed.symbol, number=parsed.number, number_norm=str(int(parsed.number)),
                                  issued_on=parsed.issued_on, due_on=row['due_on'],
                                  invoice_type='utility' if row['source'] == 'bill_pay' else 'software' if vendor and vendor['category'] == 'software_ops' else 'goods',
                                  source=row['source'], subtotal_vnd=parsed.subtotal_vnd, vat_total_vnd=parsed.vat_total_vnd,
                                  total_vnd=parsed.total_vnd, status=status, severity=severity, reason_codes=codes,
                                  vat_breakdown=Jsonb([asdict(v) for v in parsed.vat_breakdown]),
                                  tax_authority_code=parsed.tax_authority_code, einvoice_provider_tax_id=parsed.einvoice_provider_tax_id,
                                  untrusted=_serialize_untrusted(parsed),
                                  created_at=stamp, updated_at=stamp))
    for line in parsed.lines:
        def untrusted(field):
            return dict(text=field.text, provenance='untrusted', source=field.source) if field else None
        _insert(conn, 'invoice_lines', dict(line_id='lin_' + hashlib.sha256(f'{iid}:{line.position}'.encode()).hexdigest()[:26].upper(), invoice_id=iid, tenant_id=tid,
                                          position=line.position, kind=line.kind, item_code=untrusted(line.item_code),
                                          name=untrusted(line.name), unit=untrusted(line.unit), quantity=line.quantity,
                                          unit_price=line.unit_price, amount_vnd=line.amount_vnd, vat_rate=line.vat_rate,
                                          arithmetic_ok=line.arithmetic_ok))
    message = row.get('message')
    if message:
        _insert(conn, 'invoice_messages', dict(message_id=message['message_id'], invoice_id=iid, tenant_id=tid,
                                              channel='email', external_message_id=message['message_id'], from_address=message['from'],
                                              subject=message['subject'], body=dict(text=message['body_text'], provenance='untrusted', source='email_body'), received_at=stamp))
    if not historical:
        return
    _insert(conn, 'jobs', dict(job_id=row['job_id'], tenant_id=tid, task_type='investigate_invoice', subject=dict(invoice_id=iid),
                              invoice_id=iid, status='completed', attempt=1, created_at=stamp, started_at=stamp, completed_at=stamp, updated_at=stamp))
    _insert(conn, 'findings', dict(finding_id=row['finding_id'], tenant_id=tid, job_id=row['job_id'], invoice_id=iid, attempt=1,
                                 bot_id='chief-accountant', severity=severity, severity_reported='green', reason_codes=codes,
                                 reason=dict(text=row['finding_reason'], provenance='untrusted', source='bot_reason'),
                                 provenance='trusted', created_at=stamp))
    if status == 'rejected':
        return
    account = row['payee_account_id']
    ih = intent_hash_invoice(iid, sha, account, parsed.total_vnd, 'bank_transfer')
    batch_id = row['batch_id'] if row['method'] == 'bulk' else None
    _insert(conn, 'approvals', dict(approval_id=row['approval_id'], tenant_id=tid, invoice_id=iid, job_id=row['job_id'], status='consumed',
                                  amount_vnd=parsed.total_vnd, payee_account_id=account, channel='bank_transfer', intent_hash=ih,
                                  method=row['method'], approver_user_id=None if row['method'] == 'mandate' else row['owner_id'],
                                  mandate_version=row['mandate_version'], bulk_batch_id=batch_id, created_at=stamp))
    _insert(conn, 'payment_intent_links', dict(payment_intent_id=row['payment_intent_id'], tenant_id=tid, invoice_id=iid, approval_id=row['approval_id'], created_at=stamp))


def _load_approval_batches(conn, dataset_dir, history):
    batches = {}
    for row in history:
        if row['method'] != 'bulk':
            continue
        batch = batches.setdefault(row['batch_id'], dict(
            batch_id=row['batch_id'], preview_id='prev_' + row['batch_id'][4:],
            mandate_version=row['mandate_version'], created_by=row['owner_id'],
            created_at=row['recorded_at'], items=[],
        ))
        sha = hashlib.sha256((dataset_dir / row['file_path']).read_bytes()).hexdigest()
        batch['items'].append(dict(
            invoice_id=row['invoice_id'], approval_id=row['approval_id'], result='approved', excluded_reason=None,
            intent_hash=intent_hash_invoice(row['invoice_id'], sha, row['payee_account_id'], row['amount_vnd'], 'bank_transfer'),
        ))
    for batch in batches.values():
        row = next(r for r in history if r['batch_id'] == batch['batch_id'])
        _insert(conn, 'approval_batches', dict(batch_id=batch['batch_id'], tenant_id=row['tenant_id'], result=batch))
