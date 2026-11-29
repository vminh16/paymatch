from datetime import date

from core.tools.domain.payments import build_payment_history


def test_gate_wins_over_a_legacy_copy_with_an_older_id_and_normalized_document_number():
    result = build_payment_history(
        settled=[
            dict(
                invoice_id="new-invoice",
                payment_id="payment",
                payment_intent_id=None,
                amount_vnd=100,
                channel="escrow",
                settled_at="2026-11-30T00:00:00+07:00",
            )
        ],
        invoices=[
            dict(
                invoice_id="new-invoice",
                vendor_id="vendor",
                symbol="1C26ABC",
                number="00012",
            )
        ],
        prior=[
            dict(
                invoice_id="old-invoice",
                vendor_id="vendor",
                symbol="1C26ABC",
                number="12",
                amount_vnd=100,
                paid_at="2026-11-30T00:00:00+07:00",
            )
        ],
        store_ids=None,
        inp={"from": date(2026, 11, 30), "to": date(2026, 11, 30)},
    )
    assert result["total_vnd"] == 100 and result["invoice_count"] == 1
    assert result["prior_payables_total_vnd"] == 0
