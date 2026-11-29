"""Pure mandate validation against the platform ceilings (D9)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from core.risk.domain.aggregation import REASON_CODE_RULES


def mandate_validation_error(payload: Mapping[str, Any], platform_limits: Mapping[str, Any]) -> str | None:
    limits = payload["limits"]
    if (
        limits["per_invoice_vnd"] > platform_limits["auto_pay_per_invoice_vnd"]
        or limits["per_day_vnd"] > platform_limits["auto_pay_per_day_vnd"]
    ):
        return "MANDATE_ABOVE_PLATFORM_CEILING"
    if any(
        REASON_CODE_RULES[code].floor == "red"
        for rule in payload["bulk_approvable"]
        for code in rule["reason_codes"]
    ):
        return "VALIDATION_FAILED"
    return None
