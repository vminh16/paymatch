"""The invoice detail's rejection block comes only from stored facts."""

from datetime import datetime, timezone
from types import SimpleNamespace

from core.merchant.application.serializers import _invoice_rejection

AT = datetime(2026, 11, 30, 3, 0, tzinfo=timezone.utc)


class Conn:
    def __init__(self, row):
        self.row = row

    def execute(self, sql, params):
        assert "data->>'to' = 'rejected'" in sql
        return SimpleNamespace(fetchone=lambda: self.row)


def invoice(**kw):
    return {"tenant_id": "ten_x", "invoice_id": "inv_x", "status": "rejected", "rejection_reason_code": "PACK_SIZE_CHANGED",
            "updated_at": datetime(2026, 12, 1, tzinfo=timezone.utc), **kw}


def test_reason_and_time_of_the_transition_to_rejected():
    out = _invoice_rejection(Conn({"occurred_at": AT}), invoice())
    assert out["reason_code"] == "PACK_SIZE_CHANGED"
    assert out["at"].startswith("2026-11-30")


def test_none_unless_rejected_with_a_stored_reason():
    assert _invoice_rejection(Conn(None), invoice(status="paid")) is None
    assert _invoice_rejection(Conn(None), invoice(rejection_reason_code=None)) is None
