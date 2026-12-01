"""Living demo data is coherent before any service loads it."""
import json
from pathlib import Path
from collections import Counter

DEMO = Path(__file__).resolve().parents[1] / 'data' / 'demo'


def test_history_and_collected_morning_are_disjoint_and_cover_both_tenants():
    data = json.loads((DEMO / 'living_demo.json').read_text())
    history, morning = data['history'], data['morning']
    assert len(history) >= 250
    assert 15 <= len(morning) <= 20
    assert len({r['tenant_id'] for r in history}) == 2
    assert min(r['issued_on'] for r in history) == '2026-09-01'
    assert max(r['issued_on'] for r in history) == '2026-11-25'
    assert set(r['template_id'] for r in morning if r.get('template_id')) >= {
        'BRD_01_COFFEE_26M5', 'BRD_02_MILK_31M_ZALO_PAYEE', 'BRD_03_CUPS_SHRINKFLATION',
        'BRD_04_SYRUP_NEW_VENDOR_FRAUD', 'BRD_05_POS_SOFTWARE_12M', 'BRD_06_WATER_STORE3_4M2', 'TRAP_02_CROSS_ALERT_TENANT_B',
    }
    assert set(r['document_id'] for r in history).isdisjoint(r['document_id'] for r in morning)
    assert Counter(r['method'] for r in history)['mandate'] > 50
    assert all((DEMO / r['file_path']).is_file() for r in history + morning)


def test_wallet_opening_balance_less_every_settlement_matches_the_closing_balance():
    data = json.loads((DEMO / 'living_demo.json').read_text())
    wallets = json.loads((DEMO / 'living_wallets.json').read_text())['wallets']
    paid = Counter()
    for row in data['history']:
        if row['method']:
            paid[row['tenant_id']] += row['amount_vnd']
    assert sum(paid.values()) == 3_316_359_000
    assert [w['balance_vnd'] for w in wallets] == [350_000_000, 180_000_000]
    for wallet in wallets:
        assert wallet['opening_balance_vnd'] - paid[wallet['tenant_id']] - wallet['prior_paid_vnd'] == wallet['balance_vnd']


def test_historical_rule_payments_respect_signed_mandate_and_both_code_limits():
    from datetime import datetime
    data = json.loads((DEMO / 'living_demo.json').read_text())
    mandates = json.loads((DEMO / 'core_seed/tenant_and_stores.json').read_text())['mandates']
    platform = json.loads((DEMO / 'core_seed/platform_config.json').read_text())['platform_limits']
    daily = Counter()
    by_tenant = {m['tenant_id']: m for m in mandates}
    for row in data['history']:
        if row['method'] != 'mandate':
            continue
        mandate = by_tenant[row['tenant_id']]
        assert datetime.fromisoformat(row['recorded_at']) >= datetime.fromisoformat(data['spec']['mandate_effective_at'])
        assert row['amount_vnd'] <= min(mandate['limits']['per_invoice_vnd'], platform['auto_pay_per_invoice_vnd'])
        daily[(row['tenant_id'], row['issued_on'])] += row['amount_vnd']
    for (tenant, _), amount in daily.items():
        assert amount <= min(by_tenant[tenant]['limits']['per_day_vnd'], platform['auto_pay_per_day_vnd'])
