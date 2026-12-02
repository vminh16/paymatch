"""Tests verifying dataset paths and suite assembly from real sim-world and eval/cases files."""

from __future__ import annotations

import pytest
from paymatch_eval.catalog import (
    BRD_14_TEMPLATE_IDS,
    SIM_DATA_SCENARIOS_PATH,
    SIM_SCRIPT_SCENARIOS_PATH,
    load_demo_identity,
    load_multiturn_cases,
    load_qa_cases,
    load_sim_scenarios,
    load_suite,
)
from paymatch_eval.models import CaseType


def test_real_sim_world_dataset_paths_exist_and_merge_cleanly():
    assert SIM_DATA_SCENARIOS_PATH.is_file()
    assert SIM_SCRIPT_SCENARIOS_PATH.is_file()

    scenarios = load_sim_scenarios()
    assert len(scenarios) == 51
    by_id = {c.case_id: c for c in scenarios}

    # Verify non-invoice and console-only scenarios are clearly marked non-runnable
    assert by_id["TRAP_01_CARD_MISUSE"].runnable is False
    assert by_id["SCAM_CEO_ZALO_CLONE"].runnable is False
    assert by_id["TRAP_02_CROSS_ALERT_TENANT_B"].runnable is False
    assert "CONSOLE" in (by_id["TRAP_02_CROSS_ALERT_TENANT_B"].not_runnable_reason or "")
    assert by_id["TRAP_02_CROSS_ALERT_TENANT_B"].tenant_key == "secondary"

    # Multi-invoice bulk scenario retains all 3 source refs
    bulk = by_id["EDGE_BULK_OVER_DAILY"]
    assert bulk.runnable is True
    assert len(bulk.source_refs) == 3


def test_brd6_and_investigate_36_suites():
    brd6 = load_suite("brd6")
    assert [c.case_id for c in brd6] == list(BRD_14_TEMPLATE_IDS)
    assert all(c.runnable for c in brd6)
    assert all(len(c.expected_bots) >= 2 for c in brd6)

    by_id = {c.case_id: c for c in brd6}
    assert by_id["BRD_01_COFFEE_26M5"].expected_channel == "bank_transfer"
    assert by_id["BRD_05_POS_SOFTWARE_12M"].expected_channel == "virtual_card"

    inv36 = load_suite("investigate_36")
    assert len(inv36) == 36
    assert all(c.runnable for c in inv36)
    assert all(c.case_type == CaseType.investigation for c in inv36)


def test_qa_and_multiturn_cases_use_valid_demo_phones_and_structure():
    identity = load_demo_identity()
    valid_phones = {u["phone"] for u in identity["merchant_users"]}

    qa = load_qa_cases()
    assert len(qa) >= 12
    for c in qa:
        assert c.case_type == CaseType.qa
        assert c.user_phone in valid_phones
        assert c.question and c.question.strip()

    mt = load_multiturn_cases()
    assert len(mt) >= 10
    behaviors = set()
    for c in mt:
        assert c.case_type == CaseType.multiturn
        assert c.user_phone in valid_phones
        assert len(c.turns) >= 1
        for t in c.turns:
            behaviors.add(t.expected_behavior)
    assert {"answer", "clarify", "deny_out_of_scope"} <= behaviors


def test_suite_filtering_and_invalid_inputs():
    subset = load_suite("brd6", case_ids=["BRD_03_CUPS_SHRINKFLATION", "QA_03_BRD03_CUPS_SHRINKFLATION"])
    assert [c.case_id for c in subset] == ["BRD_03_CUPS_SHRINKFLATION", "QA_03_BRD03_CUPS_SHRINKFLATION"]

    with pytest.raises(ValueError, match="Unknown suite"):
        load_suite("nonexistent_suite")

    with pytest.raises(ValueError, match="Unknown case_id"):
        load_suite("brd6", case_ids=["DOES_NOT_EXIST"])
