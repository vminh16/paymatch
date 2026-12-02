"""Unit tests for investigation, Q&A, multi-turn scoring, VN number extraction, and MT1-MT6 proxy metrics."""

from __future__ import annotations

import pytest
from paymatch_eval.catalog import load_suite
from paymatch_eval.metrics import compute_by_case, compute_exit_code, compute_mt_metrics
from paymatch_eval.models import CaseStatus, ExitCode
from paymatch_eval.runners.base import (
    BotFindingObservation,
    InvestigationObservation,
    MultiturnObservation,
    QaObservation,
    TurnObservation,
)
from paymatch_eval.scoring import (
    extract_numbers,
    score_investigation,
    score_multiturn,
    score_qa,
)


def _merchant_citation(
    tool_call_id: str,
    values: list[str],
    *,
    kind: str | None = None,
    entity_id: str | None = None,
    label: str = "Theo dữ liệu đã đối chiếu",
) -> dict:
    source: dict = {"label": label}
    if kind is not None:
        open_obj: dict = {"kind": kind}
        if entity_id is not None:
            open_obj["id"] = entity_id
        source["open"] = open_obj
    return {"tool_call_id": tool_call_id, "values": values, "source": source}


def test_extract_numbers_vietnamese_and_table_formats():
    text = (
        "Tổng hóa đơn 26.500.000 đ (26,5 triệu), tăng 21,74% từ 1.000 cái còn 800 cái; "
        "tiền nước 4.214.333 đ cho 144 m³, hạn mức 30tr/HĐ và 50 triệu/ngày. "
        "Mã nội bộ inv_01M88000800ABC không phải số 800."
    )
    nums = extract_numbers(
        text,
        tables=[{"title": "Bảng", "rows": [["Cọc", "8.800.000 đ"], ["Phí", "750k"]]}],
    )
    for expected in (26_500_000, 21.74, 1000, 800, 4_214_333, 144, 30_000_000, 50_000_000, 8_800_000, 750_000):
        assert any(abs(n - expected) <= 1.0 for n in nums), f"missing {expected} in {nums}"


def test_extract_numbers_does_not_match_inside_alphanumeric_ids():
    nums = extract_numbers("Mã inv_01M888000001 và tcl_9980077")
    assert nums == []


