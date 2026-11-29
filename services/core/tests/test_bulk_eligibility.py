"""Shared queue/preview domain rules (owner decision 29 November)."""
import pytest

from core.merchant.domain.bulk_approval import bulk_exclusion


@pytest.mark.parametrize(('change', 'mandate_change', 'reason'), [
    ({}, {}, None),
    ({'has_held_escrow': True}, {}, 'NOT_BULK_APPROVABLE'),
    ({'reason_codes': ['OK']}, {}, None),
    ({'reason_codes': ['NON_XML_SOURCE']}, {}, 'NOT_BULK_APPROVABLE'),
    ({'reason_codes': ['OK', 'NON_XML_SOURCE']}, {}, 'NOT_BULK_APPROVABLE'),
    ({'reason_codes': ['UNKNOWN_REASON']}, {}, 'NOT_BULK_APPROVABLE'),
    ({}, {'mode': 'auto_pay'}, None),
    ({}, {'mode': 'review_only'}, 'NOT_BULK_APPROVABLE'),
    ({'severity': 'red'}, {}, 'NOT_BULK_APPROVABLE'),
    ({'verification_required': True}, {}, 'VERIFICATION_REQUIRED'),
    ({'status': 'paid'}, {}, 'INVALID_STATE'),
    ({'severity': 'yellow', 'reason_codes': ['NON_XML_SOURCE']}, {}, None),
    ({'severity': 'yellow', 'reason_codes': ['NON_XML_SOURCE'], 'total_vnd': 2000001}, {}, 'NOT_BULK_APPROVABLE'),
    ({'severity': 'yellow', 'reason_codes': ['NON_XML_SOURCE', 'NO_GOODS_RECEIPT']}, {}, 'NOT_BULK_APPROVABLE'),
])
def test_bulk_eligibility(change, mandate_change, reason):
    invoice = {'severity': 'green', 'status': 'pending_approval', 'total_vnd': 2000000, **change}
    mandate = {'mode': 'ask_first', 'bulk_approvable': [
        {'reason_codes': ['NON_XML_SOURCE'], 'max_amount_vnd': 2000000},
        {'reason_codes': ['NO_GOODS_RECEIPT'], 'max_amount_vnd': 2000000},
    ], **mandate_change}
    assert bulk_exclusion(invoice, mandate) == reason


def test_no_mandate_is_not_bulk_approvable():
    assert bulk_exclusion({'status': 'pending_approval', 'severity': 'green'}, None) == 'NOT_BULK_APPROVABLE'
