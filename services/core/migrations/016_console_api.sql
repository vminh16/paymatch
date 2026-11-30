-- 016_console_api.sql
-- Least-privilege login role `console_api` (granted `staff`, NOINHERIT, NOBYPASSRLS),
-- console-only cross-alert metadata (never readable by `merchant`),
-- kill-switch release requests (maker-checker) & unique engaged target index,
-- anonymized alert occurrences, atomic console idempotency keys,
-- and updated core.truncate_for_demo_reset().

-- 1. Login role console_api (member of group role staff; never reads core.invoices)
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'console_api') THEN
        CREATE ROLE console_api LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD 'console_api_dev';
    END IF;
END
$$;

GRANT staff TO console_api;

-- 2. Additional console metadata on risk.alerts (staff-only table) and separate console-only
--    metadata table for cross_alerts so `merchant` (which has SELECT on risk.cross_alerts)
--    can never read internal staff notes or alert links.
ALTER TABLE risk.alerts
    ADD COLUMN IF NOT EXISTS dismiss_note TEXT NULL;

CREATE TABLE IF NOT EXISTS risk.cross_alert_metadata (
    cross_alert_id TEXT PRIMARY KEY REFERENCES risk.cross_alerts(cross_alert_id) ON DELETE CASCADE,
    alert_id TEXT NULL REFERENCES risk.alerts(alert_id) ON DELETE SET NULL,
    note TEXT NOT NULL DEFAULT ''
);