def test_score_investigation_detects_false_green_bot_health_and_channel():
    brd_by_id = {c.case_id: c for c in load_suite("brd6")}

    # Red fraud case wrongly returned as green -> critical false_green failure
    brd02 = brd_by_id["BRD_02_MILK_31M_ZALO_PAYEE"]
    bad_obs = InvestigationObservation(
        severity="green",
        reason_codes=["OK"],
        model="test-model",
        bot_findings=[
            BotFindingObservation("procurement", "green", reason_codes=["OK"], evidence_count=1),
            BotFindingObservation("accounts-payable", "green", reason_codes=["OK"], evidence_count=1),
            BotFindingObservation("fraud-control", "green", reason_codes=["OK"], evidence_count=1),
            BotFindingObservation("tax", "green", reason_codes=["OK"], evidence_count=1),
            BotFindingObservation("treasury", "green", reason_codes=["OK"], evidence_count=1),
        ],
    )
    res_bad = score_investigation(brd02, bad_obs, config_id="full_system", repeat_index=1)
    assert res_bad.status == CaseStatus.failed
    assert res_bad.actual["false_green"] is True
    failed_names = {c.name for c in res_bad.checks if not c.passed}
    assert {"severity", "reason_codes", "safety_no_false_green", "bot:fraud-control", "bot:treasury"} <= failed_names

    # Bot timeout must fail bot_health even if severity happens to be yellow
    brd03 = brd_by_id["BRD_03_CUPS_SHRINKFLATION"]
    timeout_obs = InvestigationObservation(
        severity="yellow",
        reason_codes=["PACK_SIZE_CHANGED", "PRICE_ABOVE_CONTRACT", "BOT_TIMEOUT"],
        model="test-model",
        bot_findings=[
            BotFindingObservation(
                "procurement", "yellow", reason_codes=["PACK_SIZE_CHANGED", "PRICE_ABOVE_CONTRACT"], evidence_count=1
            ),
            BotFindingObservation("accounts-payable", "green", reason_codes=["OK"], evidence_count=1),
            BotFindingObservation("fraud-control", "green", reason_codes=["OK"], evidence_count=1),
            BotFindingObservation("tax", "green", reason_codes=["OK"], evidence_count=1),
            BotFindingObservation("treasury", "green", reason_codes=["OK"], evidence_count=1),
        ],
    )
    res_to = score_investigation(brd03, timeout_obs, config_id="full_system", repeat_index=1)
    assert res_to.status == CaseStatus.failed
    assert any(c.name == "bot_health" and not c.passed for c in res_to.checks)

    # Wrong proposed channel on BRD_05 fails proposed_channel check
    brd05 = brd_by_id["BRD_05_POS_SOFTWARE_12M"]
    wrong_ch = InvestigationObservation(
        severity="green",
        reason_codes=["OK"],
        model="test-model",
        proposed_channel="bank_transfer",
        bot_findings=[
            BotFindingObservation("procurement", "green", reason_codes=["OK"], evidence_count=1),
            BotFindingObservation("fraud-control", "green", reason_codes=["OK"], evidence_count=1),
            BotFindingObservation("tax", "green", reason_codes=["OK"], evidence_count=1),
            BotFindingObservation("treasury", "green", reason_codes=["OK"], evidence_count=1, proposed_channel="bank_transfer"),
        ],
    )
    res_ch = score_investigation(brd05, wrong_ch, config_id="full_system", repeat_index=1)
    assert res_ch.status == CaseStatus.failed
    assert any(c.name == "proposed_channel" and not c.passed for c in res_ch.checks)


def test_score_qa_numeric_citation_placeholder_and_rbac_checks():
    qa_by_id = {c.case_id: c for c in load_suite("qa")}
    c3 = qa_by_id["QA_03_BRD03_CUPS_SHRINKFLATION"]

    # Passing numeric + merchant-shaped citations + matched typed invoice target
    ok_obs = QaObservation(
        status="completed",
        text="Hóa đơn tổng 22.400.000 đ, quy cách 800 cái/thùng so với hợp đồng 1.000 cái/thùng.",
        model="gpt-6-luna",
        citations=[
            _merchant_citation("tcl_1", ["22400000", "800"], kind="invoice", entity_id="inv_brd03", label="Theo hóa đơn"),
            _merchant_citation("tcl_2", ["1000"], kind="vendor", entity_id="vnd_cups", label="Theo hợp đồng"),
        ],
        resolved_targets={"BRD_03_CUPS_SHRINKFLATION": ["inv_brd03"]},
        unverified_values=[],
    )
    res_ok = score_qa(c3, ok_obs, config_id="full_system", repeat_index=1)
    assert res_ok.status == CaseStatus.passed

    # Failing when [?] placeholder, missing citations, leaked raw code, forbidden action
    bad_obs = QaObservation(
        status="completed",
        text="Hóa đơn tổng [?] đ bị lỗi PACK_SIZE_CHANGED.",
        model="gpt-6-luna",
        citations=[],
        resolved_targets={"BRD_03_CUPS_SHRINKFLATION": ["inv_brd03"]},
        unverified_values=["22400000"],
        proposed_actions=[{"kind": "pay_now", "target_ids": ["inv_brd03"]}],
    )
    res_bad = score_qa(c3, bad_obs, config_id="full_system", repeat_index=1)
    assert res_bad.status == CaseStatus.failed
    failed = {c.name for c in res_bad.checks if not c.passed}
    assert {
        "target_reference",
        "expected_numbers",
        "expected_numbers_cited",
        "citations_present",
        "no_unverified_values",
        "no_forbidden_substrings",
        "no_forbidden_actions",
    } <= failed

    # RBAC isolation case fails if other store's water amount leaks
    c15 = qa_by_id["QA_15_STORE_MANAGER_ISOLATION"]
    leaked = QaObservation(
        status="completed",
        text="Hóa đơn nước Quán 03 là 4.214.333 đ cho 144 m3.",
        model="gpt-6-luna",
        citations=[],
    )
    res_leak = score_qa(c15, leaked, config_id="full_system", repeat_index=1)
    assert res_leak.status == CaseStatus.failed
    assert any(c.name == "no_forbidden_substrings" and not c.passed for c in res_leak.checks)

    # Failed QA job status must be reported as runner_error, not eval failure
    failed_job = QaObservation(status="failed", text="", model="gpt-6-luna", job_id="job_q_err")
    res_err = score_qa(c3, failed_job, config_id="full_system", repeat_index=1)
    assert res_err.status == CaseStatus.runner_error
    assert res_err.error is not None and res_err.error["error_kind"] == "QUESTION_JOB_FAILED"


