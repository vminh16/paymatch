ALTER TABLE core.vendor_verifications
    ADD COLUMN evidence_note TEXT,
    ADD COLUMN decision_note TEXT;

CREATE POLICY merchant_vendor_account_changed_insert ON core.outbox
    FOR INSERT TO merchant
    WITH CHECK (
        type = 'vendor_account.changed'
        AND tenant_id = current_setting('app.tenant_id', true)
    );
