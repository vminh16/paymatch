# generated — do not edit

from __future__ import annotations

from enum import StrEnum


class FactKey(StrEnum):
    unit_price_invoice = 'unit_price_invoice'
    unit_price_contract = 'unit_price_contract'
    price_delta_pct = 'price_delta_pct'
    pack_qty_contract = 'pack_qty_contract'
    pack_qty_parsed = 'pack_qty_parsed'
    invoice_total_vnd = 'invoice_total_vnd'
    po_total_vnd = 'po_total_vnd'
    quantity_delta = 'quantity_delta'
    payables_open_vnd = 'payables_open_vnd'
    invoice_count = 'invoice_count'
    invoice_due_on = 'invoice_due_on'
    verified_account_id = 'verified_account_id'
    cross_alert_count = 'cross_alert_count'
    fraud_list_match_count = 'fraud_list_match_count'
    tax_status_code = 'tax_status_code'
    portal_invoice_status_code = 'portal_invoice_status_code'
    portal_processing_status_code = 'portal_processing_status_code'
    tax_risk_listed_on = 'tax_risk_listed_on'
    utility_amount_vnd = 'utility_amount_vnd'
    utility_median_vnd = 'utility_median_vnd'
    utility_ratio_to_median = 'utility_ratio_to_median'
    store_revenue_vnd = 'store_revenue_vnd'
    wallet_balance_vnd = 'wallet_balance_vnd'
    auto_pay_used_vnd = 'auto_pay_used_vnd'
    auto_pay_limit_vnd = 'auto_pay_limit_vnd'
    auto_pay_remaining_vnd = 'auto_pay_remaining_vnd'
    spending_total_vnd = 'spending_total_vnd'
    pending_approval_total_vnd = 'pending_approval_total_vnd'
    pending_approval_count = 'pending_approval_count'
    gate_decision = 'gate_decision'
    gate_channel = 'gate_channel'
