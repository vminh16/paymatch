"""HTTP adapter implementing GateClientPort against Payment Gate (/gate/*)."""

from __future__ import annotations

from typing import Any

import httpx

from core.tools.ports import GateEvaluation, UpstreamToolError


def _parse_evaluation(d: dict[str, Any]) -> GateEvaluation:
    return GateEvaluation(
        decision=d["decision"],
        allowed_methods=list(d.get("allowed_methods", [])),
        verification_required=bool(d.get("verification_required", False)),
        intent_hash=d["intent_hash"],
        payee_account_id=d.get("payee_account_id"),
        amount_vnd=int(d["amount_vnd"]),
        channel=d["channel"],
        reasons=list(d.get("reasons", [])),
        evaluated_at=d["evaluated_at"],
    )


class HttpGateAdapter:
    def __init__(
        self,
        gate_url: str,
        service_key: str = "",
        *,
        client: httpx.Client | None = None,
        eval_timeout_s: float = 2.0,
        execute_timeout_s: float = 10.0,
    ) -> None:
        self._gate_url = gate_url.rstrip("/")
        self._service_key = service_key
        self._client = client
        self._eval_timeout_s = eval_timeout_s
        self._execute_timeout_s = execute_timeout_s

    def _headers(self) -> dict[str, str]:
        return {"X-Service-Key": self._service_key} if self._service_key else {}

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout_s: float | None = None,
    ) -> httpx.Response:
        url = f"{self._gate_url}{path}"
        to = timeout_s or self._eval_timeout_s
        try:
            if self._client is not None:
                return self._client.request(
                    method, url, params=params, json=json_body, headers=self._headers(), timeout=to
                )
            return httpx.request(
                method, url, params=params, json=json_body, headers=self._headers(), timeout=to
            )
        except httpx.TimeoutException as exc:
            raise UpstreamToolError("UPSTREAM_TIMEOUT", f"gate {path} timed out after {to:.1f}s") from exc
        except httpx.HTTPError as exc:
            raise UpstreamToolError("UPSTREAM_UNAVAILABLE", f"gate {path} unavailable: {exc}") from exc

    def evaluate_invoice(self, *, invoice_id: str, tenant_id: str) -> GateEvaluation:
        resp = self._request(
            "POST",
            "/evaluate",
            json_body={"invoice_id": invoice_id, "tenant_id": tenant_id},
            timeout_s=self._eval_timeout_s,
        )
        if resp.status_code != 200:
            code = "NOT_FOUND" if resp.status_code == 404 else "UPSTREAM_UNAVAILABLE"
            raise UpstreamToolError(code, f"gate /evaluate HTTP {resp.status_code}")
        return _parse_evaluation(resp.json())

    def evaluate_escrow(
        self, *, purchase_order_id: str, vendor_account_id: str, amount_vnd: int, tenant_id: str
    ) -> GateEvaluation:
        resp = self._request(
            "POST",
            "/evaluate",
            json_body={
                "purchase_order_id": purchase_order_id,
                "vendor_account_id": vendor_account_id,
                "amount_vnd": amount_vnd,
                "tenant_id": tenant_id,
            },
        )
        if resp.status_code != 200:
            code = "NOT_FOUND" if resp.status_code == 404 else "UPSTREAM_UNAVAILABLE"
            raise UpstreamToolError(code, f"gate /evaluate HTTP {resp.status_code}")
        return _parse_evaluation(resp.json())

    def create_escrow(self, *, approval_id: str, expires_on: str, tenant_id: str) -> dict[str, Any]:
        resp = self._request(
            "POST",
            "/escrows",
            json_body={"approval_id": approval_id, "expires_on": expires_on, "tenant_id": tenant_id},
            timeout_s=self._execute_timeout_s,
        )
        if resp.status_code in {200, 201, 422}:
            return resp.json()
        raise UpstreamToolError("UPSTREAM_UNAVAILABLE", f"gate /escrows HTTP {resp.status_code}")

    def get_escrow(self, *, escrow_id: str) -> dict[str, Any] | None:
        resp = self._request("GET", f"/escrows/{escrow_id}")
        if resp.status_code == 200:
            return resp.json()
        if resp.status_code == 404:
            return None
        raise UpstreamToolError("UPSTREAM_UNAVAILABLE", f"gate GET /escrows/{escrow_id} HTTP {resp.status_code}")

    def release_escrow(self, *, escrow_id: str, approval_id: str, goods_receipt_id: str) -> dict[str, Any]:
        return self._escrow_action(
            escrow_id, "release", {"approval_id": approval_id, "goods_receipt_id": goods_receipt_id}
        )

    def refund_escrow(self, *, escrow_id: str, reason: str) -> dict[str, Any]:
        return self._escrow_action(escrow_id, "refund", {"reason": reason})

    def _escrow_action(self, escrow_id: str, action: str, body: dict[str, Any]) -> dict[str, Any]:
        resp = self._request(
            "POST", f"/escrows/{escrow_id}:{action}", json_body=body, timeout_s=self._execute_timeout_s
        )
        if resp.status_code in {200, 409, 422}:
            return resp.json()
        raise UpstreamToolError("UPSTREAM_UNAVAILABLE", f"gate :{action} HTTP {resp.status_code}")

    def reset_demo(self, *, check_only: bool = False) -> None:
        resp = self._request(
            "POST", "/demo:reset", params={"check_only": "true"} if check_only else None, timeout_s=self._execute_timeout_s
        )
        if resp.status_code == 409:
            raise UpstreamToolError("INVALID_STATE", "gate /demo:reset: payment in flight")
        if resp.status_code != 204:
            raise UpstreamToolError("UPSTREAM_UNAVAILABLE", f"gate /demo:reset HTTP {resp.status_code}")

    def list_settled_payments(self, *, tenant_id: str) -> list[dict[str, Any]]:
        from pydantic import ValidationError
        from paymatch_contracts.gate import SettledPaymentsResponse

        resp = self._request("GET", "/payments", params={"tenant_id": tenant_id})
        if resp.status_code != 200:
            raise UpstreamToolError("UPSTREAM_UNAVAILABLE", "Không đọc được các khoản đã chi từ cổng thanh toán.")
        try:
            body = SettledPaymentsResponse.model_validate(resp.json())
        except (ValueError, ValidationError) as exc:
            raise UpstreamToolError("UPSTREAM_UNAVAILABLE", "Dữ liệu khoản chi không hợp lệ.") from exc
        return [p.model_dump(mode="json") for p in body.payments]

    def get_daily_budget(self, *, tenant_id: str, date_str: str) -> dict[str, Any]:
        from paymatch_contracts.gate import DailyBudgetResponse

        resp = self._request("GET", f"/budgets/{tenant_id}/{date_str}", timeout_s=self._eval_timeout_s)
        if resp.status_code != 200:
            raise UpstreamToolError("UPSTREAM_UNAVAILABLE", "Không đọc được hạn mức tự chi từ cổng thanh toán.")
        try:
            return DailyBudgetResponse.model_validate(resp.json()).model_dump(mode="json")
        except ValueError as exc:
            raise UpstreamToolError("UPSTREAM_UNAVAILABLE", "Dữ liệu hạn mức tự chi không hợp lệ.") from exc

    def create_intent(self, *, invoice_id: str, approval_id: str) -> dict[str, Any]:
        resp = self._request(
            "POST",
            "/intents",
            json_body={"invoice_id": invoice_id, "approval_id": approval_id},
            timeout_s=self._execute_timeout_s,
        )
        if resp.status_code in {200, 201, 422}:
            return resp.json()
        raise UpstreamToolError("UPSTREAM_UNAVAILABLE", f"gate /intents HTTP {resp.status_code}")

    def get_intent(self, *, payment_intent_id: str) -> dict[str, Any] | None:
        resp = self._request(
            "GET",
            f"/intents/{payment_intent_id}",
            timeout_s=self._eval_timeout_s,
        )
        if resp.status_code == 200:
            return resp.json()
        if resp.status_code == 404:
            return None
        raise UpstreamToolError("UPSTREAM_UNAVAILABLE", f"gate GET /intents/{payment_intent_id} HTTP {resp.status_code}")

    def execute_intent(self, *, payment_intent_id: str) -> dict[str, Any]:
        resp = self._request(
            "POST",
            f"/intents/{payment_intent_id}:execute",
            json_body={},
            timeout_s=self._execute_timeout_s,
        )
        if resp.status_code in {200, 422}:
            return resp.json()
        raise UpstreamToolError("UPSTREAM_UNAVAILABLE", f"gate :execute HTTP {resp.status_code}")

    def cancel_intent(self, *, payment_intent_id: str, reason: str) -> dict[str, Any]:
        resp = self._request(
            "POST",
            f"/intents/{payment_intent_id}:cancel",
            json_body={"reason": reason},
            timeout_s=self._eval_timeout_s,
        )
        if resp.status_code in {200, 409}:
            return resp.json()
        raise UpstreamToolError("UPSTREAM_UNAVAILABLE", f"gate :cancel HTTP {resp.status_code}")

    def list_intents(
        self, *, tenant_id: str, invoice_id: str | None = None, status: str | None = None
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        cursor: str | None = None
        seen_cursors: set[str] = set()
        for _ in range(200):
            params: dict[str, Any] = {"tenant_id": tenant_id, "limit": 200}
            if invoice_id:
                params["invoice_id"] = invoice_id
            if status:
                params["status"] = status
            if cursor is not None:
                params["cursor"] = cursor
            resp = self._request("GET", "/intents", params=params, timeout_s=self._eval_timeout_s)
            if resp.status_code != 200:
                raise UpstreamToolError("UPSTREAM_UNAVAILABLE", f"gate GET /intents HTTP {resp.status_code}")
            body = resp.json()
            if not isinstance(body, dict):
                break
            items.extend(body.get("items") or [])
            next_cursor = body.get("next_cursor")
            if not next_cursor or str(next_cursor) in seen_cursors:
                break
            seen_cursors.add(str(next_cursor))
            cursor = str(next_cursor)
        return items