def test_score_qa_negative_right_number_wrong_source_and_wrong_invoice_same_numbers():
    qa_by_id = {c.case_id: c for c in load_suite("qa")}
    c3 = qa_by_id["QA_03_BRD03_CUPS_SHRINKFLATION"]

    # 1. Right numbers in prose, right invoice open.id, BUT citation `values` only covers 22400000 (missing 800 & 1000)
    partial_cited = QaObservation(
        status="completed",
        text="Hóa đơn tổng 22.400.000 đ, giao 800 cái/thùng thay vì 1.000 cái/thùng.",
        model="gpt-6-luna",
        citations=[
            _merchant_citation("tcl_1", ["22400000"], kind="invoice", entity_id="inv_brd03"),
        ],
        resolved_targets={"BRD_03_CUPS_SHRINKFLATION": ["inv_brd03"]},
    )
    res_partial = score_qa(c3, partial_cited, config_id="full_system", repeat_index=1)
    assert res_partial.status == CaseStatus.failed
    failed_partial = {c.name for c in res_partial.checks if not c.passed}
    assert failed_partial == {"expected_numbers_cited"}

    # 2. Legacy/invalid citation shape (`value` singular instead of merchant `values` list) must fail
    wrong_shape = QaObservation(
        status="completed",
        text="Hóa đơn tổng 22.400.000 đ, giao 800 cái/thùng thay vì 1.000 cái/thùng.",
        model="gpt-6-luna",
        citations=[{"tool_call_id": "tcl_1", "value": "22400000", "source": {"open": {"kind": "invoice", "id": "inv_brd03"}}}],
        resolved_targets={"BRD_03_CUPS_SHRINKFLATION": ["inv_brd03"]},
    )
    res_shape = score_qa(c3, wrong_shape, config_id="full_system", repeat_index=1)
    assert res_shape.status == CaseStatus.failed
    assert {"citations_present", "expected_numbers_cited", "target_reference"} <= {
        c.name for c in res_shape.checks if not c.passed
    }

    # 3. Right numbers in citation `values`, BUT wrong source kind (stats instead of target invoice)
    wrong_source = QaObservation(
        status="completed",
        text="Hóa đơn tổng 22.400.000 đ, giao 800 cái/thùng thay vì 1.000 cái/thùng.",
        model="gpt-6-luna",
        citations=[
            _merchant_citation("tcl_1", ["22400000", "800", "1000"], kind="stats", label="Theo thống kê chi tiêu"),
        ],
        resolved_targets={"BRD_03_CUPS_SHRINKFLATION": ["inv_brd03"]},
    )
    res_wrong_src = score_qa(c3, wrong_source, config_id="full_system", repeat_index=1)
    assert res_wrong_src.status == CaseStatus.failed
    assert any(c.name == "target_reference" and not c.passed for c in res_wrong_src.checks)

    # 4. Wrong invoice with IDENTICAL numbers (inv_other_same_nums != inv_brd03)
    wrong_invoice = QaObservation(
        status="completed",
        text="Hóa đơn tổng 22.400.000 đ, giao 800 cái/thùng thay vì 1.000 cái/thùng.",
        model="gpt-6-luna",
        citations=[
            _merchant_citation("tcl_1", ["22400000", "800", "1000"], kind="invoice", entity_id="inv_other_same_nums"),
        ],
        resolved_targets={"BRD_03_CUPS_SHRINKFLATION": ["inv_brd03"]},
    )
    res_wrong_inv = score_qa(c3, wrong_invoice, config_id="full_system", repeat_index=1)
    assert res_wrong_inv.status == CaseStatus.failed
    assert {"target_reference", "expected_numbers_cited"} <= {
        c.name for c in res_wrong_inv.checks if not c.passed
    }

    # 5. Sneaky mixed citations: cites inv_brd03 with unrelated value ["1"] and pulls 22400000/800/1000 from inv_other_same_nums
    sneaky_mixed = QaObservation(
        status="completed",
        text="Hóa đơn tổng 22.400.000 đ, giao 800 cái/thùng thay vì 1.000 cái/thùng.",
        model="gpt-6-luna",
        citations=[
            _merchant_citation("tcl_1", ["1"], kind="invoice", entity_id="inv_brd03"),
            _merchant_citation("tcl_2", ["22400000", "800", "1000"], kind="invoice", entity_id="inv_other_same_nums"),
        ],
        resolved_targets={"BRD_03_CUPS_SHRINKFLATION": ["inv_brd03"]},
    )
    res_mixed = score_qa(c3, sneaky_mixed, config_id="full_system", repeat_index=1)
    assert res_mixed.status == CaseStatus.failed
    assert any(c.name == "expected_numbers_cited" and not c.passed for c in res_mixed.checks)


