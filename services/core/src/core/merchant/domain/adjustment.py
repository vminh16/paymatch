"""Pure deterministic AdjustmentRequest template builder (code-filled from DB/tool numbers, never LLM)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

from core.risk.domain.aggregation import FRAUD_INDICATOR_REASON_CODES, REASON_CODE_RULES


def adjustment_request_applies(*, vendor_id: str | None, rejection_reason_code: str, reason_codes: Sequence[str]) -> bool:
    """Whether a vendor adjustment letter applies to this invoice (F39)."""
    return bool(vendor_id) and rejection_reason_code != "OTHER" and not FRAUD_INDICATOR_REASON_CODES.intersection(reason_codes)


def _fmt_qty(value: Any) -> str:
    """'7.000000' -> '7', '1234.5' -> '1.234,5' (Vietnamese grouping)."""
    if value is None:
        return "chưa rõ"
    d = Decimal(str(value)).normalize()
    whole, _, frac = f"{d:f}".partition(".")
    sign = "-" if whole.startswith("-") else ""
    grouped = f"{int(whole.lstrip('-') or 0):,}".replace(",", ".")
    return sign + grouped + ("," + frac if frac else "")


def _fmt_day(value: Any) -> str:
    text = str(value or "")
    return f"{text[8:10]}/{text[5:7]}/{text[0:4]}" if len(text) >= 10 and text[4] == "-" else text


def _fmt_vnd(amount: int | None) -> str:
    if amount is None:
        return "0 đ"
    return f"{amount:,}".replace(",", ".") + " đ"


def build_adjustment_request_template(
    *,
    adjustment_request_id: str,
    tenant_name: str,
    invoice: Mapping[str, Any],
    vendor: Mapping[str, Any] | None,
    reason_code: str,
    price_check_items: Sequence[Mapping[str, Any]] = (),
    three_way_match: Mapping[str, Any] | None = None,
    note: str | None = None,
    line_names: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Build trusted AdjustmentRequest purely from DB & tool-computed numbers (D3)."""
    vendor_id = vendor["vendor_id"] if vendor else None
    vendor_name = vendor["name"] if vendor else f"NCC MST {invoice.get('seller_tax_id', '')}"
    symbol = invoice.get("symbol") or ""
    number = invoice.get("number") or ""
    issued_on = _fmt_day(invoice.get("issued_on"))
    names = {ln.get("line_id"): ln.get("name") for ln in line_names}

    def item_label(line_id: Any) -> str:
        # The letter names the goods as the invoice does; internal SKUs stay out of it.
        return f"Mặt hàng \"{names[line_id]}\"" if names.get(line_id) else "Mặt hàng trên hóa đơn"
    total_str = _fmt_vnd(invoice.get("total_vnd"))

    rule = REASON_CODE_RULES.get(reason_code)
    reason_label = rule.label_vi if rule else "sai lệch dữ liệu hóa đơn"

    subject = f"Yêu cầu điều chỉnh HĐĐT {symbol} số {number} — {reason_label.lower()}"

    detail_lines: list[str] = []
    cited_lines: list[str] = []

    for item in price_check_items if reason_code in {"PRICE_ABOVE_CONTRACT", "PACK_SIZE_CHANGED"} else ():
        if reason_code == "PRICE_ABOVE_CONTRACT":
            if item.get("delta_pct") is None or Decimal(str(item["delta_pct"])) <= 0:
                continue
        else:
            parsed, contract = item.get("pack_qty_parsed"), item.get("pack_qty_contract")
            if parsed is not None and (contract is None or Decimal(str(parsed)) == Decimal(str(contract))):
                continue
        lid = item.get("line_id")
        if lid:
            cited_lines.append(lid)
        detail_lines.append(
            f"- {item_label(lid)}: Hợp đồng quy định quy cách {_fmt_qty(item.get('pack_qty_contract'))} "
            f"(đơn giá {_fmt_qty(item.get('unit_price_contract'))} đ/đơn vị), "
            f"hóa đơn ghi quy cách {_fmt_qty(item.get('pack_qty_parsed'))} "
            f"(đơn giá {_fmt_qty(item.get('unit_price_invoice'))} đ/đơn vị, chênh lệch {_fmt_qty(item.get('delta_pct'))}%)."
        )

    if reason_code == "QUANTITY_ABOVE_NORM" and three_way_match:
        for ln in three_way_match.get("lines") or []:
            delta = ln.get("delta_quantity")
            if delta is None or Decimal(str(delta)) <= 0:
                continue
            reference_label, reference_quantity = "phiếu nhập kho", ln.get("grn_quantity")
            if reference_quantity is None:
                reference_label, reference_quantity = "đơn đặt hàng", ln.get("po_quantity")
            if reference_quantity is None or ln.get("invoice_quantity") is None:
                continue
            if ln.get("line_id"):
                cited_lines.append(ln["line_id"])
            detail_lines.append(
                f"- {item_label(ln.get('line_id'))}: Số lượng hóa đơn {_fmt_qty(ln.get('invoice_quantity'))}, "
                f"{reference_label} {_fmt_qty(reference_quantity)}, chênh lệch {_fmt_qty(delta)}."
            )

    if not detail_lines:
        detail_lines.append(f"- Lý do từ chối: {reason_label}.")
    if note:
        detail_lines.append(f"- Ghi chú bổ sung từ chủ chuỗi: {note}")

    body = (
        f"Kính gửi {vendor_name},\n\n"
        f"{tenant_name} đề nghị Quý công ty kiểm tra và xuất hóa đơn điều chỉnh cho "
        f"HĐĐT ký hiệu {symbol} số {number} (ngày {issued_on}, tổng tiền {total_str}):\n"
        + "\n".join(detail_lines)
        + "\n\nĐề nghị Quý công ty phản hồi và xuất hóa đơn điều chỉnh theo đúng hợp đồng/chứng từ giao nhận.\n"
        "Trân trọng."
    )

    return {
        "adjustment_request_id": adjustment_request_id,
        "invoice_id": invoice["invoice_id"],
        "to_vendor_id": vendor_id,
        "channel_hint": "email",
        "subject": subject,
        "body": body,
        "cited_lines": list(dict.fromkeys(cited_lines)),
    }
