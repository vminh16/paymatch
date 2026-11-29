"""agent-runtime derives answer citations with a copy of core's matching rules; this pins the two together.

Whatever runtime cites must survive core's check (services/core/.../conversation_answer.py), and whatever
runtime leaves uncited is exactly what core turns into "[?]".
"""

from __future__ import annotations

import json

from agent_runtime.domain.answers import finalize_answer
from core.merchant.domain.conversation_answer import verify_answer

TCL = "tcl_" + "0" * 25 + "1"
OUTPUT = {
    "from": "2026-11-01",
    "to": "2026-11-30",
    "total_vnd": 125400000,
    "invoice_count": 4,
    "groups": [{"key": "ven_" + "0" * 25 + "2", "label": "Sữa Đà Lạt", "invoice_count": 1, "total_vnd": 26500000}],
    "delta_pct": 21.7,
    "symbol": "1C26TTN",
    "number": "00001425",
}


def test_runtime_citations_survive_core_and_only_uncited_tokens_become_placeholders():
    text = (
        "Từ 2026-11-01 đến 2026-11-30 chi 125.400.000đ (4 hóa đơn), Sữa Đà Lạt 26,500,000 VND, tăng 21,7%; "
        "ký hiệu 1C26TTN số 00001425. Hạn 29/11/2026, còn 9 ngày, khoảng 26,5 triệu."
    )
    final = finalize_answer(json.dumps({"text": text}, ensure_ascii=False), {TCL: OUTPUT})

    verified = verify_answer(final.submission.model_dump(mode="json"), {TCL: OUTPUT})

    assert verified.unverified_values == ["29/11/2026", "9", "26,5"]
    assert verified.text == final.stream_text
    assert [c["values"] for c in verified.citations] == [c.values for c in final.submission.citations]


def test_display_dates_match_iso_sources_but_invented_dates_are_scrubbed():
    text = "Tuần này (01/11/2026 đến 30/11/2026). Sai 31/11/2026 và 29/11/2026."
    final = finalize_answer(json.dumps({"text": text}), {TCL: OUTPUT})
    verified = verify_answer(final.submission.model_dump(mode="json"), {TCL: OUTPUT})
    assert verified.text == "Tuần này (01/11/2026 đến 30/11/2026). Sai [?] và [?]."
    assert final.stream_text == verified.text


def test_iso_answer_dates_and_months_are_formatted_before_streaming_and_in_tables():
    final = finalize_answer(json.dumps({"text": "Hạn 2026-11-30, tháng 2026-11.", "tables": [{
        "title": "2026-11", "columns": ["Ngày"], "rows": [["2026-11-30"]], "tool_call_id": TCL}]}),
        {TCL: {**OUTPUT, "month": "2026-11"}})
    assert final.stream_text == "Hạn 30/11/2026, tháng 11/2026."
    assert final.submission.tables[0].rows == [["30/11/2026"]]
    verified = verify_answer(final.submission.model_dump(mode="json"), {TCL: {**OUTPUT, "month": "2026-11"}})
    assert verified.unverified_values == []


def test_timestamp_dates_are_displayed_and_cited_without_trusting_arbitrary_prefixes():
    sources = {TCL: {"as_of": "2026-11-30T08:30:00+07:00", "untrusted": {"due": "2026-12-01"}}}
    final = finalize_answer(json.dumps({"text": "Cập nhật 2026-11-30T08:30:00+07:00. Hạn 01/12/2026."}), sources)
    assert final.stream_text == "Cập nhật 30/11/2026. Hạn [?]."
    assert verify_answer(final.submission.model_dump(mode="json"), sources).text == final.stream_text


def test_date_range_without_spaces_keeps_both_verified_endpoints():
    final = finalize_answer(json.dumps({"text": "Kỳ 2026-11-01-2026-11-30."}), {TCL: OUTPUT})
    assert final.stream_text == "Kỳ 01/11/2026 đến 30/11/2026."
    assert verify_answer(final.submission.model_dump(mode="json"), {TCL: OUTPUT}).text == final.stream_text


def test_core_accepts_a_cited_iso_period_and_formats_it_before_scrubbing():
    answer = {"text": "Kỳ 2026-11-01-2026-11-30.", "citations": [
        {"tool_call_id": TCL, "values": ["2026-11-01", "2026-11-30"]}]}
    verified = verify_answer(answer, {TCL: OUTPUT})
    assert verified.text == "Kỳ 01/11/2026 đến 30/11/2026."
    assert verified.unverified_values == []


def test_month_range_verifies_both_endpoints_in_runtime_and_core():
    sources = {TCL: {"from_month": "2026-06", "to_month": "2026-11"}}
    answer = {"text": "Kỳ 06/2026–11/2026.", "citations": [
        {"tool_call_id": TCL, "values": ["06/2026–11/2026"]}]}
    final = finalize_answer(json.dumps(answer), sources)
    for submitted in (answer, final.submission.model_dump(mode="json")):
        verified = verify_answer(submitted, sources)
        assert verified.text == "Kỳ 06/2026 đến 11/2026."
        assert verified.unverified_values == []
    assert final.stream_text == verified.text


def test_dropped_answer_values_do_not_create_invisible_verification_warnings():
    sources = {TCL: {"sku": None, "series": [], "series_count": 70, "with_history_count": 5,
                     "comparable_count": 0}}
    final = finalize_answer(json.dumps({"text": "Kỳ 06/2026–11/2026 không tăng.", "citations": [
        {"tool_call_id": TCL, "values": ["06/2026–11/2026"]}]}), sources)
    verified = verify_answer(final.submission.model_dump(mode="json"), sources)
    assert verified.unverified_values == []
    assert "5" in verified.text
    assert "Trong các mặt hàng có dữ liệu, không có mặt hàng vượt hợp đồng." in verified.text
