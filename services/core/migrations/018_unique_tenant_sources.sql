-- 018_unique_tenant_sources.sql
-- Enforce exclusive per-tenant ownership of external ingestion sources (mailbox and wallet_id)
-- so unlinked sources read from sim-world by mailbox or wallet_id cannot cross tenant boundaries.

CREATE UNIQUE INDEX IF NOT EXISTS uq_tenants_mailbox ON core.tenants (lower(mailbox));
CREATE UNIQUE INDEX IF NOT EXISTS uq_tenants_wallet_id ON core.tenants (wallet_id);
