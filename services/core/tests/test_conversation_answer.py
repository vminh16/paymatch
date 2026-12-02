"""Pure answer verification: every number shown must trace to a cited tool_call output."""

from core.merchant.domain.conversation_answer import (
    proposed_action_label,
    proposed_action_shape_ok,
    verify_answer,
)

TC_SPEND = "tcl_01M88D3C06B97Y4G0S9W8BVKN1"
TC_QUEUE = "tcl_01M88D3C06B97Y4G0S9W8BVKN2"
OUTPUTS = {
    TC_SPEND: {"groups": [{"vendor_id": "ven_x", "total_vnd": 125400000, "invoice_count": 12}],
               "untrusted": {"note": 999}},
    TC_QUEUE: {"pending_count": 3, "nearest_due_on": "2026-11-30", "ratio": "12.500000"},
}


def _answer(text, citations, tables=None):
    return {"text": text, "citations": citations, "tables": tables, "proposed_actions": []}


def test_cited_numbers_in_any_format_are_kept():
    result = verify_answer(_answer(
        "Tháng này chi 125.400.000đ cho 12 hóa đơn, hạn gần nhất 2026-11-30, tỷ lệ 12,5%.",
        [{"tool_call_id": TC_SPEND, "values": ["125400000", "12"]},
         {"tool_call_id": TC_QUEUE, "values": ["2026-11-30", "12.5"]}],
    ), OUTPUTS)
    assert result.text == "Tháng này chi 125.400.000đ cho 12 hóa đơn, hạn gần nhất 30/11/2026, tỷ lệ 12,5%."
    assert result.unverified_values == []
    assert result.citations == [
        {"tool_call_id": TC_SPEND, "values": ["125400000", "12"]},
        {"tool_call_id": TC_QUEUE, "values": ["2026-11-30", "12.5"]},
    ]


def test_uncited_number_is_removed_even_if_a_tool_returned_it():
    result = verify_answer(_answer("Còn 3 hóa đơn chờ, tổng 125.400.000đ.",
                                   [{"tool_call_id": TC_SPEND, "values": ["125400000"]}]), OUTPUTS)
    assert result.text == "Còn [?] hóa đơn chờ, tổng 125.400.000đ."
    assert result.unverified_values == ["3"]


def test_cited_value_missing_from_its_tool_output_is_removed_and_flagged():
    result = verify_answer(_answer("Đã chi 130.000.000đ và 999 lần.", [
        {"tool_call_id": TC_SPEND, "values": ["130000000", "999"]},
        {"tool_call_id": "tcl_01M88D3C06B97Y4G0S9W8BVKN9", "values": ["7"]},
    ]), OUTPUTS)
    # 999 only exists under the untrusted subtree; the unknown tool_call is dropped entirely
    assert result.text == "Đã chi [?] và [?] lần."
    assert result.unverified_values == ["130.000.000", "999"]
    assert result.citations == []


def test_identifier_like_tokens_need_exact_cited_match():
    result = verify_answer(_answer("Hóa đơn 1C26TAA hạn 2026-11-30.",
                                   [{"tool_call_id": TC_QUEUE, "values": ["2026-11-30"]}]), OUTPUTS)
    assert result.text == "Hóa đơn [?] hạn 30/11/2026."
    assert result.unverified_values == ["1C26TAA"]


def test_tables_need_a_real_tool_call_and_cells_are_checked_against_it():
    tables = [
        {"title": "Chi theo NCC 2026", "columns": ["NCC", "Tổng"],
         "rows": [["ven_x", 125400000.0], ["khác", 5]], "tool_call_id": TC_SPEND},
        {"title": None, "columns": ["x"], "rows": [[1]], "tool_call_id": "tcl_01M88D3C06B97Y4G0S9W8BVKN9"},
    ]
    result = verify_answer(_answer("Bảng chi.", [], tables), OUTPUTS)
    assert result.tables == [
        {"title": "Chi theo NCC [?]", "columns": ["NCC", "Tổng"],
         "rows": [["ven_x", 125400000], ["khác", "[?]"]], "tool_call_id": TC_SPEND},
    ]
    assert result.unverified_values == ["2026", "5"]


def test_proposed_action_shape_and_labels_come_from_code():
    assert proposed_action_shape_ok("open_invoice", ["inv_01M88D3C06B97Y4G0S9W8BVKNG"], "store_manager")
    assert not proposed_action_shape_ok("open_invoice", ["ven_01M88D3C06B97Y4G0S9W8BVKNG"], "owner")
    assert not proposed_action_shape_ok("open_invoice", [], "owner")
    assert not proposed_action_shape_ok("reinvestigate_invoice", ["inv_01M88D3C06B97Y4G0S9W8BVKNG"], "store_manager")
    assert not proposed_action_shape_ok("preview_bulk_approval", ["inv_01M88D3C06B97Y4G0S9W8BVKNG"], "accountant")
    assert proposed_action_shape_ok("open_approval_queue", [], "accountant")
    assert not proposed_action_shape_ok("open_approval_queue", ["inv_01M88D3C06B97Y4G0S9W8BVKNG"], "owner")
    assert proposed_action_label("open_vendor") == "Mở nhà cung cấp"


