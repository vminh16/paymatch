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