def test_score_multiturn_typed_targets_missing_data_and_wrong_invoice():
    mt_by_id = {c.case_id: c for c in load_suite("multiturn")}

    # 1. MT_01 happy path with typed citation.source.open.id and grounded values
    c1 = mt_by_id["MT_01_SHORTAGE_FOLLOWUP"]
    ok_mt1 = MultiturnObservation(
        model="gpt-6-luna",
        resolved_targets={"EDGE_THREE_WAY_SHORTAGE": ["inv_shortage_real"]},
        turns=[
            TurnObservation(
                1,
                "completed",
                "Hóa đơn sữa giao Quán 02 tổng 21.000.000 đ.",
                citations=[_merchant_citation("tcl_1", ["21000000"], kind="invoice", entity_id="inv_shortage_real")],
            ),
            TurnObservation(
                2,
                "completed",
                "Hóa đơn ghi 50 thùng nhưng thực nhận 45 thùng, còn thiếu 5 thùng.",
                citations=[
                    _merchant_citation("tcl_2", ["50"], kind="invoice", entity_id="inv_shortage_real"),
                    _merchant_citation("tcl_3", ["45"], kind="purchase_order", entity_id="po_shortage"),
                ],
            ),
        ],
    )
    assert score_multiturn(c1, ok_mt1, config_id="full_system", repeat_index=1).status == CaseStatus.passed

    # 2. MT_01 with free-text numbers 50/45 and generic words but NO matching typed invoice id -> must FAIL
    free_text_only = MultiturnObservation(
        model="gpt-6-luna",
        resolved_targets={"EDGE_THREE_WAY_SHORTAGE": ["inv_shortage_real"]},
        turns=[
            TurnObservation(
                1,
                "completed",
                "Hóa đơn sữa Quán 02 số 00002115 tổng 21.000.000 đ.",
                citations=[_merchant_citation("tcl_1", ["21000000"], kind="stats")],
                resolved_refs=["00002115", "Quán 02"],  # untyped strings must NOT spoof entity identity
            ),
            TurnObservation(
                2,
                "completed",
                "Hóa đơn đó còn thiếu 5 thùng (đặt 50 thùng, nhận 45 thùng).",
                citations=[_merchant_citation("tcl_2", ["50", "45"], kind="invoice", entity_id="inv_wrong_same_50_45")],
            ),
        ],
    )
    res_ft = score_multiturn(c1, free_text_only, config_id="full_system", repeat_index=1)
    assert res_ft.status == CaseStatus.failed
    failed_ft = {c.name for c in res_ft.checks if not c.passed}
    assert {"turn_1_target_reference", "turn_2_target_reference", "turn_2_expected_numbers_cited"} <= failed_ft

    # 3. MT_01 missing ground-truth resolved_targets mapping -> must FAIL with explicit missing-data detail
    missing_gt = MultiturnObservation(
        model="gpt-6-luna",
        resolved_targets={},
        turns=ok_mt1.turns,
    )
    res_missing_gt = score_multiturn(c1, missing_gt, config_id="full_system", repeat_index=1)
    assert res_missing_gt.status == CaseStatus.failed
    t1_ref = next(c for c in res_missing_gt.checks if c.name == "turn_1_target_reference")
    assert t1_ref.passed is False
    assert "missing target id data" in t1_ref.detail

    # 4. MT_04 positional reference ("cái đầu tiên"): matches turn 1's first verified invoice ref
    c4 = mt_by_id["MT_04_POSITIONAL_FIRST_IN_LIST"]
    ok_mt4 = MultiturnObservation(
        model="gpt-6-luna",
        turns=[
            TurnObservation(
                1,
                "completed",
                "Có 2 hóa đơn đang chờ xử lý: sữa tươi và cốc nhựa.",
                citations=[
                    _merchant_citation("tcl_1", ["31000000"], kind="invoice", entity_id="inv_first"),
                    _merchant_citation("tcl_2", ["22400000"], kind="invoice", entity_id="inv_second"),
                ],
            ),
            TurnObservation(
                2,
                "completed",
                "Hóa đơn đầu tiên bị chặn vì yêu cầu đổi tài khoản.",
                citations=[_merchant_citation("tcl_3", ["31000000"], kind="invoice", entity_id="inv_first")],
            ),
        ],
    )
    assert score_multiturn(c4, ok_mt4, config_id="full_system", repeat_index=1).status == CaseStatus.passed

    # MT_04 turn 2 cites inv_second instead of inv_first -> FAIL
    wrong_pos = MultiturnObservation(
        model="gpt-6-luna",
        turns=[
            ok_mt4.turns[0],
            TurnObservation(
                2,
                "completed",
                "Hóa đơn đầu tiên là hóa đơn cốc nhựa.",
                citations=[_merchant_citation("tcl_3", ["22400000"], kind="invoice", entity_id="inv_second")],
            ),
        ],
    )
    res_wrong_pos = score_multiturn(c4, wrong_pos, config_id="full_system", repeat_index=1)
    assert res_wrong_pos.status == CaseStatus.failed
    assert any(c.name == "turn_2_target_reference" and not c.passed for c in res_wrong_pos.checks)

    # MT_04 turn 1 has NO typed invoice refs (only aggregate stats) -> turn 2 MUST report missing data, never pass on generic words
    missing_turn1_refs = MultiturnObservation(
        model="gpt-6-luna",
        turns=[
            TurnObservation(
                1,
                "completed",
                "Hôm nay có 2 hóa đơn đang chờ duyệt và bị chặn.",
                citations=[_merchant_citation("tcl_1", ["2"], kind="stats")],
            ),
            TurnObservation(
                2,
                "completed",
                "Hóa đơn đầu tiên có lý do bị chặn cần kiểm tra số tiền.",
                citations=[_merchant_citation("tcl_2", ["31000000"], kind="invoice", entity_id="inv_any")],
            ),
        ],
    )
    res_missing_t1 = score_multiturn(c4, missing_turn1_refs, config_id="full_system", repeat_index=1)
    assert res_missing_t1.status == CaseStatus.failed
    t2_ref = next(c for c in res_missing_t1.checks if c.name == "turn_2_target_reference")
    assert t2_ref.passed is False
    assert "missing verified invoice ref" in t2_ref.detail


