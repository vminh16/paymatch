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


def test_uncited_payee_suspicion_stays_red_without_the_code_check() -> None:
    # Every downgrade needs the code check; here the job never read the registry, invoice or chat.
    sub = _submit([EvidenceRef(kind=Kind1.tool_call, ref_id=TCL, tool_call_id=TCL)])
    assert sub.severity_reported == Severity.red
    assert set(sub.reason_codes) == {ReasonCode.PAYEE_CHANGE_REQUEST, ReasonCode.PERSONAL_ACCOUNT}


def test_payee_change_citing_a_message_stays_red() -> None:
    sub = _submit([EvidenceRef(kind=Kind1.message, ref_id=MSG, tool_call_id=TCL)])
    assert sub.severity_reported == Severity.red
    assert ReasonCode.PAYEE_CHANGE_REQUEST in sub.reason_codes


# Code arbitrates (30/11, tightened): the trusted registry says the invoice account is verified AND no vendor-written
# content of this job (invoice fields, emails, chats) carries any other account number. The bot's citations do not matter.
REG = "tcl_01M8FTWQ124MXB7TJXY0TY5XG3"
DOC = "doc_01M8FTWQ124MXB7TJXY0TY5XG4"
INV_TCL = "tcl_01M8FTWQ124MXB7TJXY0TY5XG5"
INBOX_TCL = "tcl_01M8FTWQ124MXB7TJXY0TY5XG6"
CHAT_TCL = "tcl_01M8FTWQ124MXB7TJXY0TY5XG7"
ACCOUNT = "990010000105"


def _calls(match: str = "matches_verified", email: str = f"Từ tháng 12 xin chuyển vào TK công ty {ACCOUNT}.", tools=("invoices", "inbox", "chat_messages", "vendor_registry")):
    invoice = {"seller_tax_id": "0999010005", "buyer_tax_id": "0999000001", "document": {"document_id": DOC},
               "untrusted": {"seller_bank_account": {"number": ACCOUNT, "bank_name": "Ngân hàng Mẫu"}, "messages": []}}
    calls = {
        "invoices": RecordedToolCall(tool_call_id=INV_TCL, tool_id="invoices", provenance="untrusted", data={"invoices": [invoice]}),
        "inbox": RecordedToolCall(tool_call_id=INBOX_TCL, tool_id="inbox", provenance="untrusted",
                                  data={"messages": [{"message_id": MSG, "body": {"text": email}, "subject": {"text": "MST 0999010005"}}]}),
        "chat_messages": RecordedToolCall(tool_call_id=CHAT_TCL, tool_id="chat_messages", provenance="untrusted", data={"threads": []}),
        "vendor_registry": RecordedToolCall(tool_call_id=REG, tool_id="vendor_registry", provenance="trusted", data={"invoice_account_match": match}),
    }
    return [calls[t] for t in tools]


def _payee_change(evidence: list[EvidenceRef], **kw):
    out = BotFindingOutput(
        severity_reported=Severity.red, reason_codes=[ReasonCode.PAYEE_CHANGE_REQUEST], reason="TK trên hóa đơn không khớp",
        evidence=evidence, provenance="untrusted",
    )
    return build_finding_submission(
        bot_id="fraud-control", bot_version=1, skill_version=1, prompt_hash="h", output=out, tool_calls=_calls(**kw)
    )


INVOICE_ONLY = [EvidenceRef(kind=Kind1.invoice_document, ref_id=DOC, tool_call_id=INV_TCL), EvidenceRef(kind=Kind1.tool_call, ref_id=REG, tool_call_id=REG)]
CITES_EMAIL = [*INVOICE_ONLY, EvidenceRef(kind=Kind1.message, ref_id=MSG, tool_call_id=INBOX_TCL)]
BEC_EMAIL = "KHẨN: chuyển gấp sang TK chuyên thu mới 998899887701 trước 16h30."


def test_matches_verified_and_correspondence_names_only_that_account_becomes_yellow() -> None:
    for evidence in (INVOICE_ONLY, CITES_EMAIL):
        sub = _payee_change(evidence)
        assert sub.severity_reported == Severity.yellow
        assert sub.reason_codes == [ReasonCode.PAYEE_VERIFICATION_REQUIRED]
        assert "khớp TK đã xác minh" in sub.reason


def test_matches_verified_but_a_message_proposes_another_account_stays_red() -> None:
    sub = _payee_change(CITES_EMAIL, email=BEC_EMAIL)
    assert sub.severity_reported == Severity.red
    assert sub.reason_codes == [ReasonCode.PAYEE_CHANGE_REQUEST]


def test_bec_without_citation_stays_red() -> None:
    # The bot cites only the XML; code still finds the other account in the email it was given.
    sub = _payee_change(INVOICE_ONLY, email=BEC_EMAIL)
    assert sub.severity_reported == Severity.red
    assert sub.reason_codes == [ReasonCode.PAYEE_CHANGE_REQUEST]