def test_question_display_removes_internal_tokens_without_breaking_verified_money():
    from core.merchant.domain.question_display import humanize_question_answer
    from core.risk.domain.aggregation import REASON_CODE_RULES
    raw_id = 'inv_01M88D3C06B97Y4G0S9W8BVKNG'
    text = f'<finding>PRICE_ABOVE_CONTRACT</finding> procurement pending_approval (yellow) bank_transfer UPSTREAM_TIMEOUT {raw_id} 01M88D3C06B97Y4G0S9W8BVKNG 7.333.333đ 1C26TTN 00001425'
    verified = verify_answer(_answer(text, [{'tool_call_id': TC_SPEND, 'values': ['7333333','1C26TTN','00001425']}]),
        {TC_SPEND: {'total_vnd':7333333,'symbol':'1C26TTN','number':'00001425'}})
    cleaned = humanize_question_answer({'text':verified.text,'tables':[{'title':text,'columns':[text],'rows':[[text,7333333]],'tool_call_id':TC_SPEND}],
        'citations':verified.citations,'proposed_actions':[{'kind':'open_invoice','target_ids':[raw_id],'label':text}]},
        labels={'procurement':'Kiểm soát mua hàng'})
    for shown in [cleaned['text'], cleaned['tables'][0]['title'], cleaned['tables'][0]['columns'][0],
                  cleaned['tables'][0]['rows'][0][0], cleaned['proposed_actions'][0]['label']]:
        assert REASON_CODE_RULES['PRICE_ABOVE_CONTRACT'].label_vi in shown
        for token in ['<finding>', 'PRICE_ABOVE_CONTRACT','pending_approval','bank_transfer','UPSTREAM_TIMEOUT',raw_id]:
            assert token not in shown
        assert '7.333.333đ' in shown and '1C26TTN 00001425' in shown
    assert cleaned['tables'][0]['rows'][0][1] == 7333333
    assert cleaned['citations'] == verified.citations
    assert cleaned['proposed_actions'][0]['target_ids'] == [raw_id]


def test_question_display_uses_catalogue_item_names_and_labels_tool_errors_as_no_data():
    from core.merchant.domain.question_display import humanize_question_text
    text = humanize_question_text("COF-ROB-1KG: UPSTREAM_UNAVAILABLE", labels={"COF-ROB-1KG": "Cà phê Robusta"})
    assert text == "Cà phê Robusta: Chưa có dữ liệu"


def test_adjacent_xml_tags_do_not_join_internal_tokens_and_bypass_labels():
    from core.merchant.domain.question_display import humanize_question_text
    text = humanize_question_text('<reason>PRICE_ABOVE_CONTRACT</reason><bot>procurement</bot>',
        labels={'procurement':'Kiểm soát mua hàng'})
    assert 'PRICE_ABOVE_CONTRACT' not in text and 'procurement' not in text
    assert 'Kiểm soát mua hàng' in text


def test_t13_cited_business_names_keep_sizes_but_unbacked_amounts_stay_masked():
    names = ['Ly nhựa PP 500ml đáy bằng', 'Ly nhựa PP 500 ml đáy bằng']
    for name in names:
        result = verify_answer(_answer(f'Tuần này: {name}; phải trả 500 đồng.',
            [{'tool_call_id': TC_SPEND, 'values': [name]}],
            [{'columns': ['Mặt hàng'], 'rows': [[name]], 'tool_call_id': TC_SPEND}]),
            {TC_SPEND: {'item_name': name}})
        assert result.text == f'Tuần này: {name}; phải trả [?] đồng.'
        assert result.tables[0]['rows'] == [[name]]
        assert result.unverified_values == ['500']


def test_t13_partial_cited_name_does_not_verify_a_different_unit():
    result = verify_answer(_answer('Ly 500 mlX', [{'tool_call_id':TC_SPEND, 'values':['Ly 500 ml']}]),
                           {TC_SPEND:{'item_name':'Ly 500 ml'}})
    assert result.text == 'Ly [?] mlX'


def test_t13_table_title_keeps_sourced_product_size_and_checks_other_numbers():
    name = 'Ly nhựa PP 500ml đáy bằng'
    result = verify_answer(_answer('', [], [{'title':name+'; tổng 700 đồng', 'columns':['Mặt hàng'],
        'rows':[[name]], 'tool_call_id':TC_SPEND}]), {TC_SPEND:{'item_name':name}})
    assert result.tables[0]['title'] == name+'; tổng [?] đồng'
    assert result.unverified_values == ['700']


def test_t15_contextual_months_counts_and_code_comparisons_do_not_authorize_other_amounts():
    outputs = {'tc': {'period': '2026-08', 'items': [
        {'name': 'Trà sen', 'amount': 180000}, {'name': 'Cà phê', 'amount': 240000}], 'contract': 300000}}
    text = ('Tháng 8 có 2 mặt hàng tăng giá:\n- Trà sen: 180.000đ\n- Cà phê: 240.000đ\n\n'
            'Giá 240.000đ so với 300.000đ, thấp hơn hợp đồng 20%. Phí thêm 20đ và 8đ.')
    result = verify_answer(_answer(text, [{'tool_call_id': 'tc', 'values': ['2026-08', '180000', '240000', '300000']}]), outputs)
    assert result.text == text.replace('20đ và 8đ', '[?] và [?]')
    assert '20' in result.unverified_values and '8' in result.unverified_values


def test_t15_false_count_period_and_comparison_still_masked():
    outputs = {'tc': {'period': '2026-03', 'amounts': [120000, 150000], 'name': 'Trà'}}
    text = 'Tháng 7 có 4 mặt hàng tăng giá:\n- Trà: 120.000đ\n\nGiá 120.000đ so với 150.000đ, thấp hơn hợp đồng 30%.'
    result = verify_answer(_answer(text, [{'tool_call_id': 'tc', 'values': ['2026-03', '120000', '150000']}]), outputs)
    assert result.text == 'Tháng [?] có [?] mặt hàng tăng giá:\n- Trà: 120.000đ\n\nGiá 120.000đ so với 150.000đ, thấp hơn hợp đồng [?].'
