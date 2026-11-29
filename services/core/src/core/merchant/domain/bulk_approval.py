"""Bulk eligibility shared by queue counts and stored batch previews."""
from typing import Any


def bulk_exclusion(invoice: dict[str, Any], mandate: dict[str, Any] | None) -> str | None:
    if invoice.get('status') != 'pending_approval':
        return 'INVALID_STATE'
    if invoice.get('verification_required'):
        return 'VERIFICATION_REQUIRED'
    if invoice.get('has_held_escrow'):
        return 'NOT_BULK_APPROVABLE'
    if mandate is None or mandate.get('mode') == 'review_only' or invoice.get('severity') == 'red':
        return 'NOT_BULK_APPROVABLE'
    codes = set(invoice.get('reason_codes') or [])
    if invoice.get('severity') == 'green':
        return None if codes <= {'OK'} else 'NOT_BULK_APPROVABLE'
    amount = invoice.get('total_vnd')
    if invoice.get('severity') == 'yellow' and codes and amount is not None:
        for rule in mandate.get('bulk_approvable') or []:
            if codes <= set(rule['reason_codes']) and amount <= rule['max_amount_vnd']:
                return None
    return 'NOT_BULK_APPROVABLE'