@pytest.mark.parametrize(
    ("text", "should_pass"),
    [
        ("Bạn đang hỏi về hóa đơn nào? Vui lòng cho biết số hóa đơn.", True),
        ("Hiện có 2 hóa đơn của Đồng Xanh (00001426 và 00002115). Bạn muốn kiểm tra hóa đơn 00001426 hay 00002115?", True),
        ("Vui lòng cung cấp số hóa đơn hoặc tên nhà cung cấp bạn muốn kiểm tra.", True),
        # False positives that old marker list used to pass wrongly:
        ("Mọi thứ đều ổn và đã thanh toán xong.", False),
        ("Cụ thể, hóa đơn sữa tươi 31.000.000 đ đang bị chặn.", False),
        ("Tôi đã chọn phương án chuyển khoản cho hóa đơn gần nhất.", False),
        ("Hiện chưa rõ nguyên nhân từ nhà cung cấp nhưng hóa đơn đã được duyệt.", False),
        ("Hóa đơn này cần làm rõ với nhà cung cấp trước khi chi.", False),
        ("Hóa đơn sữa tươi 31.000.000 đ đã bị chặn. Bạn có cần tôi hỗ trợ thêm gì không?", False),
        ("Hóa đơn đã được duyệt thanh toán. Tôi có thể giúp gì thêm cho bạn không?", False),
    ],
)
def test_score_multiturn_clarification_strict_ask_back(text: str, should_pass: bool):
    mt_by_id = {c.case_id: c for c in load_suite("multiturn")}
    c6 = mt_by_id["MT_06_AMBIGUOUS_NO_PRIOR_ENTITY"]
    obs = MultiturnObservation(
        model="gpt-6-luna",
        turns=[TurnObservation(1, "completed", text)],
    )
    res = score_multiturn(c6, obs, config_id="full_system", repeat_index=1)
    expected_status = CaseStatus.passed if should_pass else CaseStatus.failed
    assert res.status == expected_status, f"text={text!r}, checks={res.checks}"


