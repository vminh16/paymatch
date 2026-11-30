from core.ingest.domain.escrow_link import escrow_purchase_order

PO = {"purchase_order_id": "po_A", "escrow_vnd": 8_800_000}


def test_links_the_only_held_po_within_tolerance():
    assert escrow_purchase_order([PO], 8_800_500, 1000) == "po_A"
    assert escrow_purchase_order([PO], 8_800_000, 0) == "po_A"


def test_owner_picks_when_ambiguous_or_off_by_more_than_tolerance():
    assert escrow_purchase_order([], 8_800_000, 1000) is None
    assert escrow_purchase_order([PO, {**PO, "purchase_order_id": "po_B"}], 8_800_000, 1000) is None
    assert escrow_purchase_order([PO], 8_802_000, 1000) is None
    assert escrow_purchase_order([PO], None, 1000) is None
