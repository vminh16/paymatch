"""The adjustment letter names goods as the invoice does, with Vietnamese numbers and dates (no SKUs, no '7.000000')."""

from core.merchant.domain.adjustment import build_adjustment_request_template


def test_quantity_letter_uses_item_names_and_formatted_numbers() -> None:
    adj = build_adjustment_request_template(
        adjustment_request_id="adj_x", tenant_name="Lá Xanh",
        invoice={"invoice_id": "inv_x", "symbol": "C26TBL", "number": "00000701", "issued_on": "2026-11-26", "total_vnd": 21_496_104, "seller_tax_id": "0999"},
        vendor={"vendor_id": "ven_x", "name": "Trà Bảo Lộc"}, reason_code="QUANTITY_ABOVE_NORM",
        three_way_match={"lines": [{"line_id": "lin_1", "sku": "TEA-BLK-500G-24", "invoice_quantity": "7.000000",
                                    "grn_quantity": "1234.500000", "delta_quantity": "2.000000"}]},
        line_names=[{"line_id": "lin_1", "name": "Trà đen thùng 24 gói"}],
    )
    body = adj["body"]
    assert "TEA-BLK-500G-24" not in body and "SKU" not in body
    assert 'Mặt hàng "Trà đen thùng 24 gói": Số lượng hóa đơn 7, phiếu nhập kho 1.234,5, chênh lệch 2.' in body
    assert "ngày 26/11/2026" in body
