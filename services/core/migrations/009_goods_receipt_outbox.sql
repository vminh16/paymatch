CREATE POLICY merchant_goods_receipt_confirmed_insert ON core.outbox
    FOR INSERT TO merchant
    WITH CHECK (
        type = 'goods_receipt.confirmed'
        AND tenant_id = current_setting('app.tenant_id', true)
    );
