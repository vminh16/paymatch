"""Purchase-order arithmetic in contract pack units."""

from collections.abc import Mapping, Sequence
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext


def price_purchase_order_lines(
    lines: Sequence[Mapping[str, str]],
    prices: Mapping[str, Mapping[str, str]],
) -> tuple[list[dict[str, str]], int]:
    priced_lines = []
    total = Decimal(0)
    with localcontext() as context:
        # Two contract Decimal values can have 21 digits each before applying VAT.
        context.prec = 60
        for line in lines:
            sku = line["sku"]
            item = prices.get(sku)
            if item is None:
                raise ValueError(f"SKU {sku} không có giá hợp đồng còn hiệu lực.")
            quantity = Decimal(line["quantity"])
            if quantity <= 0:
                raise ValueError(f"SKU {sku} phải có số lượng dương.")
            unit_price = item["unit_price"]
            vat_rate = item["vat_rate"].strip().upper()
            try:
                price = Decimal(unit_price)
                vat = Decimal(0) if vat_rate in {"KCT", "KKKNT"} else Decimal(vat_rate.removesuffix("%"))
            except InvalidOperation as exc:
                raise ValueError(f"Giá hoặc thuế suất hợp đồng của SKU {sku} không hợp lệ.") from exc
            if not price.is_finite() or price < 0 or not vat.is_finite() or vat < 0:
                raise ValueError(f"Giá hoặc thuế suất hợp đồng của SKU {sku} không hợp lệ.")
            total += quantity * price * (1 + vat / 100)
            priced_lines.append({**line, "unit_price": unit_price})
        return priced_lines, int(total.to_integral_value(rounding=ROUND_HALF_UP))
