"""Focused merchant money routes; auth and transaction dependencies supplied by the host."""

from datetime import date
from typing import Any, Callable

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.responses import JSONResponse
from paymatch_contracts import merchant as models

from core.merchant.application.digest_queries import compute_daily_digest, list_merchant_sources
from core.merchant.application.money_queries import money_snapshot, cash_flow
from core.persistence.db import Database
from core.shared.clock import Clock
from core.shared.errors import ProblemError
from core.shared.ids import new_id
from core.tools.application.payments import payment_history
from core.tools.application.price_trend import price_trend
from core.tools.domain.calculations import auto_pay_remaining_vnd
from core.tools.domain.payments import VN_TZ
from core.tools.ports import GateClientPort, SimWorldToolPort, UpstreamToolError


def _invalid(detail: str) -> ProblemError:
    return ProblemError(400, "VALIDATION_FAILED", "Invalid input", detail)


def install_money_routes(
    app: FastAPI,
    *,
    settings,
    database: Database,
    gate: GateClientPort,
    sim: SimWorldToolPort,
    clock: Clock,
    require_roles: Callable[..., Any],
) -> None:
    # Imported at registration time so shared HTTP idempotency stays owned by the host.
    from core.entrypoints.merchant_api import (
        _check_idempotency,
        _lock_operational_idempotency,
        _store_idempotency,
    )

    allowed = require_roles("owner", "accountant")

    @app.get("/m/business-clock", response_model=models.BusinessClock)
    def business_clock(principal=Depends(require_roles("owner", "accountant", "store_manager"))):
        now = clock.now()
        return {"today": now.astimezone(VN_TZ).date(), "now": now, "money_max_range_days": settings.money_max_range_days}

    @app.get("/m/wallet", response_model=models.WalletResponse)
    def wallet(principal=Depends(allowed)):
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            tenant = conn.execute(
                "SELECT wallet_id FROM core.tenants WHERE tenant_id=%s",
                (principal.tenant_id,),
            ).fetchone()
        try:
            return models.WalletResponse.model_validate(
                sim.get_wallet_balance(wallet_id=tenant["wallet_id"])
            )
        except (UpstreamToolError, ValueError, KeyError, TypeError) as exc:
            raise ProblemError(
                503,
                "UPSTREAM_UNAVAILABLE",
                "Wallet unavailable",
                "Không tải được số dư ví. Vui lòng thử lại.",
            ) from exc

    @app.get("/m/expense-records", response_model=models.ExpenseRecordsResponse)
    def expenses(
        month: str = Query(pattern=r"^\d{4}-\d{2}$"), principal=Depends(allowed)
    ):
        try:
            date.fromisoformat(month + "-01")
        except ValueError:
            raise _invalid("Tháng không hợp lệ.")
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            rows = conn.execute(
                """SELECT e.*, s.name AS store_name FROM core.expense_records e
                LEFT JOIN core.stores s ON s.tenant_id=e.tenant_id AND s.store_id=e.store_id
                WHERE e.tenant_id=%s AND to_char(e.spent_on,'YYYY-MM')=%s
                ORDER BY e.spent_on DESC, e.created_at DESC, e.expense_id""",
                (principal.tenant_id, month),
            ).fetchall()
        return {
            "items": [models.ExpenseRecord.model_validate(r) for r in rows],
            "next_cursor": None,
            "month_total_vnd": sum(r["amount_vnd"] for r in rows),
        }

    @app.post(
        "/m/expense-records", status_code=201, response_model=models.ExpenseRecord
    )
    def record_expense(
        body: models.ExpenseRecordRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal=Depends(allowed),
    ):
        with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
            idem = _lock_operational_idempotency(
                conn, request, principal, idempotency_key, body.model_dump_json()
            )
            if cached := _check_idempotency(conn, **idem):
                return JSONResponse(cached[1], status_code=cached[0])
            if not body.payee_name.strip() or not body.reason.strip():
                raise _invalid("Cần tên người nhận và lý do chi.")
            if body.spent_on > clock.now().astimezone(VN_TZ).date():
                raise _invalid("Ngày chi không được sau hôm nay.")
            store = None
            if body.store_id:
                store = conn.execute(
                    "SELECT name FROM core.stores WHERE tenant_id=%s AND store_id=%s",
                    (principal.tenant_id, body.store_id),
                ).fetchone()
                if not store:
                    raise _invalid("Quán không hợp lệ.")
            data = {
                "expense_id": new_id("exp"),
                **body.model_dump(),
                "recorded_by": principal.name or "Người ghi sổ",
                "created_at": clock.now(),
            }
            conn.execute(
                """INSERT INTO core.expense_records (expense_id,tenant_id,store_id,amount_vnd,payee_name,reason,spent_on,recorded_by,created_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    data["expense_id"],
                    principal.tenant_id,
                    body.store_id,
                    body.amount_vnd,
                    body.payee_name,
                    body.reason,
                    body.spent_on,
                    data["recorded_by"],
                    data["created_at"],
                ),
            )
            result = models.ExpenseRecord.model_validate(
                {**data, "store_name": store["name"] if store else None}
            ).model_dump(mode="json")
            _store_idempotency(
                conn, **idem, status_code=201, response_body=result, now=clock.now()
            )
            return result

    def read_money(principal, start, end, *, kind):
        if start > end:
            raise _invalid("Ngày bắt đầu phải trước hoặc bằng ngày kết thúc.")
        if (end - start).days + 1 > settings.money_max_range_days:
            raise _invalid(f"Chỉ được xem tối đa {settings.money_max_range_days} ngày mỗi lần.")
        try:
            with database.connect(
                role="merchant", tenant_id=principal.tenant_id
            ) as conn:
                if kind == "history":
                    return payment_history(
                        conn,
                        gate=gate,
                        tenant_id=principal.tenant_id,
                        store_ids=None,
                        inp={"from": start, "to": end},
                    )
                return money_snapshot(
                    conn,
                    gate=gate,
                    tenant_id=principal.tenant_id,
                    start=start,
                    end=end,
                    daily=kind == "daily",
                )
        except UpstreamToolError as exc:
            raise ProblemError(
                503,
                "UPSTREAM_UNAVAILABLE",
                "Payments unavailable",
                "Không tải được dữ liệu khoản chi. Vui lòng thử lại.",
            ) from exc

    @app.get("/m/payments", response_model=models.PaymentHistoryResponse)
    def payments(
        start: date = Query(alias="from"),
        end: date = Query(alias="to"),
        principal=Depends(allowed),
    ):
        return read_money(principal, start, end, kind="history")

    @app.get("/m/statistics", response_model=models.StatisticsResponse)
    def statistics(
        start: date = Query(alias="from"),
        end: date = Query(alias="to"),
        principal=Depends(allowed),
    ):
        return read_money(principal, start, end, kind="statistics")

    @app.get("/m/summaries/daily", response_model=models.DailySummaryResponse)
    def daily(day: date = Query(alias="date"), principal=Depends(allowed)):
        return read_money(principal, day, day, kind="daily")


    @app.get('/m/cash-flow', response_model=models.CashFlowResponse)
    def flow(principal=Depends(allowed)):
        balance = wallet(principal).model_dump()
        try:
            with database.connect(role='merchant', tenant_id=principal.tenant_id) as conn:
                return cash_flow(conn, gate=gate, tenant_id=principal.tenant_id, today=clock.now().astimezone(VN_TZ).date(), balance=balance)
        except UpstreamToolError as exc:
            raise ProblemError(503, 'UPSTREAM_UNAVAILABLE', 'Cash flow unavailable', 'Không tải được dòng tiền. Vui lòng thử lại.') from exc

    @app.get('/m/auto-pay-budget', response_model=models.AutoPayBudgetResponse)
    def budget(principal=Depends(allowed)):
        now = clock.now()
        today = now.astimezone(VN_TZ).date()
        try:
            data = gate.get_daily_budget(tenant_id=principal.tenant_id, date_str=today.isoformat())
            return {**data, 'as_of': now, 'auto_pay_remaining_vnd': auto_pay_remaining_vnd(data)}
        except (UpstreamToolError, ValueError, KeyError, TypeError) as exc:
            raise ProblemError(503, 'UPSTREAM_UNAVAILABLE', 'Budget unavailable', 'Không tải được hạn mức tự chi. Vui lòng thử lại.') from exc

    @app.get('/m/price-trends', response_model=models.MerchantPriceTrends)
    def prices(principal=Depends(allowed)):
        with database.connect(role='merchant', tenant_id=principal.tenant_id) as conn:
            return price_trend(conn, tenant_id=principal.tenant_id, store_ids=None, inp={}, today=clock.now().astimezone(VN_TZ).date())

    any_role = require_roles("owner", "accountant", "store_manager")

    @app.get("/m/sources", response_model=models.MerchantSourcesResponse)
    def list_sources(
        source_type: str | None = Query(default=None, alias="type"),
        limit: int = Query(default=50, ge=1, le=200),
        cursor: str | None = Query(default=None),
        principal=Depends(any_role),
    ):
        if source_type is not None and source_type not in {"email", "utility_bill", "chat", "upload"}:
            raise _invalid("Loại nguồn không hợp lệ.")
        if cursor is not None and (len(cursor) > 9 or not (cursor.isascii() and cursor.isdigit())):
            raise _invalid("Con trỏ phân trang không hợp lệ.")
        offset = int(cursor) if cursor else 0
        try:
            with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
                return list_merchant_sources(
                    conn,
                    sim=sim,
                    tenant_id=principal.tenant_id,
                    role=principal.role,
                    store_ids=list(principal.store_ids) if principal.role == "store_manager" else None,
                    source_type=source_type,
                    limit=limit,
                    offset=offset,
                )
        except UpstreamToolError as exc:
            raise ProblemError(
                503,
                "UPSTREAM_UNAVAILABLE",
                "Sources unavailable",
                "Không tải được nguồn thư hoặc tin nhắn. Vui lòng thử lại.",
            ) from exc

    @app.get("/m/digest", response_model=models.DailyDigestResponse)
    def daily_digest(
        day: date | None = Query(default=None, alias="date"),
        due_days: int = Query(default=7, ge=1, le=30),
        principal=Depends(any_role),
    ):
        now = clock.now()
        target_date = day or now.astimezone(VN_TZ).date()
        try:
            with database.connect(role="merchant", tenant_id=principal.tenant_id) as conn:
                return compute_daily_digest(
                    conn,
                    gate=gate,
                    sim=sim,
                    tenant_id=principal.tenant_id,
                    target_date=target_date,
                    as_of=now,
                    due_days=due_days,
                    role=principal.role,
                    store_ids=list(principal.store_ids) if principal.role == "store_manager" else None,
                    gate_eval_budget_seconds=settings.gate_eval_budget_seconds,
                    gate_eval_max_concurrency=settings.gate_eval_max_concurrency,
                )
        except UpstreamToolError as exc:
            raise ProblemError(
                503,
                "UPSTREAM_UNAVAILABLE",
                "Digest unavailable",
                "Không tải được tóm tắt hôm nay từ dữ liệu thanh toán hoặc ví. Vui lòng thử lại.",
            ) from exc
