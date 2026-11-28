-- Core-side index of Gate escrows (merchant-api has no ledger access; Gate stays the source of truth).
-- status mirrors Gate and is advanced by core-worker from escrow.* events.
CREATE TABLE IF NOT EXISTS core.escrow_links (
    escrow_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES core.tenants(tenant_id),
    purchase_order_id TEXT NOT NULL REFERENCES core.purchase_orders(purchase_order_id),
    vendor_id TEXT NOT NULL REFERENCES core.vendors(vendor_id),
    approval_id TEXT NOT NULL UNIQUE REFERENCES core.approvals(approval_id),
    status TEXT NOT NULL CHECK (status IN ('pending', 'held', 'released', 'refunded', 'failed')),
    expires_on DATE NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_escrow_links_po ON core.escrow_links(tenant_id, purchase_order_id);

ALTER TABLE core.escrow_links ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.escrow_links FORCE ROW LEVEL SECURITY;
CREATE POLICY merchant_tenant_isolation ON core.escrow_links
    FOR ALL TO merchant
    USING (tenant_id = current_setting('app.tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.tenant_id', true));
CREATE POLICY worker_access ON core.escrow_links FOR ALL TO worker USING (true) WITH CHECK (true);

GRANT SELECT, INSERT ON core.escrow_links TO merchant;
GRANT SELECT, UPDATE ON core.escrow_links TO worker;
GRANT ALL ON core.escrow_links TO migrator;
