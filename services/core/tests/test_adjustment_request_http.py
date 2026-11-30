"""Adjustment-letter policy through merchant HTTP, with only Postgres replaced."""

import asyncio
from contextlib import nullcontext, suppress
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from core.entrypoints.merchant_api import SessionPrincipal, create_merchant_app
from core.risk.domain.aggregation import FRAUD_INDICATOR_REASON_CODES
from core.shared.config import CoreSettings
from core.shared.ids import new_id


class MemoryDatabase:
    """Small DB boundary fake; real PostgreSQL coverage lives in test_merchant_api."""

    def __init__(self):
        self.invoice = {
            "invoice_id": new_id("inv"), "tenant_id": new_id("ten"),
            "vendor_id": new_id("ven"), "store_id": new_id("sto"),
            "status": "pending_approval", "severity": "yellow",
            "reason_codes": ["PRICE_ABOVE_CONTRACT"], "invoice_type": "goods",
            "updated_at": datetime.now(timezone.utc), "version": 1,
        }
        self.letter = None

    def connect(self, **kwargs):
        return nullcontext(self)

    def transaction(self):
        return nullcontext()

    def execute(self, sql, params=()):
        sql = " ".join(sql.split())
        row = None
        if sql.startswith("SELECT * FROM core.invoices"):
            row = dict(self.invoice)
        elif sql.startswith("UPDATE core.invoices"):
            self.invoice.update(status="rejected", updated_at=params[0])
            if "rejection_reason_code = %s" in sql:
                self.invoice["rejection_reason_code"] = params[1]
            row = dict(self.invoice)
        elif sql.startswith("SELECT line_id, name FROM core.invoice_lines"):
            row = None
        elif "FROM core.adjustment_requests" in sql:
            row = self.letter
        elif "FROM core.tenants" in sql:
            row = {"name": "Store", "short_name": "Store"}
        elif "FROM core.vendors" in sql:
            row = {"vendor_id": self.invoice["vendor_id"], "name": "Supplier"}
        elif sql.startswith("INSERT INTO core.adjustment_requests"):
            self.letter = dict(zip(
                ("adjustment_request_id", "tenant_id", "invoice_id", "to_vendor_id",
                 "channel_hint", "subject", "body", "cited_lines", "created_at"), params,
            ))
        elif not any(fragment in sql for fragment in (
            "core.idempotency_keys", "core.tool_calls", "UPDATE core.approvals",
            "INSERT INTO core.outbox", "INSERT INTO core.sse_events",
        )):
            raise AssertionError(f"Unexpected SQL: {sql}")
        return SimpleNamespace(fetchone=lambda: row, fetchall=lambda: [])


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def letter_http(anyio_backend):
    db = MemoryDatabase()
    app = create_merchant_app(CoreSettings(), db=db)
    principal = SessionPrincipal(new_id("usr"), db.invoice["tenant_id"], "owner", (), "Owner")
    for route in app.routes:
        if getattr(route, "path", "") in {
            "/m/invoices/{invoice_id}:reject", "/m/invoices/{invoice_id}/adjustment-request",
        }:
            for dependency in route.dependant.dependencies:
                app.dependency_overrides[dependency.call] = lambda: principal
    # Restricted sandboxes may not wake the selector for thread-pool callbacks.
    async def tick():
        while True:
            await asyncio.sleep(0.01)

    ticker = asyncio.create_task(tick())
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client, db
    finally:
        ticker.cancel()
        with suppress(asyncio.CancelledError):
            await ticker


@pytest.mark.anyio
async def test_other_rejection_has_no_letter_on_post_or_subsequent_get(letter_http):
    client, db = letter_http
    path = f"/m/invoices/{db.invoice['invoice_id']}"
    response = await client.post(path + ":reject", json={"reason_code": "OTHER"}, headers={"Idempotency-Key": "other"})
    assert response.status_code == 200, response.text
    assert response.json()["adjustment_request"] is None
    response = await client.get(path + "/adjustment-request")
    assert response.status_code == 404, response.text
    assert response.json()["code"] == "NOT_FOUND"


@pytest.mark.anyio
@pytest.mark.parametrize("fraud_code", sorted(FRAUD_INDICATOR_REASON_CODES))
async def test_fraud_rejection_has_no_letter_even_for_normal_reason(letter_http, fraud_code):
    client, db = letter_http
    db.invoice.update(status="blocked", severity="red", reason_codes=["PRICE_ABOVE_CONTRACT", fraud_code])
    path = f"/m/invoices/{db.invoice['invoice_id']}"
    response = await client.post(path + ":reject", json={"reason_code": "PRICE_ABOVE_CONTRACT"}, headers={"Idempotency-Key": "fraud"})
    assert response.status_code == 200, response.text
    assert response.json()["adjustment_request"] is None
    response = await client.get(path + "/adjustment-request")
    assert response.status_code == 404, response.text
    assert response.json()["code"] == "NOT_FOUND"