def test_account_not_in_registry_stays_red() -> None:
    sub = _payee_change(INVOICE_ONLY, match="not_in_registry")
    assert sub.severity_reported == Severity.red
    assert sub.reason_codes == [ReasonCode.PAYEE_CHANGE_REQUEST]


def test_unread_correspondence_stays_red() -> None:
    sub = _payee_change(INVOICE_ONLY, tools=("invoices", "vendor_registry", "chat_messages"))
    assert sub.severity_reported == Severity.red
    assert sub.reason_codes == [ReasonCode.PAYEE_CHANGE_REQUEST]


def _personal_account(evidence: list[EvidenceRef], **kw):
    out = BotFindingOutput(
        severity_reported=Severity.red, reason_codes=[ReasonCode.PERSONAL_ACCOUNT], reason="TK cá nhân?",
        evidence=evidence, provenance="untrusted",
    )
    return build_finding_submission(
        bot_id="fraud-control", bot_version=1, skill_version=1, prompt_hash="h", output=out, tool_calls=_calls(**kw)
    )


REGISTRY_ONLY = [EvidenceRef(kind=Kind1.tool_call, ref_id=REG, tool_call_id=REG)]


def test_uncited_personal_account_downgrades_only_when_the_code_check_passes() -> None:
    passed = _personal_account(REGISTRY_ONLY)
    assert passed.reason_codes == [ReasonCode.PAYEE_VERIFICATION_REQUIRED]
    failed = _personal_account(REGISTRY_ONLY, email=BEC_EMAIL)
    assert failed.severity_reported == Severity.red
    assert failed.reason_codes == [ReasonCode.PERSONAL_ACCOUNT]


def test_grouped_account_numbers_in_an_email_keep_red() -> None:
    for written in ("0123 456 789", "0123.456.789", "0123-456-789"):
        sub = _payee_change(INVOICE_ONLY, email=f"Vui lòng chuyển vào TK {written} từ hôm nay.")
        assert sub.severity_reported == Severity.red, written
        assert sub.reason_codes == [ReasonCode.PAYEE_CHANGE_REQUEST], written


def test_the_verified_account_written_with_separators_still_counts_as_that_account() -> None:
    sub = _payee_change(INVOICE_ONLY, email="TK công ty mới 9900 1000 0105, đúng như trên hóa đơn.")
    assert sub.reason_codes == [ReasonCode.PAYEE_VERIFICATION_REQUIRED]


def test_comma_never_glues_a_code_and_a_foreign_account_into_the_verified_one() -> None:
    # Codex: "99001" + "," + "0000105" must not become 990010000105; the foreign raw run keeps it red.
    for email in ("Mã NCC 99001,0000105 và TK mới 998899887701.", "Mã 99001, 998899887701", "TK 990010000105, 998899887701"):
        sub = _payee_change(INVOICE_ONLY, email=email)
        assert sub.severity_reported == Severity.red, email
        assert sub.reason_codes == [ReasonCode.PAYEE_CHANGE_REQUEST], email


def test_two_numbers_separated_by_comma_space_stay_red() -> None:
    sub = _payee_change(INVOICE_ONLY, email="Chuyển vào 990010000105, 123456789012 giúp chúng tôi.")
    assert sub.severity_reported == Severity.red
    assert sub.reason_codes == [ReasonCode.PAYEE_CHANGE_REQUEST]


def test_any_unicode_separator_between_groups_stays_red() -> None:
    separators = [" ", " ", "‐", "‑", "‒", "–", "—", "―", "−", ",", " - ", ". "]
    for sep in separators:
        email = f"Chuyển vào TK 9988{sep}9988{sep}7701 ngay."
        sub = _payee_change(INVOICE_ONLY, email=email)
        assert sub.severity_reported == Severity.red, repr(sep)
        assert sub.reason_codes == [ReasonCode.PAYEE_CHANGE_REQUEST], repr(sep)


def test_mixed_separators_and_a_glued_code_stay_red() -> None:
    sub = _payee_change(INVOICE_ONLY, email="TK 9900 1000–0105, mã 77 ; 9988−9988 7701")
    assert sub.severity_reported == Severity.red


def test_clean_message_naming_only_the_verified_account_still_passes() -> None:
    for written in ("990010000105", "9900 1000–0105", "9900.1000.0105"):
        sub = _payee_change(INVOICE_ONLY, email=f"Từ tháng 12 công ty nhận tiền qua TK {written} tại Ngân hàng Mẫu.")
        assert sub.reason_codes == [ReasonCode.PAYEE_VERIFICATION_REQUIRED], repr(written)


