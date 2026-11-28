"""Vendor account name and step-up payload rules."""

from collections.abc import Mapping
from typing import Any
from unicodedata import category, normalize

_LEGAL_FORMS = {
    "CTY": "CONG TY",
    "CTCP": "CONG TY CO PHAN",
    "CP": "CO PHAN",
    "TNHH": "TRACH NHIEM HUU HAN",
}


def _normalize_name(name: str) -> str:
    letters = (
        char if char.isalnum() else " "
        for char in normalize("NFD", name.upper().replace("Đ", "D").replace("&", " VA "))
        if not category(char).startswith("M")
    )
    return " ".join(_LEGAL_FORMS.get(word, word) for word in "".join(letters).split())


def account_name_matches_vendor(vendor_name: str, account_name: str) -> bool:
    normalized = _normalize_name(account_name)
    return bool(normalized) and normalized == _normalize_name(vendor_name)


def vendor_verification_approval_payload(row: Mapping[str, Any], evidence_note: str | None) -> dict[str, Any]:
    account = row["proposed_account"]
    return {
        "target_status": row["target_status"],
        "proposed_account": {field: account[field] for field in ("bank_code", "account_number", "account_name")},
        "callback_result": (row["callback"] or {}).get("result"),
        "evidence_note": evidence_note,
    }