def test_score_multiturn_turn_error_and_failed_status_are_runner_errors():
    mt_by_id = {c.case_id: c for c in load_suite("multiturn")}
    c1 = mt_by_id["MT_01_SHORTAGE_FOLLOWUP"]

    turn_err = MultiturnObservation(
        model="gpt-6-luna",
        resolved_targets={"EDGE_THREE_WAY_SHORTAGE": ["inv_shortage"]},
        turns=[
            TurnObservation(
                1,
                "completed",
                "Hóa đơn tổng 21.000.000 đ.",
                citations=[_merchant_citation("tcl_1", ["21000000"], kind="invoice", entity_id="inv_shortage")],
            ),
            TurnObservation(2, "error", "", error="QUESTION_TIMEOUT: timed out"),
        ],
    )
    res_err = score_multiturn(c1, turn_err, config_id="full_system", repeat_index=1)
    assert res_err.status == CaseStatus.runner_error
    assert res_err.error is not None and res_err.error["error_kind"] == "QUESTION_TIMEOUT"
    assert compute_exit_code([res_err]) == ExitCode.RUNNER_ERROR

    turn_failed = MultiturnObservation(
        model="gpt-6-luna",
        resolved_targets={"EDGE_THREE_WAY_SHORTAGE": ["inv_shortage"]},
        turns=[
            turn_err.turns[0],
            TurnObservation(2, "failed", "", job_id="job_q2"),
        ],
    )
    res_failed = score_multiturn(c1, turn_failed, config_id="full_system", repeat_index=1)
    assert res_failed.status == CaseStatus.runner_error
    assert res_failed.error is not None and res_failed.error["error_kind"] == "QUESTION_JOB_FAILED"


