"""Deterministic living-demo extension; business choices live in living_spec.json."""
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from collections import Counter
import xml.etree.ElementTree as ET
import json
from pathlib import Path


def generate_living_dataset(out: Path, *, seed: int, render_xml, make_id, write_json):
    spec = json.loads((Path(__file__).parent / 'living_spec.json').read_text())
    load = lambda name: json.loads((out / name).read_text())
    tenants = load('core_seed/tenant_and_stores.json')
    vendors = load('core_seed/vendors.json')
    ops = load('core_seed/operations.json')
    base_clock = load('manifest.json')['base_clock']
    accounts = {a['vendor_id']: a for a in vendors['vendor_accounts'] if a['status'] == 'verified' and a['kind'] == 'bank_account'}
    by_vendor = {v['vendor_id']: v for v in vendors['vendors']}
    history, morning = [], []
    auto_spent = Counter()
    platform = load("core_seed/platform_config.json")["platform_limits"]

    def record(key, tenant, store_id, file_path, issued_on, source, **extra):
        return dict(tenant_id=tenant['tenant_id'], store_id=store_id, file_path=file_path,
                    recorded_at=issued_on + 'T' + spec['history_time'] if 'method' in extra else base_clock,
                    due_on=issued_on if 'method' in extra else extra.get('bill', {}).get('due_date', spec['morning_due_on']),
                    issued_on=issued_on, source=source,
                    **{f'{kind}_id': make_id(seed, f'living:{key}:{kind}') for kind in
                       ('invoice', 'document', 'job', 'finding', 'approval', 'payment_intent', 'entry', 'rail_txn', 'batch')},
                    **extra)

    def invoice(key, tenant, vendor, store_id, lines, issued, codes, method):
        subtotal = sum(l['amount_vnd'] for l in lines)
        vat = sum(int((Decimal(l['amount_vnd']) * Decimal(l['vat_rate'].rstrip('%')) / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)) for l in lines)
        mandate = next(m for m in tenants['mandates'] if m['tenant_id'] == tenant['tenant_id'])
        total = subtotal + vat
        budget_key = (tenant['tenant_id'], issued)
        if method == 'mandate':
            per_invoice = min(mandate['limits']['per_invoice_vnd'], platform['auto_pay_per_invoice_vnd'])
            per_day = min(mandate['limits']['per_day_vnd'], platform['auto_pay_per_day_vnd'])
            if total > per_invoice or auto_spent[budget_key] + total > per_day:
                method = 'bulk'
            else:
                auto_spent[budget_key] += total
        account = accounts[vendor['vendor_id']]
        seller = {**vendor, **account}
        if method is None:
            seller['account_number'] = spec['rejected_payee_account_number']
        breakdown = []
        for rate in dict.fromkeys(l['vat_rate'] for l in lines):
            taxable = sum(l['amount_vnd'] for l in lines if l['vat_rate'] == rate)
            tax = sum(int((Decimal(l['amount_vnd']) * Decimal(rate.rstrip('%')) / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)) for l in lines if l['vat_rate'] == rate)
            breakdown.append(dict(vat_rate=rate, taxable_vnd=taxable, vat_vnd=tax))
        xml, _ = render_xml(seed=seed, key=key, shape='standard_210', pban='2.1.0',
                            khmshdon='1', khhdon='C26LIV', shdon=str(900000 + len(history)),
                            nlap=issued, msttcgp='0999900001', seller=seller, buyer=tenant,
                            lines=lines, subtotal_vnd=subtotal, vat_total_vnd=vat,
                            total_vnd=subtotal + vat, vat_breakdown=breakdown)
        path = f'history/{key}.xml'
        (out / path).parent.mkdir(exist_ok=True)
        (out / path).write_text(xml, encoding='utf-8')
        history.append(record(key, tenant, store_id, path, issued, 'bill_pay' if vendor['category'] == 'utility' else 'email',
                              reason_codes=codes, method=method, payee_account_id=account['vendor_account_id'],
                              finding_reason='Chủ chuỗi từ chối do tài khoản nhận tiền cá nhân.' if method is None else 'Đã kiểm tra chứng từ lịch sử; chủ chuỗi đã xử lý các chênh lệch cần duyệt.',
                              owner_id=next(u['user_id'] for u in tenants['users'] if u['tenant_id'] == tenant['tenant_id'] and u['role'] == 'owner'),
                              mandate_version=next(m['version'] for m in tenants['mandates'] if m['tenant_id'] == tenant['tenant_id']),
                              amount_vnd=subtotal + vat))
        if method == 'bulk':
            history[-1]['batch_id'] = make_id(seed, f"living:batch:{tenant['tenant_id']}:{issued}:batch")

    for ti, tenant in enumerate(tenants['tenants']):
        tid = tenant['tenant_id']
        stores = [s for s in tenants['stores'] if s['tenant_id'] == tid]
        contracts = [c for c in vendors['vendor_contracts'] if c['tenant_id'] == tid and c['items'] and c['vendor_id'] in accounts and by_vendor[c['vendor_id']]['category'] != 'utility'][:spec['goods_vendors_per_tenant'][ti]]
        day = date.fromisoformat(spec['start'])
        n = 0
        while day <= date.fromisoformat(spec['end']):
            for ci, contract in enumerate(contracts):
                item = contract['items'][0]
                factor = Decimal(spec['price_factors'][day.month - 9]) if ci < spec['rising_vendor_count'] else Decimal(1)
                price = (Decimal(item['unit_price']) * factor).quantize(Decimal('0.000001'))
                qty = spec['quantity']
                amount = int((price * qty).quantize(Decimal(1), rounding=ROUND_HALF_UP))
                codes = ['PERSONAL_ACCOUNT'] if n % spec['rejection_every'] == spec['rejection_every'] - 1 else ['NO_GOODS_RECEIPT'] if n % spec['yellow_every'] == spec['yellow_every'] - 1 else ['OK']
                auto_vendors = next(m['auto_pay_vendor_ids'] for m in tenants['mandates'] if m['tenant_id'] == tid)
                method = None if codes == ['PERSONAL_ACCOUNT'] else 'single' if codes != ['OK'] else 'mandate' if contract['vendor_id'] in auto_vendors else ('bulk' if n % 2 else 'single')
                invoice(f'{ti}-{day}-{ci}', tenant, by_vendor[contract['vendor_id']], stores[n % len(stores)]['store_id'],
                        [dict(item_code=item['sku'], name=spec['goods_line_name_format'].format(**item), unit=item['pack_spec'].split()[0], quantity=str(qty), unit_price=str(price), amount_vnd=amount, vat_rate=item['vat_rate'])], day.isoformat(), codes, method)
                n += 1
            day += timedelta(days=spec['interval_days'])
        # One normal bill per utility account/month; baseline remains separate from invoice records.
        readings = [r for r in ops['utility_readings'] if r['billing_period'] in ('2026-09', '2026-10')]
        readings += [{**r, 'reading_id': r['reading_id'] + '-nov', 'billing_period': '2026-11'} for r in readings if r['billing_period'] == '2026-10']
        for reading in readings:
            if reading['tenant_id'] != tid or reading['billing_period'] not in ('2026-09', '2026-10', '2026-11'):
                continue
            ua = next(a for a in ops['utility_accounts'] if a['utility_account_id'] == reading['utility_account_id'])
            lines = [dict(name=l['line_code'], item_code=l['line_code'], unit=l['unit'], quantity=l['usage'], unit_price=str(l['unit_price_vnd']), amount_vnd=l['amount_vnd'], vat_rate=f"{l['vat_rate_pct']}%") for l in reading['lines']]
            invoice(f"utility-{reading['reading_id']}", tenant, by_vendor[ua['vendor_id']], ua['store_id'], lines, f"{reading['billing_period']}-25", ['OK'], 'single')

    scenarios = load('scenarios.json')['scenarios']
    messages = load('inbox/messages.json')['messages']
    bills = load('bills/bills.json')['bills']
    selected = [s for s in scenarios if s['group'] == 'brd_14' or s['template_id'] == 'TRAP_02_CROSS_ALERT_TENANT_B']
    used = set()
    def add_message(msg, template=None, portal=False):
        tenant = next(t for t in tenants['tenants'] if t['mailbox'] == msg['mailbox'])
        path = msg['attachments'][0]['file_path']
        used.add(path)
        morning.append(record(f"morning-{msg['message_id']}", tenant, None, path, '2026-11-26', 'scenario' if portal else 'email',
                              template_id=template, message=msg))
    def add_bill(bill, template=None):
        tenant = next(t for t in tenants['tenants'] if t['wallet_id'] == bill['wallet_id'])
        path = bill['xml_file_path']
        used.add(path)
        morning.append(record(f"morning-{bill['bill_id']}", tenant, bill['store_ref'], path, '2026-11-26', 'bill_pay', template_id=template, bill=bill))
    for scenario in selected:
        if scenario['message_id']:
            add_message(next(m for m in messages if m['message_id'] == scenario['message_id']), scenario['template_id'])
        else:
            add_bill(next(b for b in bills if b['bill_id'] == scenario['bill_id']), scenario['template_id'])
    for bill in bills:
        if bill.get('xml_file_path') and bill['xml_file_path'] not in used and bill['period'] == '2026-11' and sum(r['source'] == 'bill_pay' for r in morning) < spec['morning_bill_count']:
            add_bill(bill)
    for msg in messages:
        if len(morning) >= spec['morning_count']:
            break
        if msg['delivered_by_default'] and msg['attachments'][0]['file_path'] not in used:
            add_message(msg, portal=len(morning) % 2 == 0)
    for index in range(spec['morning_count'] - len(morning)):
        original = history[index]
        tree = ET.fromstring((out / original['file_path']).read_text())
        tree.find('.//TTChung/SHDon').text = str(980000 + index)
        tree.find('.//TTChung/NLap').text = '2026-11-26'
        path = f'history/morning-{index}.xml'
        (out / path).write_text(ET.tostring(tree, encoding='unicode'), encoding='utf-8')
        tenant = next(t for t in tenants['tenants'] if t['tenant_id'] == original['tenant_id'])
        row = record(f'morning-clean-{index}', tenant, original['store_id'], path, base_clock[:10], 'scenario' if index % 2 else 'email')
        vendor = next(v for v in by_vendor.values() if v['tenant_id'] == tenant['tenant_id'] and v['tax_id'] == tree.findtext('.//NBan/MST'))
        row['message'] = dict(message_id=row['document_id'].replace('doc_', 'msg_', 1),
            mailbox=tenant['mailbox'], **{'from': vendor['email']}, subject='Hóa đơn giao hàng buổi sáng',
            body_text='Gửi kế toán hóa đơn XML gốc của đợt giao hàng.', received_at=base_clock,
            attachments=[dict(attachment_id=row['document_id'].replace('doc_', 'att_', 1),
                filename=Path(path).name, content_type='application/xml', file_path=path)])
        morning.append(row)
    data = dict(spec=spec, history=history, morning=morning)
    portal = load('einvoice_portal.json')
    known = {(r['seller_tax_id'], r['symbol'], str(int(r['number']))) for r in portal['invoices']}
    for row in history + morning:
        tree = ET.fromstring((out / row['file_path']).read_text())
        tax_id = tree.findtext('.//NBan/MST')
        symbol = tree.findtext('.//TTChung/KHMSHDon') + tree.findtext('.//TTChung/KHHDon')
        number = tree.findtext('.//TTChung/SHDon')
        if (tax_id, symbol, str(int(number))) in known:
            continue
        portal['invoices'].append(dict(seller_tax_id=tax_id, symbol=symbol, number=number,
            invoice_status_code=1, invoice_status_label='Hóa đơn mới', processing_status_code=5,
            processing_status_label='Đã cấp mã', illegal_flag=False,
            tax_authority_code=tree.findtext('.//MCCQT'), total_vnd=int(tree.findtext('.//TgTTTBSo')), related_invoice=None))
        known.add((tax_id, symbol, str(int(number))))
    write_json(out / 'einvoice_portal.json', portal)
    write_json(out / 'living_demo.json', data)
    write_json(out / 'living_spec.json', spec)
    # Seed balances are closing balances. Preserve existing wallet fixtures for non-living consumers.
    closing = load('wallets.json')
    for wallet in closing['wallets']:
        tid = wallet['tenant_id']
        paid = sum(r['amount_vnd'] for r in history if r['tenant_id'] == tid and r['method'])
        prior = sum(p['amount_vnd'] for p in ops['payables'] if p['tenant_id'] == tid and p['status'] == 'paid')
        wallet['opening_balance_vnd'] = wallet['balance_vnd'] + paid + prior
        wallet['history_paid_vnd'] = paid
        wallet['prior_paid_vnd'] = prior
    write_json(out / 'living_wallets.json', closing)