@pytest.mark.anyio
@pytest.mark.parametrize("fraud_code", sorted(FRAUD_INDICATOR_REASON_CODES))
async def test_legacy_stored_fraud_letter_is_not_served(letter_http, fraud_code):
    client, db = letter_http
    path = f"/m/invoices/{db.invoice['invoice_id']}"
    # Establish an existing letter before a fraud indicator is carried by the invoice.
    rejected = await client.post(path + ":reject", json={"reason_code": "PRICE_ABOVE_CONTRACT"}, headers={"Idempotency-Key": "normal"})
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["adjustment_request"]["body"]
    db.invoice.update(reason_codes=["PRICE_ABOVE_CONTRACT", fraud_code], rejection_reason_code=None)
    response = await client.get(path + "/adjustment-request")
    assert response.status_code == 404, response.text
    assert response.json()["code"] == "NOT_FOUND"


@pytest.mark.anyio
async def test_normal_rejection_still_drafts_and_serves_letter(letter_http):
    client, db = letter_http
    path = f"/m/invoices/{db.invoice['invoice_id']}"
    response = await client.post(path + ":reject", json={"reason_code": "PRICE_ABOVE_CONTRACT"}, headers={"Idempotency-Key": "normal"})
    assert response.status_code == 200, response.text
    letter = response.json()["adjustment_request"]
    assert "điều chỉnh" in letter["body"]
    fetched = await client.get(path + "/adjustment-request")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json() == letter


@pytest.mark.anyio
@pytest.mark.parametrize('reason', [
    'PRICE_ABOVE_CONTRACT', 'PACK_SIZE_CHANGED', 'QUANTITY_ABOVE_NORM',
    'NO_GOODS_RECEIPT', 'DUPLICATE_INVOICE', 'OTHER',
])
@pytest.mark.parametrize('codes', [[], ['DUPLICATE_INVOICE'], ['PRICE_ABOVE_CONTRACT', 'PACK_SIZE_CHANGED'], *[[code] for code in sorted(FRAUD_INDICATOR_REASON_CODES)]])
@pytest.mark.parametrize('has_vendor', [False, True])
async def test_selected_preview_matches_rejection_without_persisting(letter_http, reason, codes, has_vendor):
    client, db = letter_http
    path = f"/m/invoices/{db.invoice['invoice_id']}"
    db.invoice['reason_codes'] = codes
    if not has_vendor:
        db.invoice['vendor_id'] = None
    before = dict(db.invoice)
    preview = await client.get(path + '/adjustment-request', params={'reason_code': reason})
    assert db.invoice == before
    assert db.letter is None
    rejected = await client.post(path + ':reject', json={'reason_code': reason}, headers={'Idempotency-Key': 'preview'})
    assert rejected.status_code == 200, rejected.text
    letter = rejected.json()['adjustment_request']
    if reason == 'OTHER' or not has_vendor or FRAUD_INDICATOR_REASON_CODES.intersection(codes):
        assert preview.status_code == 404
        assert letter is None
    else:
        assert preview.status_code == 200, preview.text
        for field in ('subject', 'body', 'cited_lines', 'to_vendor_id'):
            assert preview.json()[field] == letter[field]
    later = await client.get(path + '/adjustment-request', params={'reason_code': 'OTHER' if reason != 'OTHER' else 'PRICE_ABOVE_CONTRACT'})
    assert later.status_code == (200 if letter else 404)
    if letter:
        assert later.json() == letter


@pytest.mark.anyio
@pytest.mark.parametrize('stored_letter', [False, True])
async def test_legacy_rejected_without_reason_returns_404_ignoring_query(letter_http, stored_letter):
    client, db = letter_http
    path = f"/m/invoices/{db.invoice['invoice_id']}"
    if stored_letter:
        rejected = await client.post(path + ':reject', json={'reason_code': 'PRICE_ABOVE_CONTRACT'}, headers={'Idempotency-Key': 'legacy'})
        assert rejected.status_code == 200
    db.invoice.update(status='rejected', rejection_reason_code=None)
    for query in ({}, {'reason_code': 'PRICE_ABOVE_CONTRACT'}):
        response = await client.get(path + '/adjustment-request', params=query)
        assert response.status_code == 404, response.text
        assert response.json()['code'] == 'NOT_FOUND'


@pytest.mark.anyio
@pytest.mark.parametrize('stored_letter', [False, True])
async def test_vendorless_invoice_has_no_preview_rejection_or_stored_letter(letter_http, stored_letter):
    client, db = letter_http
    path = f"/m/invoices/{db.invoice['invoice_id']}"
    if stored_letter:
        rejected = await client.post(path + ':reject', json={'reason_code': 'PRICE_ABOVE_CONTRACT'}, headers={'Idempotency-Key': 'with-vendor'})
        assert rejected.status_code == 200
    db.invoice['vendor_id'] = None
    response = await client.get(path + '/adjustment-request', params={'reason_code': 'DUPLICATE_INVOICE'})
    assert response.status_code == 404, response.text
    if not stored_letter:
        rejected = await client.post(path + ':reject', json={'reason_code': 'DUPLICATE_INVOICE'}, headers={'Idempotency-Key': 'no-vendor'})
        assert rejected.status_code == 200
        assert rejected.json()['adjustment_request'] is None
        assert (await client.get(path + '/adjustment-request')).status_code == 404
