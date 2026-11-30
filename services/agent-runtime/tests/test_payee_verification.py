"""Option (a): a payee suspicion with no content citation becomes a yellow call-back (agent-runtime.md §5a)."""

from paymatch_contracts.internal import EvidenceRef, Kind1, ReasonCode, Severity

from agent_runtime.domain.models import BotFindingOutput, RecordedToolCall
from agent_runtime.domain.safety import build_finding_submission

TCL = "tcl_01M8FTWQ124MXB7TJXY0TY5XG1"
MSG = "msg_01M8FTWQ124MXB7TJXY0TY5XG2"
CALL = RecordedToolCall(tool_call_id=TCL, tool_id="inbox", provenance="untrusted", data={"messages": [{"message_id": MSG}]})


def _submit(evidence: list[EvidenceRef]):
    out = BotFindingOutput(
        severity_reported=Severity.red,
        reason_codes=[ReasonCode.PAYEE_CHANGE_REQUEST, ReasonCode.PERSONAL_ACCOUNT],
        reason="TK lệch",
        evidence=evidence,
        provenance="untrusted",
    )
    return build_finding_submission(
        bot_id="fraud-control", bot_version=1, skill_version=1, prompt_hash="h", output=out, tool_calls=[CALL]
    )


def test_uncited_payee_suspicion_becomes_yellow_verification() -> None:
    sub = _submit([EvidenceRef(kind=Kind1.tool_call, ref_id=TCL, tool_call_id=TCL)])
    assert sub.severity_reported == Severity.yellow
    assert sub.reason_codes == [ReasonCode.PAYEE_VERIFICATION_REQUIRED]


def test_payee_change_citing_a_message_stays_red() -> None:
    sub = _submit([EvidenceRef(kind=Kind1.message, ref_id=MSG, tool_call_id=TCL)])
    assert sub.severity_reported == Severity.red
    assert ReasonCode.PAYEE_CHANGE_REQUEST in sub.reason_codes


# Code arbitrates (30/11): the trusted registry says the invoice account is verified.
REG = "tcl_01M8FTWQ124MXB7TJXY0TY5XG3"
DOC = "doc_01M8FTWQ124MXB7TJXY0TY5XG4"


def _registry(match: str) -> RecordedToolCall:
    return RecordedToolCall(tool_call_id=REG, tool_id="vendor_registry", provenance="trusted", data={"invoice_account_match": match})


def _payee_change(evidence: list[EvidenceRef], match: str):
    out = BotFindingOutput(
        severity_reported=Severity.red, reason_codes=[ReasonCode.PAYEE_CHANGE_REQUEST], reason="TK trên hóa đơn không khớp",
        evidence=evidence, provenance="untrusted",
    )
    inbox = RecordedToolCall(tool_call_id=TCL, tool_id="invoices", provenance="untrusted",
                             data={"messages": [{"message_id": MSG}], "document_id": DOC})
    return build_finding_submission(
        bot_id="fraud-control", bot_version=1, skill_version=1, prompt_hash="h", output=out, tool_calls=[inbox, _registry(match)]
    )


INVOICE_ONLY = [EvidenceRef(kind=Kind1.invoice_document, ref_id=DOC, tool_call_id=TCL), EvidenceRef(kind=Kind1.tool_call, ref_id=REG, tool_call_id=REG)]


def test_matches_verified_with_invoice_only_evidence_becomes_yellow() -> None:
    sub = _payee_change(INVOICE_ONLY, "matches_verified")
    assert sub.severity_reported == Severity.yellow
    assert sub.reason_codes == [ReasonCode.PAYEE_VERIFICATION_REQUIRED]
    assert "khớp TK đã xác minh" in sub.reason


def test_matches_verified_but_citing_a_message_stays_red() -> None:
    sub = _payee_change([*INVOICE_ONLY, EvidenceRef(kind=Kind1.message, ref_id=MSG, tool_call_id=TCL)], "matches_verified")
    assert sub.severity_reported == Severity.red
    assert sub.reason_codes == [ReasonCode.PAYEE_CHANGE_REQUEST]


def test_account_not_in_registry_stays_red() -> None:
    sub = _payee_change(INVOICE_ONLY, "not_in_registry")
    assert sub.severity_reported == Severity.red
    assert sub.reason_codes == [ReasonCode.PAYEE_CHANGE_REQUEST]
