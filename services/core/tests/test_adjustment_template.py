"""Letters explain the selected rejection using only relevant tool evidence."""

import pytest

from core.merchant.domain.adjustment import build_adjustment_request_template
from core.tools.domain.calculations import compute_three_way_match

# The letter names goods by the invoice line name, never by SKU.
NAMES = [{'line_id': lid, 'name': name} for lid, name in [
    ('line_qty', 'QTY'), ('line_price', 'PRICE'), ('line_pack', 'PACK'), ('line_clean', 'CLEAN'), ('line_ok_qty', 'OK-QTY'),
    ('line_dearer', 'DEARER'), ('line_cheaper', 'CHEAPER'),
]]


@pytest.mark.parametrize('reference', ['receipt', 'po', 'no_po', 'unknown_sku', 'within_norm'])
def test_quantity_letter_cites_only_positive_tool_deltas_with_available_reference(reference):
    match = compute_three_way_match(
        invoice_lines=[{
            'line_id': 'line_qty', 'kind': 'goods_service',
            'item_code': {'text': 'UNKNOWN' if reference == 'unknown_sku' else 'QTY'},
            'quantity': '10' if reference == 'within_norm' else '15',
        }],
        purchase_order=None if reference == 'no_po' else {
            'purchase_order_id': 'po_fixture', 'lines': [{'sku': 'QTY', 'quantity': '12'}],
        },
        goods_receipts=[{
            'goods_receipt_id': 'grn_fixture', 'lines': [{'sku': 'QTY', 'quantity_received': '11'}],
        }] if reference == 'receipt' else [],
    )
    letter = build_adjustment_request_template(
        adjustment_request_id='adj_fixture', tenant_name='Chuỗi Mẫu', line_names=NAMES,
        invoice={'invoice_id': 'inv_fixture'}, vendor=None,
        reason_code='QUANTITY_ABOVE_NORM', three_way_match=match,
    )
    assert 'None' not in letter['body']
    if reference in {'receipt', 'po'}:
        assert letter['cited_lines'] == ['line_qty']
        expected = 'phiếu nhập kho 11, chênh lệch 4' if reference == 'receipt' else 'đơn đặt hàng 12, chênh lệch 3'
        assert expected in letter['body']
    else:
        assert letter['cited_lines'] == []
        assert 'SKU ' not in letter['body'] and 'Mặt hàng' not in letter['body']
        assert '- Lý do từ chối: Số lượng vượt định mức / phiếu nhập.' in letter['body']


@pytest.mark.parametrize(
    ('reason', 'expected_details', 'cited'),
    [
        ('DUPLICATE_INVOICE', ['- Lý do từ chối: Hóa đơn trùng lặp.'], []),
        ('NO_GOODS_RECEIPT', ['- Lý do từ chối: Chưa có phiếu nhập kho.'], []),
        ('PRICE_ABOVE_CONTRACT', ['Mặt hàng "PRICE":', 'chênh lệch 25%'], ['line_price']),
        ('PACK_SIZE_CHANGED', ['Mặt hàng "PACK":', 'quy cách 8'], ['line_pack']),
        ('QUANTITY_ABOVE_NORM', ['Mặt hàng "QTY":', 'Số lượng hóa đơn 15', 'chênh lệch 3'], ['line_qty']),
    ],
)
def test_letter_details_support_selected_reason(reason, expected_details, cited):
    clean = {
        'line_id': 'line_clean', 'sku': 'CLEAN', 'unit_price_contract': '100.000000',
        'unit_price_invoice': '100.000000', 'delta_pct': '0.000000',
        'pack_qty_contract': '12.000000', 'pack_qty_parsed': '12',
    }
    letter = build_adjustment_request_template(
        adjustment_request_id='adj_fixture', tenant_name='Chuỗi Mẫu', line_names=NAMES,
        invoice={'invoice_id': 'inv_fixture', 'total_vnd': 1500},
        vendor={'vendor_id': 'ven_fixture', 'name': 'NCC Mẫu'}, reason_code=reason,
        price_check_items=[
            clean,
            {**clean, 'line_id': 'line_price', 'sku': 'PRICE', 'unit_price_invoice': '125.000000', 'delta_pct': '25.000000'},
            {**clean, 'line_id': 'line_pack', 'sku': 'PACK', 'pack_qty_parsed': '8.000000'},
        ],
        three_way_match={'lines': [
            {'line_id': 'line_qty', 'sku': 'QTY', 'within_norm': False, 'invoice_quantity': '15.000000', 'grn_quantity': '12.000000', 'delta_quantity': '3.000000'},
            {'line_id': 'line_ok_qty', 'sku': 'OK-QTY', 'within_norm': True},
        ]},
    )
    for detail in expected_details:
        assert detail in letter['body']
    assert letter['cited_lines'] == cited
    for sku, line_id in [('CLEAN', 'line_clean'), ('PRICE', 'line_price'), ('PACK', 'line_pack'), ('QTY', 'line_qty'), ('OK-QTY', 'line_ok_qty')]:
        if line_id not in cited:
            assert f'Mặt hàng "{sku}":' not in letter['body']


def test_price_letter_lists_only_lines_above_contract():
    letter = build_adjustment_request_template(
        adjustment_request_id='adj_fixture', tenant_name='Chuỗi Mẫu', line_names=NAMES,
        invoice={'invoice_id': 'inv_fixture'}, vendor=None,
        reason_code='PRICE_ABOVE_CONTRACT',
        price_check_items=[
            {'line_id': 'line_dearer', 'sku': 'DEARER', 'delta_pct': '25.000000'},
            {'line_id': 'line_cheaper', 'sku': 'CHEAPER', 'delta_pct': '-10.000000'},
        ],
    )
    assert 'Mặt hàng "DEARER":' in letter['body']
    assert 'Mặt hàng "CHEAPER":' not in letter['body']
    assert letter['cited_lines'] == ['line_dearer']


@pytest.mark.parametrize('delta', ['-10.000000', '0.000000', None])
def test_price_letter_without_above_contract_lines_uses_reason(delta):
    letter = build_adjustment_request_template(
        adjustment_request_id='adj_fixture', tenant_name='Chuỗi Mẫu', line_names=NAMES,
        invoice={'invoice_id': 'inv_fixture'}, vendor=None,
        reason_code='PRICE_ABOVE_CONTRACT',
        price_check_items=[{'line_id': 'line_price', 'sku': 'PRICE', 'delta_pct': delta}],
    )
    assert '- Lý do từ chối: Đơn giá vượt hợp đồng.' in letter['body']
    assert 'Mặt hàng "PRICE":' not in letter['body']
    assert letter['cited_lines'] == []


def test_pack_letter_includes_unparseable_pack_quantity():
    letter = build_adjustment_request_template(
        adjustment_request_id='adj_fixture', tenant_name='Chuỗi Mẫu', line_names=NAMES,
        invoice={'invoice_id': 'inv_fixture'}, vendor=None,
        reason_code='PACK_SIZE_CHANGED',
        price_check_items=[{
            'line_id': 'line_pack', 'sku': 'PACK',
            'pack_qty_contract': '12.000000', 'pack_qty_parsed': None,
        }],
    )
    assert 'Mặt hàng "PACK":' in letter['body']
    assert 'hóa đơn ghi quy cách chưa rõ' in letter['body']
    assert letter['cited_lines'] == ['line_pack']
