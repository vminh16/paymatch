"""Pure citation completion for question answers (domain/answers.py)."""

from __future__ import annotations

import json

import pytest

from paymatch_contracts.internal import AnswerCitationInput

from agent_runtime.domain.answers import complete_citations, finalize_answer

from fake_internal_api import make_ulid

TCL_A, TCL_B, TCL_OLD = make_ulid("tcl", 1), make_ulid("tcl", 2), make_ulid("tcl", 3)
SOURCES = {
    TCL_A: {"total_vnd": 125400000, "delta_pct": 21.7, "issued_on": "2026-11-26", "untrusted": {"note": "77"}},
    TCL_B: [80000000.0],  # verified bot fact values
}


def test_model_citations_are_kept_and_only_missing_tokens_are_added():
    cited = [AnswerCitationInput(tool_call_id=TCL_A, values=["125400000"])]
    citations, uncited = complete_citations(
        "Tổng 125.400.000đ, tăng 21,7%, ngày 2026-11-26, số dư 80.000.000 VND, ghi chú 77, ngày 26/11.",
        cited,
        SOURCES,
    )
    assert [c.model_dump() for c in citations] == [
        {"tool_call_id": TCL_A, "values": ["125400000", "21,7", "2026-11-26"]},
        {"tool_call_id": TCL_B, "values": ["80.000.000"]},
    ]
    assert uncited == {"77", "26/11"}  # untrusted part and a reformatted date are never cited


def test_a_citation_of_an_unknown_tool_call_does_not_count_as_cited():
    citations, uncited = complete_citations(
        "Tổng 125.400.000đ.", [AnswerCitationInput(tool_call_id=TCL_OLD, values=["125400000"])], SOURCES
    )
    assert [c.model_dump() for c in citations] == [
        {"tool_call_id": TCL_OLD, "values": ["125400000"]},  # core drops it; the token is cited again below
        {"tool_call_id": TCL_A, "values": ["125.400.000"]},
    ]
    assert uncited == set()


def test_invalid_json_keeps_the_text_and_bad_parts_are_dropped_one_by_one():
    raw = "Tổng 125.400.000đ"
    assert finalize_answer(raw, SOURCES).submission.text == raw
    final = finalize_answer(
        json.dumps({
            "text": "Mở hóa đơn.",
            "citations": [{"tool_call_id": "not-a-tcl", "values": ["1"]}],
            "tables": [{"title": None, "columns": ["a"], "rows": [[1]], "tool_call_id": TCL_A}, {"rows": []}],
            "proposed_actions": [{"kind": "open_invoice", "target_ids": [make_ulid("inv", 1)]},
                                 {"kind": "pay_now", "target_ids": []}],
        }),
        SOURCES,
    )
    assert final.submission.citations == []
    assert [t.tool_call_id for t in final.submission.tables or []] == [TCL_A]
    assert [a.kind.value for a in final.submission.proposed_actions] == ["open_invoice"]


def test_date_formatting_drops_malformed_tables_without_losing_the_answer():
    final = finalize_answer(json.dumps({"text": "Chưa có dữ liệu.", "tables": [{"rows": 7}]}), {})
    assert final.submission.text == "Chưa có dữ liệu."
    assert final.submission.tables is None


