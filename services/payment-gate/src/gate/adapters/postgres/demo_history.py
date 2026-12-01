"""Gate-owned restoration of committed settled demo history. Never dispatches rail calls."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from collections import Counter

from paymatch_hashing import intent_hash_invoice


def _memo(xml: bytes) -> str:
    """The Gate's D2 memo 'MST · ký hiệu · số', read from the committed XML like a live payment."""
    text = xml.decode('utf-8')
    seller = re.search(r'<NBan>.*?<MST>([^<]+)</MST>', text, re.S)
    symbol, number = re.search(r'<KHHDon>([^<]+)</KHHDon>', text), re.search(r'<SHDon>([^<]+)</SHDon>', text)
    return ' · '.join(m[1].strip() for m in (seller, symbol, number) if m)


def load_demo_history(conn, dataset_dir: Path) -> int:
    data = json.loads((dataset_dir / 'living_demo.json').read_text())
    count = 0
    total_paid, auto_paid = Counter(), Counter()
    for row in data['history']:
        if not row['method']:
            continue
        tid, iid = row['tenant_id'], row['invoice_id']
        stamp = row['recorded_at']
        budget_key = (tid, row['issued_on'])
        total_paid[budget_key] += row['amount_vnd']
        if row['method'] == 'mandate':
            auto_paid[budget_key] += row['amount_vnd']
        xml = (dataset_dir / row['file_path']).read_bytes()
        sha = hashlib.sha256(xml).hexdigest()
        ih = intent_hash_invoice(iid, sha, row['payee_account_id'], row['amount_vnd'], 'bank_transfer')
        conn.execute('''INSERT INTO ledger.payment_intents
            (payment_intent_id, tenant_id, invoice_id, document_sha256, intent_hash, approval_id,
             approval_method, payee_account_id, channel, amount_vnd, status, rail_txn_id,
             transfer_memo, authorized_at, executed_at, settled_at, created_at, budget_date)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'bank_transfer',%s,'settled',%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT DO NOTHING''',
            (row['payment_intent_id'], tid, iid, sha, ih, row['approval_id'], row['method'], row['payee_account_id'],
             row['amount_vnd'], row['rail_txn_id'], _memo(xml), stamp, stamp, stamp, stamp, row['issued_on'] if row['method'] == 'mandate' else None))
        conn.execute('''INSERT INTO ledger.invoice_claims
            (invoice_id, tenant_id, claim_kind, payment_intent_id, status, created_at, updated_at)
            VALUES (%s,%s,'payment_intent',%s,'settled',%s,%s) ON CONFLICT DO NOTHING''',
            (iid, tid, row['payment_intent_id'], stamp, stamp))
        conn.execute('''INSERT INTO ledger.ledger_entries
            (entry_id, tenant_id, payment_intent_id, invoice_id, payee_account_id, channel,
             entry_type, amount_vnd, rail_txn_id, created_at)
            VALUES (%s,%s,%s,%s,%s,'bank_transfer','settled',%s,%s,%s) ON CONFLICT DO NOTHING''',
            (row['entry_id'], tid, row['payment_intent_id'], iid, row['payee_account_id'], row['amount_vnd'], row['rail_txn_id'], stamp))
        count += 1
    for (tenant_id, day), total in total_paid.items():
        conn.execute("""INSERT INTO ledger.daily_budgets
            (tenant_id, budget_date, auto_pay_used_vnd, total_paid_vnd, updated_at)
            VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            (tenant_id, day, auto_paid[(tenant_id, day)], total, day + 'T' + data['spec']['history_time']))
    return count
