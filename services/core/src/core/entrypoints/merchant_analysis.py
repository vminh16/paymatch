"""Explicit user command for investigation; never approves or pays."""
from fastapi import Depends, Header, Request
from paymatch_contracts import merchant as models

from core.merchant.application.analysis import conversation_analysis


def install_analysis_routes(app, *, database, clock, security_clock, settings, require_roles):
    from core.entrypoints.merchant_api import _own_conversation, _conversation_messages
    allowed = require_roles('owner', 'accountant')

    def read(principal, conversation_id):
        with database.connect(role='merchant', tenant_id=principal.tenant_id) as conn:
            conversation = _own_conversation(conn, principal, conversation_id)
            return conversation_analysis(conn, conversation, role=principal.role,
                has_questions=any(m['role'] == 'user' for m in _conversation_messages(conn, principal.tenant_id, conversation_id)))

    @app.get('/m/conversations/{conversation_id}/analysis', response_model=models.ConversationAnalysis)
    def get_analysis(conversation_id: str, principal=Depends(allowed)):
        return read(principal, conversation_id)

    @app.post('/m/conversations/{conversation_id}/analysis', status_code=202, response_model=models.AnalysisBatch)
    def start_analysis(
        conversation_id: str, body: models.EmptyInvoiceActionRequest, request: Request,
        idempotency_key: str | None = Header(default=None, alias='Idempotency-Key'),
        principal=Depends(allowed),
    ):
        from fastapi.responses import JSONResponse
        from psycopg.types.json import Jsonb
        from core.entrypoints.merchant_api import _lock_operational_idempotency, _check_idempotency, _store_idempotency
        from core.ingest.application.ingest_invoice import queue_invoice_investigation
        from core.merchant.application.analysis import new_invoices
        from core.merchant.application.serializers import fmt_ts
        from core.persistence.outbox import emit_invoice_status_changed
        from core.shared.errors import ProblemError
        from core.shared.ids import new_id

        now = clock.now()
        with database.connect(role='merchant', tenant_id=principal.tenant_id) as conn:
            # Check ownership before replay as idempotency keys are tenant-wide.
            conversation = _own_conversation(conn, principal, conversation_id, lock=True)
            idem = _lock_operational_idempotency(conn, request, principal, idempotency_key, body.model_dump_json())
            if existing := _check_idempotency(conn, **idem):
                return JSONResponse(status_code=existing[0], content=existing[1])
            questions = _conversation_messages(conn, principal.tenant_id, conversation_id)
            context = conversation.get('context') or {}
            if (conversation['status'] != 'open' or not any(m['role'] == 'user' for m in questions)
                or any(context.get(k) for k in ('invoice_id', 'purchase_order_id'))
                or context.get('bot_id') not in (None, 'chief-accountant')):
                raise ProblemError(409, 'INVALID_STATE', 'Coordinator command required',
                                   'Hãy hỏi điều phối trong hội thoại đang mở trước khi phân tích.')
            invoices = new_invoices(conn, principal.tenant_id, lock=True)
            if not invoices:
                raise ProblemError(409, 'INVALID_STATE', 'No new invoices', 'Không còn hóa đơn mới chưa phân tích; hãy làm mới hội thoại.')
            record = dict(batch_id=new_id('abn'), created_at=fmt_ts(now), members=[])
            for invoice in invoices:
                updated = conn.execute(
                    """UPDATE core.invoices SET status = 'investigating', version = version + 1, updated_at = %s
                       WHERE tenant_id = %s AND invoice_id = %s AND status = 'new' RETURNING *""",
                    (now, principal.tenant_id, invoice['invoice_id']),
                ).fetchone()
                job_id = queue_invoice_investigation(conn, tenant_id=principal.tenant_id, invoice_id=invoice['invoice_id'], now=now)
                record['members'].append(dict(invoice_id=invoice['invoice_id'], job_id=job_id))
                emit_invoice_status_changed(conn, previous_status='new', inv=updated, now=now, trace_id=None)
            records = [*(conversation.get('analysis_batches') or []), record]
            conn.execute(
                'UPDATE core.conversations SET analysis_batches = %s, updated_at = %s WHERE tenant_id = %s AND conversation_id = %s',
                (Jsonb(records), now, principal.tenant_id, conversation_id),
            )
            conversation['analysis_batches'] = records
            result = conversation_analysis(conn, conversation, role=principal.role, has_questions=True)['batches'][-1]
            _store_idempotency(conn, **idem, status_code=202, response_body=result, now=now)
        return JSONResponse(status_code=202, content=result)

    @app.get('/m/conversations/{conversation_id}/analysis/events')
    async def analysis_events(conversation_id: str, request: Request, principal=Depends(allowed)):
        import asyncio
        from anyio import to_thread
        import json
        import time
        from fastapi.responses import StreamingResponse
        from core.shared.ids import new_id

        # Same persisted job bot_states used by /m/jobs and its progress SSE.
        # One authoritative snapshot replaces 20 per-invoice streams and survives cursor expiry.
        first = await to_thread.run_sync(read, principal, conversation_id)

        async def generate():
            previous = None
            current = first
            last_yield = last_activity = time.monotonic()
            while True:
                if principal.session_exp and int(security_clock.now().timestamp()) >= principal.session_exp:
                    return
                encoded = json.dumps(current, ensure_ascii=False, sort_keys=True)
                now = time.monotonic()
                if encoded != previous:
                    previous = encoded
                    last_yield = last_activity = now
                    yield f'event: analysis.snapshot\nid: {new_id("evt")}\ndata: {encoded}\n\n'
                elif now - last_yield >= settings.sse_keepalive_interval_s:
                    last_yield = now
                    yield ': keep-alive\n\n'
                if await request.is_disconnected():
                    return
                if settings.sse_max_idle_seconds is not None and now - last_activity >= settings.sse_max_idle_seconds:
                    return
                await asyncio.sleep(settings.sse_poll_interval_s)
                current = await to_thread.run_sync(read, principal, conversation_id)
        return StreamingResponse(generate(), media_type='text/event-stream',
                                 headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})
