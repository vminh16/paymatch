import pytest


@pytest.mark.parametrize(
    ("vendor_name", "account_name", "matches"),
    [
        ("Công ty Cổ phần Đồ uống Ánh Dương", "CTCP DO UONG ANH DUONG", True),
        ("CÔNG TY CỔ PHẦN ĐỒ UỐNG", "CTY CP ĐỒ UỐNG", True),
        ("Công ty Trách nhiệm hữu hạn Đá Sạch", "  CTY TNHH, ĐÁ-SẠCH.  ", True),
        ("Công ty TNHH Đá Sạch", "CTY TRACH NHIEM HUU HAN DA SACH", True),
        ("Công ty TNHH Đá Sạch", "Nguyễn Thị Lan", False),
        ("Công ty TNHH Đá Sạch", "Công ty Cổ phần Đá Sạch", False),
        ("Đá 24", "da-24", True),
        ("CÔNG TY TNHH TRỨNG & BƠ SỮA AN NHIÊN", "CONG TY TNHH TRUNG VA BO SUA AN NHIEN", True),
        ("--", "...", False),
    ],
)
def test_vendor_account_name_matches_organisation(vendor_name, account_name, matches):
    from core.merchant.domain.vendor_verification import account_name_matches_vendor

    assert account_name_matches_vendor(vendor_name, account_name) is matches


def test_step_up_payload_uses_only_bound_fields():
    from core.merchant.domain.vendor_verification import vendor_verification_approval_payload

    account = {"bank_code": "VCB", "account_number": "12345678", "account_name": "CTY TNHH DA SACH"}
    row = {
        "target_status": "verified",
        "proposed_account": account,
        "callback": {"result": "confirmed", "note": "Đã gọi"},
        "origin": {"kind": "manual", "ref_id": None},
        "evidence_note": "Stored evidence",
    }
    assert vendor_verification_approval_payload(row, None) == {
        "target_status": "verified",
        "proposed_account": account,
        "callback_result": "confirmed",
        "evidence_note": None,
    }
    assert vendor_verification_approval_payload({**row, "callback": None}, "Request note") == {
        "target_status": "verified",
        "proposed_account": account,
        "callback_result": None,
        "evidence_note": "Request note",
    }
