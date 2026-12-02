from __future__ import annotations

import pathlib

import pytest

from core.ingest.application.ingest_invoice import IngestCommand, ingest_invoice
from core.persistence.db import Database
from core.shared.clock import FixedClock
from core.tools.application.executor import ToolContext, _dispatch_tool

DEMO_DATA_DIR = pathlib.Path(__file__).resolve().parents[3] / "services" / "sim-world" / "data" / "demo"
TENANT_A = "ten_01M88D3C06B97Y4G0S9W8BVKNG"


@pytest.mark.db
def test_ledger_marks_the_invoice_under_investigation_so_it_is_never_read_as_its_own_duplicate(
    seeded_db: Database, fixed_clock: FixedClock
) -> None:
    xml = (DEMO_DATA_DIR / "inbox/attachments/1C26TTN_00001425.xml").read_bytes()
    with seeded_db.connect() as conn:
        ingested = ingest_invoice(
            conn,
            IngestCommand(tenant_id=TENANT_A, raw_bytes=xml, filename="self.xml", content_type="application/xml", source="email"),
            clock=fixed_clock,
        )

        def ledger(invoice_id: str | None, vendor_id: str | None = None) -> list[dict]:
            ctx = ToolContext(tenant_id=TENANT_A, job_id="job_test", attempt=1, bot_id="accounts-payable", invoice_id=invoice_id, store_ids=None)
            out = _dispatch_tool(
                conn, tool_id="payables_ledger", inp={"vendor_id": vendor_id} if vendor_id else {}, ctx=ctx,
                sim_world=None, gate_client=None, clock=fixed_clock,  # type: ignore[arg-type]
            )
            return out["entries"]

        investigated = ledger(ingested.invoice_id)
        mine = [e for e in investigated if e["is_this_invoice"]]
        assert [e["invoice_id"] for e in mine] == [ingested.invoice_id]
        assert len(investigated) > 1 and all(not e["is_this_invoice"] for e in investigated if e["invoice_id"] != ingested.invoice_id)

        # Outside an investigation there is no invoice in scope, so the flag is absent rather than false.
        vendor_id = conn.execute("SELECT vendor_id FROM core.invoices WHERE invoice_id = %s", (ingested.invoice_id,)).fetchone()["vendor_id"]
        assert all("is_this_invoice" not in e for e in ledger(None, vendor_id))
