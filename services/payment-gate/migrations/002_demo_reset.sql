-- Migration 002: narrow demo-reset entry point for schema `ledger` (POST /gate/demo:reset, DEMO_MODE only).
-- The function exists in every deployment, so it guards itself at DB level:
--   * it refuses unless the database carries the demo marker `paymatch.demo_mode = on`, set only by the
--     demo compose init script (infra/init-gate-role.sql: ALTER DATABASE ... SET paymatch.demo_mode);
--   * it refuses (SQLSTATE PMD09) while any payment or escrow is still in flight at the rail;
--   * only the owner (`gate`, the role the demo Gate uses) may execute it.
-- TRUNCATE does not fire the row-level append-only trigger on ledger_entries.
CREATE OR REPLACE FUNCTION ledger.truncate_for_demo_reset()
RETURNS VOID
LANGUAGE plpgsql
SET search_path = pg_catalog, ledger, pg_temp
AS $$
BEGIN
    IF coalesce(current_setting('paymatch.demo_mode', true), '') <> 'on' THEN
        RAISE EXCEPTION 'ledger demo reset refused: database is not marked as demo'
            USING ERRCODE = 'PMD01';
    END IF;
    LOCK TABLE ledger.payment_intents, ledger.escrows IN EXCLUSIVE MODE;
    IF EXISTS (SELECT 1 FROM ledger.payment_intents WHERE status = 'executing')
       OR EXISTS (SELECT 1 FROM ledger.escrows WHERE status = 'pending' OR pending_action IS NOT NULL) THEN
        RAISE EXCEPTION 'ledger demo reset refused: a payment is in flight'
            USING ERRCODE = 'PMD09';
    END IF;
    TRUNCATE TABLE
        ledger.outbox,
        ledger.rail_transactions,
        ledger.daily_budgets,
        ledger.ledger_entries,
        ledger.invoice_claims,
        ledger.payment_tokens,
        ledger.escrows,
        ledger.payment_intents
    RESTART IDENTITY;
END;
$$;

REVOKE ALL ON FUNCTION ledger.truncate_for_demo_reset() FROM PUBLIC;
