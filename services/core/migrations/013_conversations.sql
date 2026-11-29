-- Conversations and their messages (merchant-api.md §3a, schemas.md §9).
-- Only the asking user reads a conversation; tenant RLS is the outer fence, code checks user_id.
CREATE TABLE core.conversations (
    conversation_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES core.tenants(tenant_id),
    user_id TEXT NOT NULL REFERENCES core.users(user_id),
    title TEXT NULL,
    context JSONB NULL,
    status TEXT NOT NULL CHECK (status IN ('open', 'archived')),
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX idx_conversations_owner ON core.conversations(tenant_id, user_id, updated_at DESC);

CREATE TABLE core.conversation_messages (
    message_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES core.tenants(tenant_id),
    conversation_id TEXT NOT NULL REFERENCES core.conversations(conversation_id),
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    text TEXT NOT NULL,
    status TEXT NULL CHECK (
        (role = 'user' AND status IS NULL)
        OR (role = 'assistant' AND status IN ('pending', 'completed', 'failed'))
    ),
    citations JSONB NOT NULL DEFAULT '[]'::jsonb,
    unverified_values JSONB NOT NULL DEFAULT '[]'::jsonb,
    tables JSONB NOT NULL DEFAULT '[]'::jsonb,
    proposed_actions JSONB NOT NULL DEFAULT '[]'::jsonb,
    job_id TEXT NULL REFERENCES core.jobs(job_id),
    created_at TIMESTAMPTZ NOT NULL,
    -- Turn order: the demo clock can repeat timestamps, so order by insertion instead.
    seq BIGINT GENERATED ALWAYS AS IDENTITY
);
CREATE INDEX idx_conversation_messages_conversation
    ON core.conversation_messages(tenant_id, conversation_id, seq);

ALTER TABLE core.conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.conversations FORCE ROW LEVEL SECURITY;
CREATE POLICY merchant_tenant_isolation ON core.conversations FOR ALL TO merchant
    USING (tenant_id = current_setting('app.tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.tenant_id', true));
ALTER TABLE core.conversation_messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.conversation_messages FORCE ROW LEVEL SECURITY;
CREATE POLICY merchant_tenant_isolation ON core.conversation_messages FOR ALL TO merchant
    USING (tenant_id = current_setting('app.tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.tenant_id', true));
-- merchant-api creates and archives; internal-api (same merchant role) writes the verified answer.
GRANT SELECT, INSERT ON core.conversations, core.conversation_messages TO merchant;
GRANT UPDATE (status, updated_at) ON core.conversations TO merchant;
GRANT UPDATE (text, status, citations, unverified_values, tables, proposed_actions)
    ON core.conversation_messages TO merchant;
GRANT ALL ON core.conversations, core.conversation_messages TO migrator;
-- Like 005: migrator owns the tables (and so the seq identity) so demo reset can RESTART IDENTITY.
ALTER TABLE core.conversations OWNER TO migrator;
ALTER TABLE core.conversation_messages OWNER TO migrator;

-- internal-api announces a stored answer (events.md §2) under the existing merchant outbox fence.
CREATE POLICY merchant_message_completed_insert ON core.outbox
    FOR INSERT TO merchant
    WITH CHECK (
        type = 'message.completed'
        AND tenant_id = current_setting('app.tenant_id', true)
    );

-- Demo reset also clears conversations (same narrow SECURITY DEFINER entry point).
CREATE OR REPLACE FUNCTION core.truncate_for_demo_reset()
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, core, control, risk, pg_temp
AS $$
BEGIN
    TRUNCATE TABLE
        core.sse_events,
        core.audit_events,
        core.outbox_receipts,
        core.processed_events,
        core.outbox_cursors,
        core.outbox,
        core.poll_cursors,
        core.webhook_events,
        core.idempotency_keys,
        core.conversation_messages,
        core.conversations,
        core.used_auth_proofs,
        core.approval_previews,
        core.approval_batch_previews,
        core.approval_batches,
        core.payment_intent_links,
        core.notifications,
        core.adjustment_requests,
        core.approvals,
        core.auto_pay_suspensions,
        core.mandates,
        core.briefs,
        core.bot_answers,
        core.findings,
        core.tool_calls,
        core.jobs,
        core.utility_readings,
        core.utility_accounts,
        core.expense_records,
        core.payables,
        core.goods_receipts,
        core.purchase_orders,
        core.invoice_messages,
        core.invoice_lines,
        core.invoices,
        core.invoice_documents,
        core.contract_items,
        core.vendor_contracts,
        core.vendor_verifications,
        core.vendor_accounts,
        core.vendors,
        core.users,
        core.stores,
        core.tenants,
        control.tool_grants,
        control.bot_versions,
        control.bot_definitions,
        control.skill_versions,
        control.skills,
        control.policies,
        control.model_configs,
        control.staff_roles,
        control.staff_users,
        control.tools,
        risk.access_log,
        risk.cross_alerts,
        risk.hard_blocks,
        risk.case_actions,
        risk.cases,
        risk.alerts,
        risk.indicators
    RESTART IDENTITY CASCADE;
END;
$$;

ALTER FUNCTION core.truncate_for_demo_reset() OWNER TO migrator;
REVOKE ALL ON FUNCTION core.truncate_for_demo_reset() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core.truncate_for_demo_reset() TO demo_reset, migrator;

