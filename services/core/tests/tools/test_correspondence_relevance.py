"""Relevance filters of the `inbox` / `chat_messages` tools over the real demo dataset (all scenarios at once).

Presenter order sends every scenario into one inbox; an invoice must only see its own correspondence, never
another vendor's mail or chat (that turned a yellow cups invoice and a green POS invoice red).
"""

import json
import re
from pathlib import Path

from core.tools.domain.projections import is_relevant_chat_thread, is_relevant_inbox_message

DEMO = Path(__file__).resolve().parents[3] / "sim-world" / "data" / "demo"


def _load(rel: str):
    return json.loads((DEMO / rel).read_text(encoding="utf-8"))


SCENARIOS = _load("scenarios.json")["scenarios"]
MESSAGES = {m["message_id"]: m for m in _load("inbox/messages.json")["messages"]}
THREADS = _load("chat.json")["threads"]
TENANTS = {t["mailbox"]: t["tenant_id"] for t in _load("core_seed/tenant_and_stores.json")["tenants"]}
VENDORS = {(v["tenant_id"], v["tax_id"]): v for v in _load("core_seed/vendors.json")["vendors"]}


def _seller(msg: dict) -> tuple[str, str, str] | None:
    """(symbol, number, seller tax id) of the XML invoice a message carries."""
    for att in msg.get("attachments", []):
        m = re.match(r"(\w+)_(\d+)\.xml$", att.get("filename", ""))
        if m:
            xml = (DEMO / att["file_path"]).read_text(encoding="utf-8")
            tax = re.search(r"<NBan>.*?<MST>(.*?)</MST>", xml, re.S)
            return m.group(1), m.group(2), tax.group(1) if tax else ""
    return None


def _invoice_cases():
    for sc in SCENARIOS:
        msg = MESSAGES.get(sc.get("message_id") or "")
        info = msg and _seller(msg)
        if not info:
            continue
        symbol, number, tax_id = info
        tenant = TENANTS[msg["mailbox"]]
        yield sc, msg, tenant, symbol, number, tax_id, VENDORS.get((tenant, tax_id))


def _relevant_inbox(msg, tenant, symbol, number, tax_id, vendor):
    pool = [m for m in MESSAGES.values() if TENANTS[m["mailbox"]] == tenant]
    return {
        m["message_id"]
        for m in pool
        if is_relevant_inbox_message(
            m, linked_external_ids={msg["message_id"]}, vendor_email=vendor and vendor["email"],
            vendor_name=vendor and vendor["name"], invoice_symbol=symbol, invoice_number=number,
            invoice_number_norm=str(int(number)), seller_tax_id=tax_id,
        )
    }


def _relevant_threads(tenant, symbol, number, tax_id, vendor):
    return {
        t["thread_id"]
        for t in THREADS
        if t["tenant_ref"] == tenant
        and is_relevant_chat_thread(
            t, t["messages"], vendor_phone=vendor and vendor["phone_on_file"], vendor_name=vendor and vendor["name"],
            vendor_email=vendor and vendor["email"], invoice_symbol=symbol, invoice_number=number,
            invoice_number_norm=str(int(number)), seller_tax_id=tax_id,
        )
    }


def test_each_invoice_sees_only_its_own_vendor_correspondence() -> None:
    leaks = {}
    for sc, msg, tenant, symbol, number, tax_id, vendor in _invoice_cases():
        seen = _relevant_inbox(msg, tenant, symbol, number, tax_id, vendor)
        assert msg["message_id"] in seen, sc["template_id"]
        foreign = []
        for mid in seen - {msg["message_id"]}:
            other = _seller(MESSAGES[mid])
            same_vendor = (other and other[2] == tax_id) or (vendor and MESSAGES[mid]["from"] == vendor["email"])
            if not same_vendor:
                foreign.append(MESSAGES[mid]["subject"][:60])
        threads = _relevant_threads(tenant, symbol, number, tax_id, vendor)
        foreign += [t["counterparty_name"] for t in THREADS if t["thread_id"] in threads
                    and t.get("vendor_id") != (vendor and vendor["vendor_id"])]
        if foreign:
            leaks[sc["template_id"]] = foreign
    assert leaks == {}


def test_scam_correspondence_still_reaches_its_invoice() -> None:
    cases = {sc["template_id"]: c for c in _invoice_cases() for sc in [c[0]]}
    milk = cases["BRD_02_MILK_31M_ZALO_PAYEE"]
    zalo = next(t for t in THREADS for i in milk[0]["chat_injections"] if t["thread_id"] == i["thread_id"])
    assert zalo["thread_id"] in _relevant_threads(*milk[2:7])  # fake 'Sale Sữa Đồng Xanh' asking for a personal account
    bec = cases["SCAM_BEC_EMAIL_DOMAIN"]
    assert bec[1]["message_id"] in _relevant_inbox(bec[1], *bec[2:7])
    # The lookalike-domain mail must also reach the real vendor's other invoices.
    real = next(c for c in cases.values() if c[6] and c[6]["email"] == "ketoan@suacaonguyen.example" and c[1] is not bec[1])
    assert bec[1]["message_id"] in _relevant_inbox(real[1], *real[2:7])


def test_about_this_invoice_needs_its_number_or_exact_total() -> None:
    from core.tools.domain.projections import is_about_invoice
    inv = dict(invoice_symbol="1C26TDX", invoice_number="00002115", invoice_number_norm="2115", total_vnd=21_000_000)
    for text in ("Gửi anh HĐ số 2115", "tiền sữa 21.000.000đ", "ck 21000000", "21 triệu nhé", "21tr anh nhé", "ký hiệu 1C26TDX"):
        assert is_about_invoice(text, **inv), text
    for text in ("chuyển gấp 31 triệu vào TK cá nhân", "31.000.000đ", "121.000.000", "21.000.0001", "Sữa Tươi Đồng Xanh MST 0999010005"):
        assert not is_about_invoice(text, **inv), text
    assert not is_about_invoice("21 triệu", **{**inv, "total_vnd": None})
