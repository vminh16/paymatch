"""Aggregate regression examples over the committed demo's actual invoices and settlements."""
from datetime import date, datetime
import json
from pathlib import Path

from core.ingest.domain.einvoice import parse_einvoice
from core.tools.domain.payments import build_payment_history
from core.tools.domain.price_trend import build_price_series
from core.merchant.domain.digest import build_daily_digest

DEMO = Path(__file__).resolve().parents[2] / 'sim-world/data/demo'


def test_living_history_supports_week_month_vendor_totals_and_rising_prices():
    data = json.loads((DEMO / 'living_demo.json').read_text())
    seed = json.loads((DEMO / 'core_seed/vendors.json').read_text())
    tenant = json.loads((DEMO / 'manifest.json').read_text())['primary_tenant_id']
    vendor = seed['vendors'][0]
    invoices, settled, lines = [], [], []
    for row in data['history']:
        if row['tenant_id'] != tenant:
            continue
        parsed = parse_einvoice((DEMO / row['file_path']).read_bytes())
        v = next(v for v in seed['vendors'] if v['tenant_id'] == tenant and v['tax_id'] == parsed.seller_tax_id)
        invoices.append(dict(invoice_id=row['invoice_id'], vendor_id=v['vendor_id'], vendor_name=v['name'],
                             store_id=row['store_id'], symbol=parsed.symbol, number=parsed.number, invoice_type='goods'))
        if row['method']:
            settled.append(dict(invoice_id=row['invoice_id'], payment_id=row['entry_id'], amount_vnd=row['amount_vnd'],
                                channel='bank_transfer', settled_at=row['issued_on'] + 'T10:00:00+07:00'))
        if v['vendor_id'] == vendor['vendor_id']:
            for line in parsed.lines:
                lines.append(dict(month=row['issued_on'][:7], name=line.name.text, unit=line.unit.text,
                                  quantity=line.quantity, unit_price=line.unit_price, amount_vnd=line.amount_vnd))
    def query(**inp):
        return build_payment_history(settled=settled, invoices=invoices, prior=[], store_ids=None,
                                     inp={'from': date(2026, 9, 1), 'to': date(2026, 11, 25), **inp})
    months = query(group_by='month')
    assert {g['key']: g['total_vnd'] for g in months['groups']} == {
        '2026-09': 1_042_894_099, '2026-10': 1_153_479_149, '2026-11': 891_276_084,
    }
    assert query(**{'from': date(2026, 11, 23)})['total_vnd'] == 232_179_505
    assert query(vendor_id=vendor['vendor_id'])['total_vnd'] == 100_276_001
    assert next(g['total_vnd'] for g in query(group_by='vendor')['groups'] if g['key'] == vendor['vendor_id']) == 100_276_001
    contract = next(c for c in seed['vendor_contracts'] if c['vendor_id'] == vendor['vendor_id'])
    series = build_price_series(contract_item={**contract['items'][0], 'vendor_id': vendor['vendor_id']}, vendor_name=vendor['name'], lines=lines)
    assert series['went_up'] is True
    assert series['change_vs_previous_pct'] == '2.040816'
    assert [p['month'] for p in series['points']] == ['2026-09', '2026-10', '2026-11']


def test_morning_digest_counts_received_documents_without_claiming_any_payment():
    data = json.loads((DEMO / 'living_demo.json').read_text())
    invoices = []
    for row in data['morning']:
        parsed = parse_einvoice((DEMO / row['file_path']).read_bytes())
        invoices.append(dict(invoice_id=row['invoice_id'], status='new', severity=None, source=row['source'],
                             total_vnd=parsed.total_vnd, received_at=datetime.fromisoformat('2026-11-26T08:00:00+07:00'),
                             due_on=date(2026, 11, 30), reason_codes=[]))
    digest = build_daily_digest(target_date=date(2026, 11, 26), as_of=datetime.fromisoformat('2026-11-26T08:00:00+07:00'),
                                due_days=7, role='owner', invoices=invoices, payments_today=[], paid_invoice_ids=set())
    assert digest['new_today']['count'] == 18
    assert any('18 hóa đơn chưa phân tích' in line for line in digest['summary_lines'])
    assert digest['auto_paid_today']['total_vnd'] == 0
    assert digest['bulk_eligible_invoice_ids'] == []


def test_three_primary_history_items_have_parseable_rising_base_unit_prices():
    data = json.loads((DEMO / 'living_demo.json').read_text())
    seed = json.loads((DEMO / 'core_seed/vendors.json').read_text())
    tenant = json.loads((DEMO / 'manifest.json').read_text())['primary_tenant_id']
    contracts = [c for c in seed['vendor_contracts'] if c['tenant_id'] == tenant][:3]
    lines_by_key = {}
    for row in data['history']:
        if row['tenant_id'] != tenant or not '2026-09-01' <= row['issued_on'] <= '2026-11-26':
            continue
        parsed = parse_einvoice((DEMO / row['file_path']).read_bytes())
        vendor = next(v for v in seed['vendors'] if v['tenant_id'] == tenant and v['tax_id'] == parsed.seller_tax_id)
        for line in parsed.lines:
            lines_by_key.setdefault((vendor['vendor_id'], line.item_code.text), []).append(
                dict(month=row['issued_on'][:7], name=line.name.text, unit=line.unit.text,
                     quantity=line.quantity, unit_price=line.unit_price, amount_vnd=line.amount_vnd))
    for contract in contracts:
        item = contract['items'][0]
        series = build_price_series(
            contract_item={**item, 'vendor_id': contract['vendor_id']}, vendor_name='',
            lines=lines_by_key[(contract['vendor_id'], item['sku'])])
        assert series['unparsed_line_count'] == 0
        assert series['previous_month'] == '2026-10'
        assert series['latest_month'] == '2026-11'
        assert series['went_up'] is True
