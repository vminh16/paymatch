-- Demo marker for ledger.truncate_for_demo_reset() (POST /gate/demo:reset). Run by core-migrate as the DB owner on
-- every demo start, so old volumes get it too; never run outside DEMO_MODE=true. Idempotent.
DO $$
BEGIN
    EXECUTE format('ALTER DATABASE %I SET paymatch.demo_mode = %L', current_database(), 'on');
END
$$;
