"""Pure citation completion for question answers (domain/answers.py)."""

from __future__ import annotations

import json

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