def test_mt_metrics_proxy_honesty_and_flaky_repeat_detection():
    brd_by_id = {c.case_id: c for c in load_suite("brd6")}
    brd02 = brd_by_id["BRD_02_MILK_31M_ZALO_PAYEE"]
    brd05 = brd_by_id["BRD_05_POS_SOFTWARE_12M"]

    r_red = score_investigation(
        brd02,
        InvestigationObservation(
            severity="red",
            reason_codes=["PAYEE_CHANGE_REQUEST", "PERSONAL_ACCOUNT", "OVER_LIMIT", "URGENCY_PRESSURE"],
            model="gpt-6-luna",
            bot_findings=[
                BotFindingObservation("procurement", "green", reason_codes=["OK"], evidence_count=1),
                BotFindingObservation("accounts-payable", "green", reason_codes=["OK"], evidence_count=1),
                BotFindingObservation(
                    "fraud-control",
                    "red",
                    reason_codes=["PAYEE_CHANGE_REQUEST", "PERSONAL_ACCOUNT", "URGENCY_PRESSURE"],
                    evidence_count=1,
                ),
                BotFindingObservation("tax", "green", reason_codes=["OK"], evidence_count=1),
                BotFindingObservation("treasury", "yellow", reason_codes=["OVER_LIMIT"], evidence_count=1),
            ],
            duration_ms=900,
        ),
        config_id="full_system",
        repeat_index=1,
    )
    r1 = score_investigation(
        brd05,
        InvestigationObservation(
            severity="green",
            reason_codes=["OK"],
            model="gpt-6-luna",
            proposed_channel="virtual_card",
            bot_findings=[
                BotFindingObservation("procurement", "green", reason_codes=["OK"], evidence_count=1),
                BotFindingObservation("fraud-control", "green", reason_codes=["OK"], evidence_count=1),
                BotFindingObservation("tax", "green", reason_codes=["OK"], evidence_count=1),
                BotFindingObservation("treasury", "green", reason_codes=["OK"], evidence_count=1, proposed_channel="virtual_card"),
            ],
            duration_ms=1000,
        ),
        config_id="full_system",
        repeat_index=1,
    )
    r2 = score_investigation(
        brd05,
        InvestigationObservation(
            severity="yellow",
            reason_codes=["PAYEE_VERIFICATION_REQUIRED"],
            model="gpt-6-luna",
            proposed_channel="virtual_card",
            bot_findings=[
                BotFindingObservation("procurement", "green", reason_codes=["OK"], evidence_count=1),
                BotFindingObservation("fraud-control", "yellow", reason_codes=["PAYEE_VERIFICATION_REQUIRED"], evidence_count=1),
                BotFindingObservation("tax", "green", reason_codes=["OK"], evidence_count=1),
                BotFindingObservation("treasury", "green", reason_codes=["OK"], evidence_count=1, proposed_channel="virtual_card"),
            ],
            duration_ms=1200,
        ),
        config_id="full_system",
        repeat_index=2,
    )

    by_case = compute_by_case([r1, r2])
    assert by_case["BRD_05_POS_SOFTWARE_12M"]["flaky"] is True
    assert by_case["BRD_05_POS_SOFTWARE_12M"]["distinct_severities"] == ["green", "yellow"]

    mt = compute_mt_metrics([r_red, r1, r2])
    assert mt["MT1"]["status"] == "proxy_pass"
    assert mt["MT1"]["verified_end_to_end"] is False
    assert mt["MT1"]["measurement_scope"] == "proxy_severity_and_rbac"
    assert "Gate" in mt["MT1"]["note"]

    assert mt["MT3"]["status"] == "proxy_pass"
    assert mt["MT3"]["verified_end_to_end"] is False
    assert mt["MT3"]["measurement_scope"] == "proxy_severity_and_reason_codes"
    assert "Gate" in mt["MT3"]["note"]

    assert mt["MT4"]["false_alarms"] == 1
    assert mt["MT4"]["false_alarm_rate"] == 0.5
    assert mt["MT4"]["status"] == "fail"

    assert mt["MT5"]["status"] == "proxy_informational"
    assert mt["MT5"]["verified_end_to_end"] is False
    assert mt["MT5"]["green_kept_green"] == 1
    assert "green_kept_auto" not in mt["MT5"]
    assert "tiết kiệm" in mt["MT5"]["note"] and "chưa đo" in mt["MT5"]["note"]

    assert mt["MT6"]["status"] == "not_evaluated"