def test_empty_queue_guard_preserves_balance_and_other_answer_parts():
    sources = {TCL_A: {"pending_approval_count": 0, "pending_approval_total_vnd": 0,
                      "blocked_count": 1, "blocked_total_vnd": 7333333,
                      "pending_approval_summary": "Chờ duyệt: 0 hóa đơn, tổng 0đ.",
                      "blocked_summary": "Bị chặn: 1 hóa đơn, tổng 7.333.333đ; không phải khoản chờ duyệt."},
               TCL_B: {"balance_vnd": 80000000}}
    final = finalize_answer(json.dumps({"text": "Số dư 80.000.000đ. Số dư đủ trả khoản đang chờ 7.333.333đ. Có thể xem hóa đơn bị chặn.",
        "tables": [{"title": "Số dư", "columns": ["Số dư"], "rows": [[80000000]], "tool_call_id": TCL_B}]}), sources)
    assert "Số dư 80.000.000đ." in final.stream_text
    assert "Có thể xem hóa đơn bị chặn." in final.stream_text
    assert "Không có khoản chờ duyệt để so sánh với số dư" in final.stream_text
    assert "đủ trả khoản đang chờ" not in final.stream_text
    assert final.submission.tables[0].rows == [[80000000]]
    assert {c.tool_call_id for c in final.submission.citations} == {TCL_A, TCL_B}


@pytest.mark.parametrize("suffix", ["", (
    "\nKhông có khoản chờ duyệt để so sánh với số dư."
    "\nChờ duyệt: 0 hóa đơn, tổng 0đ."
    "\nBị chặn: 1 hóa đơn, tổng 7.333.333đ; không phải khoản chờ duyệt."
)])
def test_queue_guard_preserves_correct_real_answer_unchanged(suffix):
    sources = {TCL_A: {"pending_approval_count": 0, "pending_approval_total_vnd": 0,
                      "blocked_count": 1, "blocked_total_vnd": 7333333,
                      "pending_approval_summary": "Chờ duyệt: 0 hóa đơn, tổng 0đ.",
                      "blocked_summary": "Bị chặn: 1 hóa đơn, tổng 7.333.333đ; không phải khoản chờ duyệt."},
               TCL_B: {"balance_vnd": 331984912}}
    text = ("Số dư hiện có là 331.984.912đ. Hiện không có khoản chờ duyệt để so sánh: "
            "0 hóa đơn, tổng 0đ. Có 1 hóa đơn bị chặn, tổng 7.333.333đ; "
            "đây không phải khoản chờ duyệt.") + suffix

    final = finalize_answer(text, sources)

    assert final.submission.text == text
    assert final.stream_text == text
    assert {c.tool_call_id for c in final.submission.citations} == {TCL_A, TCL_B}


@pytest.mark.parametrize(("text", "expected"), [
    (
        "Số dư hiện có là 331.984.912đ, cao hơn khoản đang chờ 7.333.333đ. "
        "Hiện không có khoản chờ duyệt: 0 hóa đơn, tổng 0đ. "
        "Có 1 hóa đơn bị chặn, tổng 7.333.333đ; đây không phải khoản chờ duyệt.",
        "Số dư hiện có là 331.984.912đ, cao hơn khoản bị chặn 7.333.333đ. "
        "Hiện không có khoản chờ duyệt: 0 hóa đơn, tổng 0đ. "
        "Có 1 hóa đơn bị chặn, tổng 7.333.333đ; đây không phải khoản chờ duyệt.",
    ),
    (
        "Hiện không có khoản chờ duyệt: 0 hóa đơn, tổng 0đ. "
        "Có 1 hóa đơn bị chặn, tổng 7.333.333đ.",
        "Hiện không có khoản chờ duyệt: 0 hóa đơn, tổng 0đ. "
        "Có 1 hóa đơn bị chặn, tổng 7.333.333đ.\nKhoản bị chặn không phải khoản chờ duyệt.",
    ),
    (
        "Khoản bị chặn 7.333.333đ không phải khoản chờ duyệt.",
        "Khoản bị chặn 7.333.333đ không phải khoản chờ duyệt.",
    ),
    (
        "Số dư đủ trả khoản chờ duyệt 7.333.333đ.",
        "Số dư đủ trả khoản bị chặn 7.333.333đ.\nSố dư ví: 331.984.912đ."
        "\nKhông có khoản chờ duyệt để so sánh với số dư."
        "\nKhoản bị chặn không phải khoản chờ duyệt.",
    ),
])
def test_queue_guard_only_corrects_wrong_wording_or_adds_missing_distinction(text, expected):
    sources = {TCL_A: {"pending_approval_count": 0, "pending_approval_total_vnd": 0,
                      "blocked_count": 1, "blocked_total_vnd": 7333333,
                      "pending_approval_summary": "Chờ duyệt: 0 hóa đơn, tổng 0đ.",
                      "blocked_summary": "Bị chặn: 1 hóa đơn, tổng 7.333.333đ; không phải khoản chờ duyệt."},
               TCL_B: {"balance_vnd": 331984912}}

    final = finalize_answer(text, sources)

    assert final.submission.text == expected
    assert final.stream_text == expected
    assert finalize_answer(final.submission.text, sources).stream_text == expected


