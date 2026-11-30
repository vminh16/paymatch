"""Settled-payment read endpoint uses real Gate flows and excludes every non-payment state."""

import asyncio
from dataclasses import replace

import httpx
import pytest

from test_api_and_poller import _hdr, _make_test_env
from gate_fixtures import (
    APV_01,
    APV_ESC_CREATE,
    APV_ESC_CREATE_2,
    APV_ESC_RELEASE,
    ACC_SYRUP_ESCROW,
    DOC_SHA_SYRUP,
    GRN_01,
    INV_COFFEE,
    INV_SYRUP,
    JOB_01,
    PO_01,
    TENANT_A,
    TENANT_B,
    make_approval_for_invoice,
    make_escrow_create_approval,
)
from gate.domain.models import InvoiceSnapshot


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_payment_history_reads_settled_and_escrow_release_only_and_enforces_tenant_and_caller():
    sync, read, ledger, rail, clock, _ = _make_test_env()

    async def tick():
        while True:
            await asyncio.sleep(0.01)

    ticker = asyncio.create_task(tick())
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=sync.app), base_url="http://gate.test"
        ) as client:

            async def history(tenant=TENANT_A):
                response = await client.get(
                    "/gate/payments",
                    params={"tenant_id": tenant},
                    headers=_hdr("internal-api"),
                )
                assert response.status_code == 200, response.text
                return response.json()["payments"]

            assert await history() == []
            created = await client.post(
                "/gate/intents",
                json={"invoice_id": INV_COFFEE, "approval_id": APV_01},
                headers=_hdr("core-worker"),
            )
            assert created.status_code == 201, created.text
            pi = created.json()["payment_intent_id"]
            assert await history() == []  # authorized is not money paid
            settled = await client.post(
                f"/gate/intents/{pi}:execute", json={}, headers=_hdr("core-worker")
            )
            assert settled.json()["status"] == "settled"
            [payment] = await history()
            assert (
                payment["invoice_id"] == INV_COFFEE
                and payment["amount_vnd"] == 26_500_000
            )
            assert payment["payment_intent_id"] == pi
            assert payment["approval_method"] == "mandate"
            assert payment["rail_txn_id"] == settled.json()["rail"]["rail_txn_id"]
            assert payment["transfer_memo"] == settled.json()["transfer_memo"]
            # Non-payment ledger entries never enter the projection, even with matching invoice ids.
            template = ledger.ledger_entries[0]
            for kind in ("failed", "escrow_held", "escrow_refunded", "escrow_failed"):
                ledger.ledger_entries.append(dict(template, entry_type=kind))
            ledger.ledger_entries.append(dict(template, tenant_id=TENANT_B))
            assert len(await history()) == 1
            read.approvals[APV_ESC_CREATE] = make_escrow_create_approval(
                read.purchase_orders[PO_01], approval_id=APV_ESC_CREATE
            )
            escrow = await client.post(
                "/gate/escrows",
                json={"approval_id": APV_ESC_CREATE, "expires_on": "2026-12-10"},
                headers=_hdr("merchant-api"),
            )
            assert escrow.status_code == 201, escrow.text
            assert len(await history()) == 1
            read.invoices[INV_SYRUP] = InvoiceSnapshot(
                invoice_id=INV_SYRUP,
                tenant_id=TENANT_A,
                vendor_id=read.purchase_orders[PO_01].vendor_id,
                purchase_order_id=PO_01,
                seller_tax_id="0999090001",
                symbol="1C26TSR",
                number="00000001",
                invoice_type="goods",
                total_vnd=8_800_000,
                status="escrow_held",
                severity="yellow",
                reason_codes=("VAT_DEDUCTION_RISK",),
                document_sha256=DOC_SHA_SYRUP,
            )
            read.latest_jobs[(TENANT_A, INV_SYRUP)] = JOB_01
            read.approvals[APV_ESC_RELEASE] = make_approval_for_invoice(
                read.invoices[INV_SYRUP],
                approval_id=APV_ESC_RELEASE,
                payee_account_id=ACC_SYRUP_ESCROW,
                channel="escrow",
                method="single",
            )
            # v1 releases the full held amount; partial approval must never move money.
            full_approval = read.approvals[APV_ESC_RELEASE]
            read.approvals[APV_ESC_RELEASE] = replace(full_approval, amount_vnd=4_400_000)
            partial = await client.post(
                f"/gate/escrows/{escrow.json()['escrow_id']}:release",
                json={"approval_id": APV_ESC_RELEASE, "goods_receipt_id": GRN_01},
                headers=_hdr("core-worker"),
            )
            assert partial.status_code == 422, partial.text
            assert "ESCROW_MISMATCH" in partial.text
            assert len(await history()) == 1
            read.approvals[APV_ESC_RELEASE] = full_approval
            release = await client.post(
                f"/gate/escrows/{escrow.json()['escrow_id']}:release",
                json={"approval_id": APV_ESC_RELEASE, "goods_receipt_id": GRN_01},
                headers=_hdr("core-worker"),
            )
            assert release.status_code == 200, release.text
            payments = await history()
            assert len(payments) == 2
            assert next(p for p in payments if p["channel"] == "escrow")["approval_method"] is None
            assert (
                next(p for p in payments if p["channel"] == "escrow")["invoice_id"]
                == INV_SYRUP
            )
            # Retrying the same release cannot append another payment.
            repeated = await client.post(
                f"/gate/escrows/{escrow.json()['escrow_id']}:release",
                json={"approval_id": APV_ESC_RELEASE, "goods_receipt_id": GRN_01},
                headers=_hdr("core-worker"),
            )
            assert repeated.status_code in (200, 409), repeated.text
            assert await history() == payments
            # A second escrow cannot release against an already paid invoice either.
            read.approvals[APV_ESC_CREATE_2] = make_escrow_create_approval(
                read.purchase_orders[PO_01], approval_id=APV_ESC_CREATE_2,
            )
            second = await client.post(
                "/gate/escrows",
                json={"approval_id": APV_ESC_CREATE_2, "expires_on": "2026-12-10"},
                headers=_hdr("merchant-api"),
            )
            assert second.status_code == 201, second.text
            denied = await client.post(
                f"/gate/escrows/{second.json()['escrow_id']}:release",
                json={"approval_id": APV_ESC_RELEASE, "goods_receipt_id": GRN_01},
                headers=_hdr("core-worker"),
            )
            assert denied.status_code == 422, denied.text
            assert "ALREADY_PAID" in denied.text
            # A transfer cannot coexist with an escrow release for the same invoice.
            denied = await client.post(
                "/gate/intents",
                json={"invoice_id": INV_SYRUP, "approval_id": APV_ESC_RELEASE},
                headers=_hdr("core-worker"),
            )
            assert denied.status_code == 422, denied.text
            assert "ALREADY_PAID" in denied.text
            assert await history() == payments
            assert len(await history(TENANT_B)) == 1
            merchant = await client.get("/gate/payments", params={"tenant_id": TENANT_A}, headers=_hdr("merchant-api"))
            assert merchant.status_code == 200
            assert merchant.json()["payments"] == payments
            for caller in ("core-worker", "console-api"):
                forbidden = await client.get(
                    "/gate/payments",
                    params={"tenant_id": TENANT_A},
                    headers=_hdr(caller),
                )
                assert forbidden.status_code == 403
    finally:
        ticker.cancel()

@pytest.mark.anyio
async def test_merchant_can_read_gate_budget_without_gaining_payment_authority():
    sync, *_ = _make_test_env()
    async def tick():
        while True:
            await asyncio.sleep(0.01)
    ticker = asyncio.create_task(tick())
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=sync.app),base_url='http://gate.test') as client:
            response = await client.get(f'/gate/budgets/{TENANT_A}/2026-11-26', headers=_hdr('merchant-api'))
            assert response.status_code == 200, response.text
            assert response.json()['auto_pay_used_vnd'] == 0
            assert response.json()['auto_pay_reserved_vnd'] == 0
            assert (await client.post('/gate/intents',json={'invoice_id':INV_COFFEE,'approval_id':APV_01},headers=_hdr('merchant-api'))).status_code == 403
    finally:
        ticker.cancel()
        await asyncio.gather(ticker,return_exceptions=True)
