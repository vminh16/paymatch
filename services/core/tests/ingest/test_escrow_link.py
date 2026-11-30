from core.ingest.domain.escrow_link import escrow_purchase_order

PO = {"purchase_order_id": "po_A", "escrow_vnd": 8_800_000}


def test_links_the_only_held_escrow_of_exactly_the_invoice_total():
    assert escrow_purchase_order([PO], 8_800_000) == "po_A"


def test_owner_picks_when_ambiguous_or_not_exactly_equal():
    assert escrow_purchase_order([], 8_800_000) is None
    assert escrow_purchase_order([PO, {**PO, "purchase_order_id": "po_B"}], 8_800_000) is None
    # Gate releases only an exact amount, so even 1 đ off never auto-links.
    assert escrow_purchase_order([PO], 8_800_001) is None
    assert escrow_purchase_order([PO], 8_799_999) is None
    assert escrow_purchase_order([PO], None) is None
