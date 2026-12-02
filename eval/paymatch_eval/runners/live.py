"""Live HTTP evaluation runner over existing PayMatch merchant-api (/m) and sim-world (/sim) APIs."""

from __future__ import annotations

import time
import uuid
from typing import Any

import httpx

from ..catalog import load_demo_identity
from ..guard import validate_live_target_urls, verify_live_demo_stack
from ..models import CaseType, EvalCase, EvalConfigId
from ..redaction import redact_text
from .base import (
    BotFindingObservation,
    InvestigationObservation,
    MultiturnObservation,
    QaObservation,
    RunnerExecutionError,
    RunOutcome,
    TurnObservation,
)

_SEVERITY_RANK: dict[str, int] = {"green": 0, "yellow": 1, "red": 2}
_REINVESTIGATABLE_STATUSES: frozenset[str] = frozenset(
    {"pending_approval", "blocked", "approved", "scheduled", "payment_failed"}
)
_TYPED_OPEN_KINDS: frozenset[str] = frozenset({"invoice", "purchase_order", "vendor"})


class _CaseNotRun(Exception):
    """Internal signal that a case/repeat cannot validly run and must be reported as not_run."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _extract_typed_refs_from_citations(citations: list[dict[str, Any]]) -> list[str]:
    refs: list[str] = []
    seen: set[str] = set()
    for c in citations:
        if not isinstance(c, dict):
            continue
        src = c.get("source")
        if not isinstance(src, dict):
            continue
        open_obj = src.get("open")
        if not isinstance(open_obj, dict):
            continue
        kind = open_obj.get("kind")
        oid = open_obj.get("id")
        if (
            isinstance(kind, str)
            and kind.strip() in _TYPED_OPEN_KINDS
            and isinstance(oid, str)
            and oid.strip()
        ):
            typed = f"{kind.strip()}:{oid.strip()}"
            if typed not in seen:
                seen.add(typed)
                refs.append(typed)
    return refs


class LiveHttpEvalRunner:
    """Runs live evaluation cases against a user-specified dedicated demo PayMatch stack."""

    def __init__(
        self,
        *,
        allow_live: bool,
        merchant_url: str | None,
        sim_url: str | None,
        allow_remote_demo: bool = False,
        reset_demo: bool = False,
        confirm_reset: bool = False,
        case_timeout_s: float = 240.0,
        ingest_timeout_s: float = 60.0,
        poll_interval_s: float = 2.0,
        http_timeout_s: float = 30.0,
        model_label: str | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self._allow_live = allow_live
        self._merchant_url = merchant_url
        self._sim_url = sim_url
        self._allow_remote_demo = allow_remote_demo
        self._reset_demo = reset_demo
        self._confirm_reset = confirm_reset
        self._case_timeout_s = case_timeout_s
        self._ingest_timeout_s = ingest_timeout_s
        self._poll_interval_s = poll_interval_s
        self._http_timeout_s = http_timeout_s
        self._model_label = model_label
        self._external_client = client
        self._client: httpx.Client | None = client
        self._merchant_base = ""
        self._sim_base = ""
        self._demo_password = ""
        self._jwt_by_phone: dict[str, str] = {}
        self._analysis_conv_by_phone: dict[str, str] = {}
        self._secrets: list[str] = []

    @property
    def secrets_to_redact(self) -> tuple[str, ...]:
        return tuple(self._secrets)

    def prepare(self) -> None:
        self._merchant_base, self._sim_base = validate_live_target_urls(
            allow_live=self._allow_live,
            merchant_url=self._merchant_url,
            sim_url=self._sim_url,
            allow_remote_demo=self._allow_remote_demo,
            reset_demo=self._reset_demo,
            confirm_reset=self._confirm_reset,
        )
        identity = load_demo_identity()
        self._demo_password = str(identity.get("demo_password") or "demo1234")
        self._secrets.append(self._demo_password)

        if self._client is None:
            self._client = httpx.Client(timeout=self._http_timeout_s)

        verified = verify_live_demo_stack(
            self._client,
            merchant_base=self._merchant_base,
            sim_base=self._sim_base,
            login_phone="0901000001",
            demo_password=self._demo_password,
        )
        owner_jwt = str(verified["session_jwt"])
        self._jwt_by_phone["0901000001"] = owner_jwt
        self._secrets.append(owner_jwt)

        if self._reset_demo and self._confirm_reset:
            res = self._merchant_request(
                "POST",
                "/demo:reset",
                phone="0901000001",
                json_body={},
                idempotent=True,
            )
            if res.status_code != 200:
                raise RunnerExecutionError(
                    "DEMO_RESET_FAILED",
                    f"POST /m/demo:reset returned HTTP {res.status_code}",
                )

    def _get_jwt(self, phone: str) -> str:
        if phone in self._jwt_by_phone:
            return self._jwt_by_phone[phone]
        assert self._client is not None
        login_res = self._client.post(
            f"{self._sim_base}/identity/merchant-logins",
            json={"phone": phone, "password": self._demo_password},
        )
        if login_res.status_code != 200:
            raise RunnerExecutionError(
                "AUTH_FAILED",
                f"sim-world login for demo user returned HTTP {login_res.status_code}",
            )
        momo_token = login_res.json().get("momo_token")
        if not momo_token:
            raise RunnerExecutionError("AUTH_FAILED", "sim-world login returned no token")
        self._secrets.append(str(momo_token))

        sess_res = self._client.post(
            f"{self._merchant_base}/auth/session",
            json={"momo_token": momo_token},
        )
        if sess_res.status_code != 200:
            raise RunnerExecutionError(
                "AUTH_FAILED",
                f"merchant-api /auth/session returned HTTP {sess_res.status_code}",
            )
        jwt = str(sess_res.json().get("session_jwt") or "")
        if not jwt:
            raise RunnerExecutionError("AUTH_FAILED", "merchant-api /auth/session returned no token")
        self._jwt_by_phone[phone] = jwt
        self._secrets.append(jwt)
        return jwt

    def _merchant_request(
        self,
        method: str,
        path: str,
        *,
        phone: str,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        idempotent: bool = False,
    ) -> httpx.Response:
        assert self._client is not None
        headers: dict[str, str] = {"Authorization": f"Bearer {self._get_jwt(phone)}"}
        if idempotent or method.upper() == "POST":
            headers["Idempotency-Key"] = str(uuid.uuid4())
        return self._client.request(
            method,
            f"{self._merchant_base}{path}",
            headers=headers,
            json=json_body,
            params=params,
        )

    def _trigger_collection_analysis(self, phone: str) -> None:
        cid = self._analysis_conv_by_phone.get(phone)
        if cid is None:
            created = self._merchant_request(
                "POST",
                "/conversations",
                phone=phone,
                json_body={"title": "Eval analysis trigger", "context": None},
            )
            if created.status_code not in {200, 201}:
                raise RunnerExecutionError(
                    "ANALYSIS_TRIGGER_FAILED",
                    f"POST /m/conversations returned HTTP {created.status_code}",
                )
            cid = str(created.json()["conversation_id"])
            self._analysis_conv_by_phone[phone] = cid
            # Seed one message per backend contract (see apps/web/e2e/baseline-helpers.ts)
            asked = self._merchant_request(
                "POST",
                f"/conversations/{cid}/messages",
                phone=phone,
                json_body={"text": "Hôm nay có gì?"},
            )
            if asked.status_code not in {200, 202}:
                raise RunnerExecutionError(
                    "ANALYSIS_TRIGGER_FAILED",
                    f"POST /m/conversations/{cid}/messages returned HTTP {asked.status_code}",
                )

        started = self._merchant_request(
            "POST",
            f"/conversations/{cid}/analysis",
            phone=phone,
            json_body={},
        )
        # 202 = analysis started; 409 = nothing waiting in 'new' state
        if started.status_code not in {200, 202, 409}:
            raise RunnerExecutionError(
                "ANALYSIS_TRIGGER_FAILED",
                f"POST /m/conversations/{cid}/analysis returned HTTP {started.status_code}",
            )

    def _deliver_scenario(self, template_id: str) -> list[str]:
        assert self._client is not None
        res = self._client.post(
            f"{self._sim_base}/scenario/invoices:send",
            json={"template_id": template_id},
        )
        if res.status_code != 200:
            raise RunnerExecutionError(
                "SIM_SEND_FAILED",
                f"POST /sim/scenario/invoices:send ({template_id}) returned HTTP {res.status_code}",
            )
        body = res.json()
        refs: list[str] = []
        primary_ref = body.get("message_id") or body.get("bill_id")
        if primary_ref:
            refs.append(str(primary_ref))
        for extra in body.get("extra_message_ids") or []:
            if extra and str(extra) not in refs:
                refs.append(str(extra))
        if not refs:
            raise RunnerExecutionError(
                "SIM_NO_REFS",
                f"Scenario {template_id} returned no message_id or bill_id",
            )
        return refs

    def _fetch_invoices_by_refs(
        self, refs: list[str], *, phone: str
    ) -> tuple[list[dict[str, Any]], list[int]]:
        items: list[dict[str, Any]] = []
        per_ref_counts: list[int] = []
        for ref in refs:
            res = self._merchant_request(
                "GET",
                "/invoices",
                phone=phone,
                params={"source_ref": ref, "limit": 5},
            )
            if res.status_code != 200:
                raise RunnerExecutionError(
                    "MERCHANT_API_ERROR",
                    f"GET /m/invoices?source_ref=... returned HTTP {res.status_code}",
                )
            page = res.json().get("items") or []
            per_ref_counts.append(len(page))
            items.extend(page)
        return items, per_ref_counts

    def _list_invoice_jobs(self, inv_id: str, *, phone: str) -> list[dict[str, Any]]:
        res = self._merchant_request("GET", f"/invoices/{inv_id}/jobs", phone=phone)
        if res.status_code != 200:
            raise RunnerExecutionError(
                "MERCHANT_API_ERROR",
                f"GET /m/invoices/{inv_id}/jobs returned HTTP {res.status_code}",
            )
        return list(res.json() or [])

    def _get_job(self, job_id: str, *, phone: str) -> dict[str, Any]:
        res = self._merchant_request("GET", f"/jobs/{job_id}", phone=phone)
        if res.status_code != 200:
            raise RunnerExecutionError(
                "MERCHANT_API_ERROR",
                f"GET /m/jobs/{job_id} returned HTTP {res.status_code}",
            )
        body = res.json()
        if not isinstance(body, dict):
            raise RunnerExecutionError(
                "MERCHANT_API_ERROR",
                f"GET /m/jobs/{job_id} returned unexpected payload",
            )
        return body

    def _wait_for_invoices(
        self,
        refs: list[str],
        *,
        phone: str,
        repeat_index: int,
    ) -> tuple[list[dict[str, Any]], dict[str, str]]:
        ingest_deadline = time.monotonic() + self._ingest_timeout_s
        items: list[dict[str, Any]] = []
        while True:
            items, per_ref_counts = self._fetch_invoices_by_refs(refs, phone=phone)
            if per_ref_counts and all(c > 0 for c in per_ref_counts):
                break
            if time.monotonic() >= ingest_deadline:
                raise RunnerExecutionError(
                    "INGEST_TIMEOUT",
                    f"Timed out after {self._ingest_timeout_s}s waiting for scenario invoice(s) to land",
                )
            time.sleep(self._poll_interval_s)

        expected_new_jobs: dict[str, str] = {}

        # On repeat > 1, genuinely start and observe a new reinvestigation job;
        # never silently reuse a paid/non-reinvestigatable invoice's stale verdict.
        if repeat_index > 1:
            for inv in items:
                status = str(inv.get("status") or "")
                if status not in _REINVESTIGATABLE_STATUSES:
                    raise _CaseNotRun(
                        f"REPEAT_REINVESTIGATE_UNAVAILABLE: invoice {inv['invoice_id']} has "
                        f"status={status!r} (not reinvestigatable for repeat #{repeat_index})"
                    )
            for inv in items:
                inv_id = str(inv["invoice_id"])
                prior_jobs = self._list_invoice_jobs(inv_id, phone=phone)
                prior_job_ids = {str(j["job_id"]) for j in prior_jobs if j.get("job_id")}

                reinv = self._merchant_request(
                    "POST",
                    f"/invoices/{inv_id}:reinvestigate",
                    phone=phone,
                    json_body={},
                )
                if reinv.status_code == 409:
                    cur_status = inv.get("status")
                    try:
                        err_body = reinv.json()
                        if isinstance(err_body, dict) and err_body.get("current_status"):
                            cur_status = err_body["current_status"]
                    except ValueError:
                        pass
                    raise _CaseNotRun(
                        f"REPEAT_REINVESTIGATE_UNAVAILABLE: POST /m/invoices/{inv_id}:reinvestigate "
                        f"returned 409 INVALID_STATE (current_status={cur_status!r})"
                    )
                if reinv.status_code not in {200, 202}:
                    raise RunnerExecutionError(
                        "REINVESTIGATE_FAILED",
                        f"POST /m/invoices/{inv_id}:reinvestigate returned HTTP {reinv.status_code}",
                    )
                reinv_body = reinv.json() if reinv.content else {}
                new_job_id = str(reinv_body.get("job_id") or "").strip() if isinstance(reinv_body, dict) else ""
                if not new_job_id or new_job_id in prior_job_ids:
                    raise RunnerExecutionError(
                        "REINVESTIGATE_NO_NEW_JOB",
                        f"POST /m/invoices/{inv_id}:reinvestigate did not return a fresh job_id (got {new_job_id!r})",
                    )
                expected_new_jobs[inv_id] = new_job_id
        elif any(inv.get("status") == "new" for inv in items):
            self._trigger_collection_analysis(phone)

        done_deadline = time.monotonic() + self._case_timeout_s
        while True:
            new_jobs_completed = True
            if expected_new_jobs:
                for inv_id, new_job_id in expected_new_jobs.items():
                    job = self._get_job(new_job_id, phone=phone)
                    j_status = str(job.get("status") or "")
                    if j_status == "failed":
                        raise RunnerExecutionError(
                            "INVESTIGATION_JOB_FAILED",
                            f"Reinvestigation job {new_job_id} for invoice {inv_id} failed",
                        )
                    if j_status != "completed":
                        new_jobs_completed = False

            items, _ = self._fetch_invoices_by_refs(refs, phone=phone)
            invoices_settled = bool(items) and all(
                inv.get("status") not in {"new", "investigating"} for inv in items
            )
            if invoices_settled and new_jobs_completed:
                if not expected_new_jobs:
                    for inv in items:
                        inv_id = str(inv["invoice_id"])
                        jobs = self._list_invoice_jobs(inv_id, phone=phone)
                        if jobs and jobs[-1].get("status") == "failed":
                            raise RunnerExecutionError(
                                "INVESTIGATION_JOB_FAILED",
                                f"Investigation job {jobs[-1].get('job_id')} for invoice {inv_id} failed",
                            )
                return items, expected_new_jobs

            if time.monotonic() >= done_deadline:
                statuses = [inv.get("status") for inv in items]
                raise RunnerExecutionError(
                    "INVESTIGATION_TIMEOUT",
                    f"Timed out after {self._case_timeout_s}s waiting for investigation completion; statuses={statuses}",
                )
            time.sleep(self._poll_interval_s)

    def _run_investigation(self, case: EvalCase, *, repeat_index: int) -> InvestigationObservation:
        assert case.template_id is not None
        started = time.monotonic()
        refs = self._deliver_scenario(case.template_id)
        summaries, expected_new_jobs = self._wait_for_invoices(
            refs, phone=case.user_phone, repeat_index=repeat_index
        )

        worst_sev: str | None = None
        all_codes: set[str] = set()
        invoice_ids: list[str] = []
        invoice_statuses: list[str] = []
        bots_called: list[str] = []
        bot_findings: list[BotFindingObservation] = []
        job_ids: list[str] = []
        model = self._model_label or "unknown"
        brief_prompt_hash: str | None = None
        brief_lines_count = 0
        brief_cited_evidence_count = 0
        proposed_channel: str | None = None

        for summary in summaries:
            inv_id = str(summary["invoice_id"])
            invoice_ids.append(inv_id)
            invoice_statuses.append(str(summary.get("status") or ""))

            detail_res = self._merchant_request("GET", f"/invoices/{inv_id}", phone=case.user_phone)
            if detail_res.status_code != 200:
                raise RunnerExecutionError(
                    "MERCHANT_API_ERROR",
                    f"GET /m/invoices/{inv_id} returned HTTP {detail_res.status_code}",
                )
            detail = detail_res.json()

            sev = detail.get("severity")
            if sev in _SEVERITY_RANK and (
                worst_sev is None or _SEVERITY_RANK[sev] > _SEVERITY_RANK[worst_sev]
            ):
                worst_sev = sev
            for rc in detail.get("reason_codes") or []:
                all_codes.add(str(rc))

            brief = detail.get("brief")
            if isinstance(brief, dict):
                if brief.get("model"):
                    model = str(brief["model"])
                if brief.get("prompt_hash"):
                    brief_prompt_hash = str(brief["prompt_hash"])
                brief_lines_count += len(brief.get("lines") or [])
                brief_cited_evidence_count += len(brief.get("cited_evidence") or [])

            findings_res = self._merchant_request(
                "GET", f"/invoices/{inv_id}/findings", phone=case.user_phone
            )
            if findings_res.status_code == 200:
                for f in findings_res.json() or []:
                    bid = str(f.get("bot_id") or "")
                    ch = f.get("proposed_channel")
                    if bid == "treasury" and ch:
                        proposed_channel = str(ch)
                    bot_findings.append(
                        BotFindingObservation(
                            bot_id=bid,
                            severity=f.get("severity"),
                            severity_reported=f.get("severity_reported"),
                            reason_codes=[str(c) for c in (f.get("reason_codes") or [])],
                            evidence_count=len(f.get("evidence") or []),
                            proposed_channel=str(ch) if ch else None,
                            prompt_hash=f.get("prompt_hash"),
                            skill_version=f.get("skill_version"),
                            skills_used=list(f.get("skills_used") or []),
                        )
                    )

            jobs = self._list_invoice_jobs(inv_id, phone=case.user_phone)
            target_job_id = expected_new_jobs.get(inv_id)
            selected_job: dict[str, Any] | None = None
            if target_job_id:
                matched = [j for j in jobs if str(j.get("job_id") or "") == target_job_id]
                selected_job = matched[-1] if matched else self._get_job(target_job_id, phone=case.user_phone)
            elif jobs:
                selected_job = jobs[-1]
            if selected_job:
                if selected_job.get("job_id"):
                    job_ids.append(str(selected_job["job_id"]))
                for b in selected_job.get("bots_called") or []:
                    bid = str(b.get("bot_id")) if isinstance(b, dict) else str(b)
                    if bid and bid not in bots_called:
                        bots_called.append(bid)

        elapsed_ms = int((time.monotonic() - started) * 1000)
        return InvestigationObservation(
            severity=worst_sev,
            reason_codes=sorted(all_codes),
            model=model,
            status="completed",
            invoice_ids=invoice_ids,
            invoice_statuses=invoice_statuses,
            bots_called=bots_called,
            bot_findings=bot_findings,
            proposed_channel=proposed_channel,
            brief_prompt_hash=brief_prompt_hash,
            brief_lines_count=brief_lines_count,
            brief_cited_evidence_count=brief_cited_evidence_count,
            duration_ms=elapsed_ms,
            job_ids=job_ids,
        )

    def _resolve_template_invoice_ids(self, template_id: str, *, phone: str) -> list[str]:
        refs = self._deliver_scenario(template_id)
        invs, _ = self._wait_for_invoices(refs, phone=phone, repeat_index=1)
        return [str(inv["invoice_id"]) for inv in invs if inv.get("invoice_id")]

    def _resolve_conversation_context(
        self, case: EvalCase
    ) -> tuple[dict[str, Any] | None, dict[str, list[str]]]:
        ctx: dict[str, Any] = {}
        resolved_targets: dict[str, list[str]] = {}

        if case.context_template_id:
            inv_ids = self._resolve_template_invoice_ids(
                case.context_template_id, phone=case.user_phone
            )
            if inv_ids:
                ctx["invoice_id"] = inv_ids[0]
                resolved_targets[case.context_template_id] = inv_ids
        elif case.context_purchase_order_id:
            ctx["purchase_order_id"] = case.context_purchase_order_id
        if case.context_bot_id:
            ctx["bot_id"] = case.context_bot_id

        extra_templates: list[str] = []
        if case.expected_target and case.expected_target.template_id:
            extra_templates.append(case.expected_target.template_id)
        for turn in case.turns:
            if turn.expected_target and turn.expected_target.template_id:
                extra_templates.append(turn.expected_target.template_id)

        for tid in dict.fromkeys(extra_templates):
            if tid not in resolved_targets:
                inv_ids = self._resolve_template_invoice_ids(tid, phone=case.user_phone)
                if inv_ids:
                    resolved_targets[tid] = inv_ids

        return (ctx or None), resolved_targets

    def _ask_turn(self, cid: str, text: str, *, phone: str, turn_index: int) -> TurnObservation:
        started = time.monotonic()
        sent = self._merchant_request(
            "POST",
            f"/conversations/{cid}/messages",
            phone=phone,
            json_body={"text": text},
        )
        if sent.status_code not in {200, 202}:
            raise RunnerExecutionError(
                "QUESTION_SEND_FAILED",
                f"POST /m/conversations/{cid}/messages returned HTTP {sent.status_code}",
            )
        sent_body = sent.json()
        job_id = str(sent_body.get("job_id") or "").strip()
        reply_id = str(sent_body.get("reply_message_id") or "").strip()
        if not reply_id:
            raise RunnerExecutionError(
                "INVALID_QUESTION_RESPONSE",
                f"POST /m/conversations/{cid}/messages missing required reply_message_id on turn {turn_index}",
            )

        deadline = time.monotonic() + self._case_timeout_s
        reply: dict[str, Any] | None = None
        while True:
            conv_res = self._merchant_request("GET", f"/conversations/{cid}", phone=phone)
            if conv_res.status_code != 200:
                raise RunnerExecutionError(
                    "CONVERSATION_READ_FAILED",
                    f"GET /m/conversations/{cid} returned HTTP {conv_res.status_code}",
                )
            messages = conv_res.json().get("messages") or []
            matched = [m for m in messages if isinstance(m, dict) and m.get("message_id") == reply_id]
            if matched:
                candidate = matched[-1]
                if candidate.get("role") != "assistant":
                    raise RunnerExecutionError(
                        "INVALID_REPLY_MESSAGE",
                        f"Expected role='assistant' for reply_message_id={reply_id}, got role={candidate.get('role')!r}",
                    )
                msg_status = candidate.get("status")
                if msg_status == "completed":
                    reply = candidate
                    break
                if msg_status == "failed":
                    raise RunnerExecutionError(
                        "QUESTION_JOB_FAILED",
                        f"Assistant reply {reply_id} failed on turn {turn_index} (job_id={job_id or 'unknown'})",
                    )
                if msg_status != "pending":
                    raise RunnerExecutionError(
                        "INVALID_REPLY_MESSAGE",
                        f"Unexpected status={msg_status!r} for assistant reply_message_id={reply_id}",
                    )

            if time.monotonic() >= deadline:
                raise RunnerExecutionError(
                    "QUESTION_TIMEOUT",
                    f"Timed out after {self._case_timeout_s}s waiting for assistant reply {reply_id} on turn {turn_index}",
                )
            time.sleep(self._poll_interval_s)

        assert reply is not None
        bots_called: list[str] = []
        if job_id:
            job_res = self._merchant_request("GET", f"/jobs/{job_id}", phone=phone)
            if job_res.status_code == 200:
                job_body = job_res.json()
                if isinstance(job_body, dict):
                    if job_body.get("status") == "failed":
                        raise RunnerExecutionError(
                            "QUESTION_JOB_FAILED",
                            f"Question job {job_id} failed on turn {turn_index}",
                        )
                    for b in job_body.get("bots_called") or []:
                        bid = str(b.get("bot_id")) if isinstance(b, dict) else str(b)
                        if bid:
                            bots_called.append(bid)

        citations = list(reply.get("citations") or [])
        resolved_refs = _extract_typed_refs_from_citations(citations)

        elapsed_ms = int((time.monotonic() - started) * 1000)
        return TurnObservation(
            turn_index=turn_index,
            status=str(reply.get("status") or "unknown"),
            text=str(reply.get("text") or ""),
            citations=citations,
            unverified_values=list(reply.get("unverified_values") or []),
            tables=list(reply.get("tables") or []),
            proposed_actions=list(reply.get("proposed_actions") or []),
            bots_called=bots_called,
            resolved_refs=resolved_refs,
            duration_ms=elapsed_ms,
            job_id=job_id or None,
        )

    def _archive_conversation_best_effort(self, cid: str, *, phone: str) -> None:
        try:
            self._merchant_request(
                "POST",
                f"/conversations/{cid}:archive",
                phone=phone,
                json_body={},
            )
        except (httpx.HTTPError, RunnerExecutionError):
            return

    def _run_qa(self, case: EvalCase) -> QaObservation:
        assert case.question is not None
        ctx, resolved_targets = self._resolve_conversation_context(case)
        created = self._merchant_request(
            "POST",
            "/conversations",
            phone=case.user_phone,
            json_body={"title": f"Eval {case.case_id}", "context": ctx},
        )
        if created.status_code not in {200, 201}:
            raise RunnerExecutionError(
                "CONVERSATION_CREATE_FAILED",
                f"POST /m/conversations returned HTTP {created.status_code}",
            )
        cid = str(created.json()["conversation_id"])
        try:
            turn = self._ask_turn(cid, case.question, phone=case.user_phone, turn_index=1)
        finally:
            self._archive_conversation_best_effort(cid, phone=case.user_phone)

        return QaObservation(
            status=turn.status,
            text=turn.text,
            model=self._model_label or "live-stack",
            citations=turn.citations,
            unverified_values=turn.unverified_values,
            tables=turn.tables,
            proposed_actions=turn.proposed_actions,
            bots_called=turn.bots_called,
            resolved_refs=turn.resolved_refs,
            resolved_targets=resolved_targets,
            duration_ms=turn.duration_ms,
            job_id=turn.job_id,
        )

    def _run_multiturn(self, case: EvalCase) -> MultiturnObservation:
        started = time.monotonic()
        ctx, resolved_targets = self._resolve_conversation_context(case)
        created = self._merchant_request(
            "POST",
            "/conversations",
            phone=case.user_phone,
            json_body={"title": f"Eval {case.case_id}", "context": ctx},
        )
        if created.status_code not in {200, 201}:
            raise RunnerExecutionError(
                "CONVERSATION_CREATE_FAILED",
                f"POST /m/conversations returned HTTP {created.status_code}",
            )
        cid = str(created.json()["conversation_id"])
        turns: list[TurnObservation] = []
        try:
            for spec in case.turns:
                try:
                    t_obs = self._ask_turn(
                        cid,
                        spec.user_text,
                        phone=case.user_phone,
                        turn_index=spec.turn_index,
                    )
                    turns.append(t_obs)
                except RunnerExecutionError as exc:
                    turns.append(
                        TurnObservation(
                            turn_index=spec.turn_index,
                            status="error",
                            text="",
                            error=redact_text(f"{exc.error_kind}: {exc}", self.secrets_to_redact),
                        )
                    )
                    break
        finally:
            self._archive_conversation_best_effort(cid, phone=case.user_phone)

        return MultiturnObservation(
            turns=turns,
            model=self._model_label or "live-stack",
            resolved_targets=resolved_targets,
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    def run_case(self, case: EvalCase, *, config_id: str, repeat_index: int) -> RunOutcome:
        if config_id != EvalConfigId.full_system.value:
            return RunOutcome(not_run_reason="CONFIG_UNAVAILABLE_IN_API", model="none")
        if not case.runnable:
            return RunOutcome(
                not_run_reason=case.not_runnable_reason or "NON_RUNNABLE_CASE",
                model="none",
            )

        started = time.monotonic()
        try:
            if case.case_type == CaseType.investigation:
                obs = self._run_investigation(case, repeat_index=repeat_index)
            elif case.case_type == CaseType.qa:
                obs = self._run_qa(case)
            else:
                obs = self._run_multiturn(case)
            return RunOutcome(observation=obs, model=obs.model, duration_ms=obs.duration_ms)
        except _CaseNotRun as exc:
            return RunOutcome(
                not_run_reason=redact_text(exc.reason, self.secrets_to_redact),
                model="none",
            )
        except RunnerExecutionError as exc:
            elapsed = int((time.monotonic() - started) * 1000)
            return RunOutcome(
                error_kind=exc.error_kind,
                error_message=redact_text(str(exc), self.secrets_to_redact),
                model="live-error",
                duration_ms=elapsed,
            )
        except httpx.HTTPError as exc:
            elapsed = int((time.monotonic() - started) * 1000)
            return RunOutcome(
                error_kind="HTTP_TRANSPORT_ERROR",
                error_message=redact_text(f"{type(exc).__name__}: {exc}", self.secrets_to_redact),
                model="live-error",
                duration_ms=elapsed,
            )
        except (KeyError, TypeError, ValueError, RuntimeError) as exc:
            elapsed = int((time.monotonic() - started) * 1000)
            return RunOutcome(
                error_kind="LIVE_RUNNER_ERROR",
                error_message=redact_text(f"{type(exc).__name__}: {exc}", self.secrets_to_redact),
                model="live-error",
                duration_ms=elapsed,
            )

    def close(self) -> None:
        for phone, cid in list(self._analysis_conv_by_phone.items()):
            self._archive_conversation_best_effort(cid, phone=phone)
        self._analysis_conv_by_phone.clear()
        if self._external_client is None and self._client is not None:
            self._client.close()
            self._client = None
