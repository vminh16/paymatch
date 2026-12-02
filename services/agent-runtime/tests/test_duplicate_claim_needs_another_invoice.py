"""A bot's DUPLICATE_INVOICE must point at a different invoice in the ledger, never at the invoice itself (02/12)."""

from paymatch_contracts.internal import EvidenceRef, Kind1, ReasonCode, Severity

from agent_runtime.domain.models import BotFindingOutput, RecordedToolCall
from agent_runtime.domain.safety import build_finding_submission

TCL = "tcl_01M8FTWQ124MXB7TJXY0TY5XG1"
THIS = {"invoice_id": "inv_01M8FTWQ124MXB7TJXY0TY5XA1", "number": "00001425", "amount_vnd": 26500000, "is_this_invoice": True}


def _submit(entries: list[dict]):
    call = RecordedToolCall(tool_call_id=TCL, tool_id="payables_ledger", provenance="trusted", data={"entries": entries})
    out = BotFindingOutput(
        severity_reported=Severity.red, reason_codes=[ReasonCode.DUPLICATE_INVOICE], reason="Trùng hóa đơn đã trả",
        evidence=[EvidenceRef(kind=Kind1.tool_call, ref_id=TCL, tool_call_id=TCL)], provenance="trusted",
    )
    return build_finding_submission(bot_id="accounts-payable", bot_version=1, skill_version=1, prompt_hash="h", output=out, tool_calls=[call])


def test_ledger_holding_only_this_invoice_drops_the_claim_to_yellow() -> None:
    other = {"invoice_id": "inv_01M8FTWQ124MXB7TJXY0TY5XA2", "number": "00001300", "amount_vnd": 18000000, "is_this_invoice": False}
    sub = _submit([THIS, other])
    assert sub.severity_reported == Severity.yellow
    assert ReasonCode.DUPLICATE_INVOICE not in sub.reason_codes


def test_another_invoice_with_the_same_amount_keeps_it_red() -> None:
    copy = {"invoice_id": "inv_01M8FTWQ124MXB7TJXY0TY5XA2", "number": "00001426", "amount_vnd": 26500000, "is_this_invoice": False}
    sub = _submit([THIS, copy])
    assert sub.severity_reported == Severity.red
    assert sub.reason_codes == [ReasonCode.DUPLICATE_INVOICE]


def test_ledger_without_the_marker_cannot_back_the_claim() -> None:
    unmarked = [{k: v for k, v in THIS.items() if k != "is_this_invoice"}]
    assert _submit(unmarked).severity_reported == Severity.yellow
