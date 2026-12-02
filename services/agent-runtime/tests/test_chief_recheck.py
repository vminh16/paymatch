"""Kế toán trưởng re-asks a bot once on a judgment red; the re-check may lower it to yellow, never to green (02/12)."""

from paymatch_contracts.internal import FindingForSupervisor, ReasonCode, Severity

from agent_runtime.domain.models import BotFindingOutput
from agent_runtime.domain.safety import build_finding_submission, floor_recheck_submission, needs_recheck


def _finding(*codes: ReasonCode, severity: Severity = Severity.red) -> FindingForSupervisor:
    return FindingForSupervisor(finding_id="fnd_01M8FTWQ124MXB7TJXY0TY5XG1", bot_id="b", severity=severity, reason_codes=list(codes), evidence=[])


def _submission(code: ReasonCode, severity: Severity):
    out = BotFindingOutput(severity_reported=severity, reason_codes=[code], reason="Kiểm lại", evidence=[], provenance="trusted")
    return build_finding_submission(bot_id="fraud-control", bot_version=1, skill_version=1, prompt_hash="h", output=out, tool_calls=[])


def test_only_judgment_reds_are_rechecked() -> None:
    assert needs_recheck(_finding(ReasonCode.DUPLICATE_INVOICE))
    assert needs_recheck(_finding(ReasonCode.PAYEE_CHANGE_REQUEST))
    assert not needs_recheck(_finding(ReasonCode.OFFICIAL_FRAUD_LIST))  # a trusted tool decides it, asking again changes nothing
    assert not needs_recheck(_finding(ReasonCode.PRICE_ABOVE_CONTRACT, severity=Severity.yellow))


def test_recheck_that_finds_nothing_lands_on_yellow_not_green() -> None:
    sub = floor_recheck_submission(_submission(ReasonCode.OK, Severity.green))
    assert sub.severity_reported.value == "yellow"
    assert [c.value for c in sub.reason_codes] == ["BOT_INVALID_OUTPUT"]
    assert "Kế toán trưởng cho kiểm lại" in sub.reason


def test_recheck_that_confirms_red_is_unchanged() -> None:
    sub = _submission(ReasonCode.HIDDEN_INSTRUCTION, Severity.red)
    assert floor_recheck_submission(sub) is sub
