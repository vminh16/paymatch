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
    assert result.text == "Tháng này chi 125.400.000đ cho 12 hóa đơn, hạn gần nhất 2026-11-30, tỷ lệ 12,5%."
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
    assert result.unverified_values == ["130000000", "999", "7"]
    assert result.citations == []


def test_identifier_like_tokens_need_exact_cited_match():
    result = verify_answer(_answer("Hóa đơn 1C26TAA hạn 2026-11-30.",
                                   [{"tool_call_id": TC_QUEUE, "values": ["2026-11-30"]}]), OUTPUTS)
    assert result.text == "Hóa đơn [?] hạn 2026-11-30."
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