def test_empty_queue_still_gives_the_verified_balance_if_model_only_compared():
    sources = {TCL_A: {"pending_approval_count": 0, "pending_approval_total_vnd": 0,
                      "blocked_count": 1, "blocked_total_vnd": 7333333,
                      "pending_approval_summary": "Chờ duyệt: 0 hóa đơn, tổng 0đ.",
                      "blocked_summary": "Bị chặn: 1 hóa đơn, tổng 7.333.333đ; không phải khoản chờ duyệt."},
               TCL_B: {"balance_vnd": 80000000}}
    final = finalize_answer("Số dư đủ trả khoản đang chờ 7.333.333đ.", sources)
    assert "80.000.000đ" in final.stream_text
    assert "[?]" not in final.stream_text


def test_queue_guard_does_not_reformat_unrelated_answer_or_remove_valid_tables():
    source = {"pending_approval_count": 0, "pending_approval_total_vnd": 0,
              "blocked_count": 1, "blocked_total_vnd": 7333333,
              "pending_approval_summary": "Chờ duyệt: 0 hóa đơn, tổng 0đ.",
              "blocked_summary": "Bị chặn: 1 hóa đơn, tổng 7.333.333đ; không phải khoản chờ duyệt."}
    text = "Có thể xem hóa đơn, nhà cung cấp; rồi kiểm tra lại."
    table = {"title": "Hóa đơn bị chặn", "columns": ["Số tiền"], "rows": [[7333333]], "tool_call_id": TCL_A}
    final = finalize_answer(json.dumps({"text": text, "tables": [table, {"rows": 7}]}), {TCL_A: source})
    assert final.submission.text == text
    assert len(final.submission.tables) == 1
    assert final.submission.tables[0].title == "Hóa đơn bị chặn"


def test_queue_guard_does_not_append_queue_advice_to_an_invoice_explanation():
    text = 'Hóa đơn bị chặn vì tài khoản nhận tiền chưa được xác minh.'
    source = {'pending_approval_count':0,'pending_approval_total_vnd':0,
              'blocked_count':1,'blocked_total_vnd':7333333,
              'pending_approval_summary':'Không có khoản chờ duyệt.',
              'blocked_summary':'Có khoản bị chặn.'}
    assert finalize_answer(text,{TCL_A:source}).submission.text == text


def test_t13_business_sizes_are_cited_as_whole_names_without_blessing_other_numbers():
    for name in ['Ly nhựa PP 500ml đáy bằng', 'Ly nhựa PP 500 ml đáy bằng']:
        final = finalize_answer(json.dumps({'text': f'Mặt hàng tăng giá: {name}; tổng 500 đồng.'}),
                                {TCL_A: {'item_name': name}})
        assert final.stream_text == f'Mặt hàng tăng giá: {name}; tổng [?] đồng.'
        assert any(name in c.values for c in final.submission.citations)


def test_t13_partial_business_name_does_not_verify_a_different_unit():
    final = finalize_answer(json.dumps({'text':'Ly 500 mlX'}), {TCL_A:{'item_name':'Ly 500 ml'}})
    assert final.stream_text == 'Ly [?] mlX'