-- 3. Anonymized alert occurrences (never stores tenant_id or store name)
CREATE TABLE IF NOT EXISTS risk.alert_occurrences (
    occurrence_id TEXT PRIMARY KEY,
    alert_id TEXT NOT NULL REFERENCES risk.alerts(alert_id) ON DELETE CASCADE,
    tenant_ref TEXT NOT NULL,
    reason_codes TEXT[] NOT NULL DEFAULT '{}',
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_risk_alert_occurrences_alert
    ON risk.alert_occurrences(alert_id, occurred_at DESC);

-- 4. Maker-checker release requests & concurrency-safe unique engaged kill switch target
CREATE UNIQUE INDEX IF NOT EXISTS uq_policies_engaged_kill_switch_target
    ON control.policies (scope, COALESCE(target_id, ''))
    WHERE kind = 'kill_switch' AND status = 'engaged';

CREATE TABLE IF NOT EXISTS control.kill_switch_release_requests (
    request_id TEXT PRIMARY KEY,
    kill_switch_id TEXT NOT NULL REFERENCES control.policies(policy_id) ON DELETE CASCADE,
    reason TEXT NOT NULL,
    maker TEXT NOT NULL,
    checker TEXT NULL,
    decision_note TEXT NULL,
    status TEXT NOT NULL CHECK (status IN ('proposed', 'approved', 'rejected')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at TIMESTAMPTZ NULL
);
CREATE INDEX IF NOT EXISTS idx_ks_release_requests_ks
    ON control.kill_switch_release_requests(kill_switch_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_ks_release_requests_one_proposed
    ON control.kill_switch_release_requests(kill_switch_id)
    WHERE status = 'proposed';

-- 5. Console idempotency keys (claimed atomically before side effects; status/body populated before commit; 24h TTL)
CREATE TABLE IF NOT EXISTS control.console_idempotency_keys (
    staff_id TEXT NOT NULL,
    method TEXT NOT NULL,
    path TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    status_code INT NULL,
    response_body JSONB NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (staff_id, method, path, idempotency_key)
);

-- 6. Ownership and least-privilege grants (explicitly NO grant to `merchant` on console-only tables)
ALTER TABLE risk.cross_alert_metadata OWNER TO migrator;
ALTER TABLE risk.alert_occurrences OWNER TO migrator;
ALTER TABLE control.kill_switch_release_requests OWNER TO migrator;
ALTER TABLE control.console_idempotency_keys OWNER TO migrator;

REVOKE ALL ON risk.cross_alert_metadata FROM PUBLIC;
REVOKE ALL ON risk.alert_occurrences FROM PUBLIC;
REVOKE ALL ON control.kill_switch_release_requests FROM PUBLIC;
REVOKE ALL ON control.console_idempotency_keys FROM PUBLIC;

GRANT ALL ON risk.cross_alert_metadata TO migrator;
GRANT ALL ON risk.alert_occurrences TO migrator;
GRANT ALL ON control.kill_switch_release_requests TO migrator;
GRANT ALL ON control.console_idempotency_keys TO migrator;

GRANT SELECT, INSERT, UPDATE ON risk.cross_alert_metadata TO staff;
GRANT SELECT, INSERT, UPDATE ON risk.alert_occurrences TO staff;
GRANT SELECT, INSERT, UPDATE ON control.kill_switch_release_requests TO staff;
GRANT SELECT, INSERT, UPDATE, DELETE ON control.console_idempotency_keys TO staff;

GRANT SELECT, INSERT, UPDATE ON risk.alert_occurrences TO worker;

-- 6b. Revoke broad direct reads on tool_grants / bot_definitions / bot_versions from `staff`
--     and expose narrow SECURITY DEFINER catalog functions for kill-switch target selection.
DROP POLICY IF EXISTS staff_read_system_bots ON control.bot_definitions;
DROP POLICY IF EXISTS staff_read_system_bot_versions ON control.bot_versions;
DROP POLICY IF EXISTS staff_read_tool_grants ON control.tool_grants;

REVOKE ALL ON control.tool_grants FROM staff;
REVOKE ALL ON control.bot_definitions FROM staff;
REVOKE ALL ON control.bot_versions FROM staff;

CREATE OR REPLACE FUNCTION control.list_kill_switch_tenant_targets()
RETURNS TABLE (tenant_id TEXT, display_label TEXT)
LANGUAGE sql
SECURITY DEFINER
SET search_path = pg_catalog, core, control, pg_temp
AS $$
    SELECT
        t.tenant_id,
        'Chuỗi cửa hàng #' || ROW_NUMBER() OVER (ORDER BY t.created_at ASC, t.tenant_id ASC) AS display_label
    FROM core.tenants t
    ORDER BY t.created_at ASC, t.tenant_id ASC;
$$;

CREATE OR REPLACE FUNCTION control.list_kill_switch_bot_targets()
RETURNS TABLE (bot_id TEXT, display_name TEXT)
LANGUAGE sql
SECURITY DEFINER
SET search_path = pg_catalog, control, pg_temp
AS $$
    SELECT
        bd.bot_id,
        COALESCE(bv.manifest->>'name', bd.bot_id) AS display_name
    FROM control.bot_definitions bd
    LEFT JOIN control.bot_versions bv
      ON bv.bot_id = bd.bot_id
     AND bv.tenant_id = bd.tenant_id
     AND bv.version = bd.active_version
    WHERE bd.scope = 'system'
    ORDER BY bd.bot_id ASC;
$$;

CREATE OR REPLACE FUNCTION control.list_kill_switch_tool_targets()
RETURNS TABLE (tool_id TEXT, display_name TEXT)
LANGUAGE sql
SECURITY DEFINER
SET search_path = pg_catalog, control, pg_temp
AS $$
    SELECT tool_id, description AS display_name
    FROM control.tools
    ORDER BY tool_id ASC;
$$;

ALTER FUNCTION control.list_kill_switch_tenant_targets() OWNER TO migrator;
ALTER FUNCTION control.list_kill_switch_bot_targets() OWNER TO migrator;
ALTER FUNCTION control.list_kill_switch_tool_targets() OWNER TO migrator;

REVOKE ALL ON FUNCTION control.list_kill_switch_tenant_targets() FROM PUBLIC;
REVOKE ALL ON FUNCTION control.list_kill_switch_bot_targets() FROM PUBLIC;
REVOKE ALL ON FUNCTION control.list_kill_switch_tool_targets() FROM PUBLIC;

GRANT EXECUTE ON FUNCTION control.list_kill_switch_tenant_targets() TO staff, migrator;
GRANT EXECUTE ON FUNCTION control.list_kill_switch_bot_targets() TO staff, migrator;
GRANT EXECUTE ON FUNCTION control.list_kill_switch_tool_targets() TO staff, migrator;

-- 7. Update core.truncate_for_demo_reset() to explicitly include all new console tables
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
        control.console_idempotency_keys,
        control.kill_switch_release_requests,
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
        risk.cross_alert_metadata,
        risk.cross_alerts,
        risk.hard_blocks,
        risk.case_actions,
        risk.cases,
        risk.alert_occurrences,
        risk.alerts,
        risk.indicators
    RESTART IDENTITY CASCADE;
END;
$$;

ALTER FUNCTION core.truncate_for_demo_reset() OWNER TO migrator;
REVOKE ALL ON FUNCTION core.truncate_for_demo_reset() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core.truncate_for_demo_reset() TO demo_reset, migrator;