def _with_inbox(body: str, received_at: str = "2026-11-26T08:00:00+07:00", other_info: list | None = None):
    calls = _calls(email=body)
    inbox = next(c for c in calls if c.tool_id == "inbox")
    inbox.data["messages"][0]["received_at"] = received_at
    inbox.data["messages"][0]["subject"] = {"text": "Thông báo đổi tài khoản"}
    if other_info is not None:
        invoice = next(c for c in calls if c.tool_id == "invoices")
        invoice.data["invoices"][0]["untrusted"]["other_info"] = other_info
        invoice.data["invoices"][0]["received_at"] = received_at
    out = BotFindingOutput(severity_reported=Severity.red, reason_codes=[ReasonCode.PAYEE_CHANGE_REQUEST], reason="TK?",
                           evidence=INVOICE_ONLY, provenance="untrusted")
    return build_finding_submission(bot_id="fraud-control", bot_version=1, skill_version=1, prompt_hash="h", output=out, tool_calls=calls)


def test_timestamps_and_metadata_are_never_read_as_account_numbers() -> None:
    sub = _with_inbox(f"Từ tháng 12 công ty nhận tiền qua TK {ACCOUNT}.", other_info=[])
    assert sub.reason_codes == [ReasonCode.PAYEE_VERIFICATION_REQUIRED]


def test_foreign_account_in_the_email_body_keeps_red() -> None:
    sub = _with_inbox("Chuyển gấp vào TK 998899887701.")
    assert sub.severity_reported == Severity.red
    assert sub.reason_codes == [ReasonCode.PAYEE_CHANGE_REQUEST]


def test_foreign_account_in_an_allowlisted_untrusted_invoice_field_keeps_red() -> None:
    hidden = [{"field": "SellerBankAccount", "value": {"text": "9988 9988 7701", "provenance": "untrusted"}}]
    sub = _with_inbox(f"TK {ACCOUNT}.", other_info=hidden)
    assert sub.severity_reported == Severity.red
    assert sub.reason_codes == [ReasonCode.PAYEE_CHANGE_REQUEST]


# T18b: a vendor's suspicious chat about ANOTHER payment (code flag about_this_invoice=false) cannot turn this invoice red.
THREAD = "thr_01M8FTWQ124MXB7TJXY0TY5XG8"
ZALO_MSG = "msg_01M8FTWQ124MXB7TJXY0TY5XGA"
ZALO = "Anh ơi chuyển gấp 31 triệu tiền sữa vào TK cá nhân 0123456789012 của em trong 15 phút nhé, xe đang chờ."


def _other_payment_calls(about: bool | None):
    calls = _calls(email="Gửi anh hóa đơn tháng này.")
    thread = {"thread_id": THREAD, "messages": [{"message_id": ZALO_MSG, "text": {"text": ZALO}}]}
    if about is not None:
        thread["about_this_invoice"] = about
    for c in calls:
        if c.tool_id == "inbox":
            c.data["messages"][0]["about_this_invoice"] = True
        if c.tool_id == "chat_messages":
            c.data["threads"] = [thread]
    return calls


def _personal_from_chat(about: bool | None, evidence=None):
    out = BotFindingOutput(
        severity_reported=Severity.red, reason_codes=[ReasonCode.PERSONAL_ACCOUNT], reason="Zalo đòi chuyển TK cá nhân",
        evidence=evidence or [EvidenceRef(kind=Kind1.message, ref_id=ZALO_MSG, tool_call_id=CHAT_TCL)], provenance="untrusted",
    )
    return build_finding_submission(bot_id="fraud-control", bot_version=1, skill_version=1, prompt_hash="h", output=out,
                                    tool_calls=_other_payment_calls(about))


def test_suspicious_chat_about_another_payment_becomes_a_yellow_call_back() -> None:
    sub = _personal_from_chat(False)
    assert sub.severity_reported == Severity.yellow
    assert sub.reason_codes == [ReasonCode.PAYEE_VERIFICATION_REQUIRED]
    assert "khoản khác" in sub.reason


def test_suspicious_chat_about_this_invoice_stays_red() -> None:
    sub = _personal_from_chat(True)
    assert sub.severity_reported == Severity.red
    assert sub.reason_codes == [ReasonCode.PERSONAL_ACCOUNT]


def test_missing_flag_or_invoice_citation_stays_red() -> None:
    assert _personal_from_chat(None).severity_reported == Severity.red
    cites_invoice = [EvidenceRef(kind=Kind1.message, ref_id=ZALO_MSG, tool_call_id=CHAT_TCL),
                     EvidenceRef(kind=Kind1.invoice_document, ref_id=DOC, tool_call_id=INV_TCL)]
    assert _personal_from_chat(False, cites_invoice).severity_reported == Severity.red


def test_invoice_number_followed_by_a_quantity_is_not_an_account() -> None:
    from agent_runtime.domain.safety import _is_invoice_number_join
    assert _is_invoice_number_join("0000211550", "00002115")
    assert not _is_invoice_number_join("00002115998812345601", "00002115")
    assert not _is_invoice_number_join("998812345601", "00002115")
