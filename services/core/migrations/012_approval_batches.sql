-- Stored, user-bound snapshots; approvals continue to use the existing core.approvals table.
CREATE TABLE core.approval_batch_previews (
    preview_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES core.tenants(tenant_id),
    user_id TEXT NOT NULL REFERENCES core.users(user_id),
    mandate_version INTEGER NOT NULL,
    items JSONB NOT NULL,
    snapshots JSONB NOT NULL,
    action_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX idx_approval_batch_previews_expires ON core.approval_batch_previews(expires_at);
CREATE TABLE core.approval_batches (
    batch_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES core.tenants(tenant_id),
    result JSONB NOT NULL
);

ALTER TABLE core.approval_batch_previews ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.approval_batch_previews FORCE ROW LEVEL SECURITY;
CREATE POLICY merchant_tenant_isolation ON core.approval_batch_previews FOR ALL TO merchant
    USING (tenant_id = current_setting('app.tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.tenant_id', true));
ALTER TABLE core.approval_batches ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.approval_batches FORCE ROW LEVEL SECURITY;
CREATE POLICY merchant_tenant_isolation ON core.approval_batches FOR ALL TO merchant
    USING (tenant_id = current_setting('app.tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.tenant_id', true));
-- Row locking requires UPDATE on at least one column; previews are otherwise immutable.
GRANT SELECT, INSERT, DELETE ON core.approval_batch_previews TO merchant;
GRANT UPDATE (preview_id) ON core.approval_batch_previews TO merchant;
GRANT SELECT, INSERT ON core.approval_batches TO merchant;
GRANT ALL ON core.approval_batch_previews, core.approval_batches TO migrator;

-- Keep demo reset behind the existing narrow SECURITY DEFINER entry point.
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

