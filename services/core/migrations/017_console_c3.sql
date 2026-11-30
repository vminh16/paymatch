-- 017_console_c3.sql
-- Console C3: cases closure & action withdrawal/decision metadata,
-- access_log outcome ('ok', 'refused', 'not_found', 'ambiguous', 'error'),
-- rail_txn_id on payment_intent_links (restricted to worker/migrator + one-off ledger backfill),
-- narrow SECURITY DEFINER functions for CSKH evidence lookup & 1-hour same-ticket
-- document access (EXECUTE granted ONLY to console_api login role, NEVER to staff;
-- returns ONLY typed allowlisted fields, zero free text, zero raw_bytes),
-- and updated core.truncate_for_demo_reset().

-- 1. Case & case-action metadata columns + withdrawn status
ALTER TABLE risk.cases
    ADD COLUMN IF NOT EXISTS close_note TEXT NULL,
    ADD COLUMN IF NOT EXISTS closed_by TEXT NULL,
    ADD COLUMN IF NOT EXISTS closed_at TIMESTAMPTZ NULL;

ALTER TABLE risk.case_actions
    ADD COLUMN IF NOT EXISTS decision_note TEXT NULL;

ALTER TABLE risk.case_actions
    DROP CONSTRAINT IF EXISTS case_actions_status_check;

ALTER TABLE risk.case_actions
    ADD CONSTRAINT case_actions_status_check
    CHECK (status IN ('proposed', 'approved', 'rejected', 'applied', 'withdrawn'));

CREATE INDEX IF NOT EXISTS idx_risk_cases_status_created
    ON risk.cases(status, created_at DESC, case_id DESC);

CREATE INDEX IF NOT EXISTS idx_risk_case_actions_case_created
    ON risk.case_actions(case_id, created_at ASC, action_id ASC);

CREATE INDEX IF NOT EXISTS idx_risk_case_actions_proposed
    ON risk.case_actions(status)
    WHERE status = 'proposed';

-- 2. Access log outcome & query indexes
ALTER TABLE risk.access_log
    ADD COLUMN IF NOT EXISTS outcome TEXT NOT NULL DEFAULT 'ok';

ALTER TABLE risk.access_log
    DROP CONSTRAINT IF EXISTS access_log_outcome_check;

ALTER TABLE risk.access_log
    ADD CONSTRAINT access_log_outcome_check
    CHECK (outcome IN ('ok', 'refused', 'not_found', 'ambiguous', 'error'));

CREATE INDEX IF NOT EXISTS idx_risk_access_log_accessed_at
    ON risk.access_log(accessed_at DESC, log_id DESC);

CREATE INDEX IF NOT EXISTS idx_risk_access_log_ticket
    ON risk.access_log(ticket_id, accessed_at DESC);

CREATE INDEX IF NOT EXISTS idx_risk_access_log_staff
    ON risk.access_log(staff_id, accessed_at DESC);

-- 3. Rail transaction ID on payment_intent_links: ONLY worker/migrator may write rail_txn_id
ALTER TABLE core.payment_intent_links
    ADD COLUMN IF NOT EXISTS rail_txn_id TEXT NULL;

CREATE INDEX IF NOT EXISTS idx_payment_intent_links_rail_txn
    ON core.payment_intent_links(rail_txn_id)
    WHERE rail_txn_id IS NOT NULL;

REVOKE INSERT, UPDATE ON core.payment_intent_links FROM merchant;
GRANT INSERT (payment_intent_id, tenant_id, invoice_id, approval_id, created_at, gate_created_at)
    ON core.payment_intent_links TO merchant;

-- One-off backfill of rail_txn_id from ledger.payment_intents with verified linkage
DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'ledger'
          AND table_name = 'payment_intents'
          AND column_name = 'rail_txn_id'
    ) THEN
        EXECUTE $sql$
            UPDATE core.payment_intent_links pil
            SET rail_txn_id = lp.rail_txn_id
            FROM ledger.payment_intents lp
            WHERE pil.payment_intent_id = lp.payment_intent_id
              AND pil.tenant_id = lp.tenant_id
              AND pil.invoice_id = lp.invoice_id
              AND pil.approval_id = lp.approval_id
              AND lp.rail_txn_id IS NOT NULL
              AND pil.rail_txn_id IS NULL
        $sql$;
    END IF;
END
$$;

-- Allow worker to supersede stale CROSS_ALERT_HIT system findings on cross_alert.withdrawn
GRANT UPDATE ON core.findings TO worker;

-- Store per-indicator SIMO list_ref when indicators come from different lists
ALTER TABLE risk.hard_blocks
    ADD COLUMN IF NOT EXISTS indicator_list_refs JSONB NOT NULL DEFAULT '{}'::jsonb;

-- 4. Ticket-scoped 1-hour document access grants (managed exclusively by SECURITY DEFINER functions)
CREATE TABLE IF NOT EXISTS risk.evidence_document_grants (
    ticket_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    invoice_id TEXT NULL,
    granted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticket_id, document_id)
);

ALTER TABLE risk.evidence_document_grants
    ADD COLUMN IF NOT EXISTS invoice_id TEXT NULL;

ALTER TABLE risk.evidence_document_grants OWNER TO migrator;
REVOKE ALL ON risk.evidence_document_grants FROM PUBLIC;
GRANT ALL ON risk.evidence_document_grants TO migrator;

-- Clean up legacy regex helper if present from earlier revision
DROP FUNCTION IF EXISTS risk._mask_pii_text(TEXT);

-- 5. Narrow SECURITY DEFINER helper: lookup ONE evidence chain by exact key.
--    Returns ONLY typed allowlisted fields (NO free text, NO untrusted strings, NO raw bytes).
--    Checks p_staff_id exists in control.staff_users and holds support_agent or risk_lead.
--    EXECUTE granted ONLY to console_api login role (NEVER to staff).
DROP FUNCTION IF EXISTS risk.lookup_evidence_chain(TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TIMESTAMPTZ);
DROP FUNCTION IF EXISTS risk.lookup_evidence_chain(TEXT, TEXT, TEXT, TEXT, TEXT);
CREATE OR REPLACE FUNCTION risk.lookup_evidence_chain(
    p_staff_id TEXT,
    p_ticket_id TEXT,
    p_lookup_type TEXT,
    p_lookup_value TEXT,
    p_tenant_ref_salt TEXT
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, core, risk, control, pg_temp
AS $$
DECLARE
    v_now TIMESTAMPTZ := now();
    v_match_count INT := 0;
    v_invoice_id TEXT := NULL;
    v_payment_intent_id TEXT := NULL;
    v_rail_txn_id TEXT := NULL;
    v_link_approval_id TEXT := NULL;
    v_parts TEXT[];
    v_tax_id TEXT;
    v_symbol TEXT;
    v_number TEXT;
    v_number_norm TEXT;
    v_inv RECORD;
    v_doc RECORD;
    v_vendor_name TEXT := NULL;
    v_vendor_phone TEXT := NULL;
    v_vendor_tax_id TEXT := NULL;
    v_apv_id TEXT := NULL;
    v_apv_job_id TEXT := NULL;
    v_apv_status TEXT := NULL;
    v_apv_method TEXT := NULL;
    v_apv_channel TEXT := NULL;
    v_apv_amount BIGINT := NULL;
    v_apv_payee_account_id TEXT := NULL;
    v_apv_approver_user_id TEXT := NULL;
    v_apv_verification JSONB := NULL;
    v_apv_created_at TIMESTAMPTZ := NULL;
    v_apv_role TEXT := NULL;
    v_payee_acct TEXT := NULL;
    v_job_id TEXT := NULL;
    v_effective_date DATE := NULL;
    v_findings JSONB := '[]'::jsonb;
    v_tool_calls JSONB := '[]'::jsonb;
    v_contracts JSONB := '[]'::jsonb;
    v_tenant_ref TEXT;
BEGIN
    IF p_staff_id IS NULL OR NOT EXISTS (
        SELECT 1
        FROM control.staff_users su
        JOIN control.staff_roles sr ON sr.staff_id = su.staff_id
        WHERE su.staff_id = p_staff_id
          AND sr.role IN ('support_agent', 'risk_lead')
    ) THEN
        RAISE EXCEPTION 'STAFF_FORBIDDEN';
    END IF;
    IF p_ticket_id IS NULL OR p_ticket_id !~ '^CS-[0-9]{8}-[0-9]{4}$' THEN
        RAISE EXCEPTION 'TICKET_REQUIRED';
    END IF;
    IF p_lookup_type NOT IN ('payment_intent_id', 'rail_txn_id', 'invoice_ref') THEN
        RAISE EXCEPTION 'INVALID_LOOKUP_TYPE';
    END IF;
    IF p_lookup_value IS NULL OR length(trim(p_lookup_value)) = 0 THEN
        RAISE EXCEPTION 'INVALID_LOOKUP_VALUE';
    END IF;

    IF p_lookup_type = 'payment_intent_id' THEN
        SELECT pil.invoice_id, pil.payment_intent_id, pil.rail_txn_id, pil.approval_id
        INTO v_invoice_id, v_payment_intent_id, v_rail_txn_id, v_link_approval_id
        FROM core.payment_intent_links pil
        JOIN core.invoices i
          ON i.invoice_id = pil.invoice_id AND i.tenant_id = pil.tenant_id
        JOIN core.approvals a
          ON a.approval_id = pil.approval_id AND a.tenant_id = pil.tenant_id AND a.invoice_id = pil.invoice_id
        WHERE pil.payment_intent_id = trim(p_lookup_value)
        LIMIT 1;
    ELSIF p_lookup_type = 'rail_txn_id' THEN
        SELECT COUNT(*)
        INTO v_match_count
        FROM core.payment_intent_links pil
        JOIN core.invoices i
          ON i.invoice_id = pil.invoice_id AND i.tenant_id = pil.tenant_id
        JOIN core.approvals a
          ON a.approval_id = pil.approval_id AND a.tenant_id = pil.tenant_id AND a.invoice_id = pil.invoice_id
        WHERE pil.rail_txn_id = trim(p_lookup_value);

        IF v_match_count > 1 THEN
            RETURN jsonb_build_object('found', FALSE, 'ambiguous', TRUE);
        END IF;

        IF v_match_count = 1 THEN
            SELECT pil.invoice_id, pil.payment_intent_id, pil.rail_txn_id, pil.approval_id
            INTO v_invoice_id, v_payment_intent_id, v_rail_txn_id, v_link_approval_id
            FROM core.payment_intent_links pil
            JOIN core.invoices i
              ON i.invoice_id = pil.invoice_id AND i.tenant_id = pil.tenant_id
            JOIN core.approvals a
              ON a.approval_id = pil.approval_id AND a.tenant_id = pil.tenant_id AND a.invoice_id = pil.invoice_id
            WHERE pil.rail_txn_id = trim(p_lookup_value)
            LIMIT 1;
        END IF;
    ELSIF p_lookup_type = 'invoice_ref' THEN
        v_parts := string_to_array(trim(p_lookup_value), ':');
        IF array_length(v_parts, 1) IS DISTINCT FROM 3 THEN
            RETURN jsonb_build_object('found', FALSE, 'invalid', TRUE);
        END IF;
        v_tax_id := trim(v_parts[1]);
        v_symbol := trim(v_parts[2]);
        v_number := trim(v_parts[3]);
        v_number_norm := COALESCE(NULLIF(ltrim(v_number, '0'), ''), '0');

        SELECT COUNT(*)
        INTO v_match_count
        FROM core.invoices i
        WHERE i.seller_tax_id = v_tax_id
          AND upper(i.symbol) = upper(v_symbol)
          AND (i.number = v_number OR i.number_norm = v_number_norm);

        IF v_match_count > 1 THEN
            RETURN jsonb_build_object('found', FALSE, 'ambiguous', TRUE);
        END IF;

        IF v_match_count = 1 THEN
            SELECT i.invoice_id
            INTO v_invoice_id
            FROM core.invoices i
            WHERE i.seller_tax_id = v_tax_id
              AND upper(i.symbol) = upper(v_symbol)
              AND (i.number = v_number OR i.number_norm = v_number_norm)
            LIMIT 1;

            SELECT pil.payment_intent_id, pil.rail_txn_id, pil.approval_id
            INTO v_payment_intent_id, v_rail_txn_id, v_link_approval_id
            FROM core.payment_intent_links pil
            WHERE pil.invoice_id = v_invoice_id
            ORDER BY pil.gate_created_at DESC NULLS LAST, pil.created_at DESC
            LIMIT 1;
        END IF;
    END IF;

    IF v_invoice_id IS NULL THEN
        RETURN jsonb_build_object('found', FALSE);
    END IF;

    SELECT
        i.invoice_id,
        i.tenant_id,
        i.document_id,
        i.vendor_id,
        i.seller_tax_id,
        i.symbol,
        i.number,
        i.issued_on,
        i.created_at,
        i.total_vnd,
        i.status,
        i.severity,
        i.reason_codes
    INTO v_inv
    FROM core.invoices i
    WHERE i.invoice_id = v_invoice_id;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('found', FALSE);
    END IF;

    v_effective_date := COALESCE(v_inv.issued_on, (v_inv.created_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date);

    SELECT d.document_id, d.format, d.sha256, d.received_at
    INTO v_doc
    FROM core.invoice_documents d
    WHERE d.document_id = v_inv.document_id;

    IF v_inv.vendor_id IS NOT NULL THEN
        SELECT v.name, v.phone_on_file, v.tax_id
        INTO v_vendor_name, v_vendor_phone, v_vendor_tax_id
        FROM core.vendors v
        WHERE v.vendor_id = v_inv.vendor_id AND v.tenant_id = v_inv.tenant_id;
    END IF;

    -- Tie approval to the selected payment intent when present, else latest approval on invoice
    IF v_link_approval_id IS NOT NULL THEN
        SELECT
            a.approval_id, a.job_id, a.status, a.method, a.channel, a.amount_vnd,
            a.payee_account_id, a.approver_user_id, a.verification, a.created_at
        INTO
            v_apv_id, v_apv_job_id, v_apv_status, v_apv_method, v_apv_channel, v_apv_amount,
            v_apv_payee_account_id, v_apv_approver_user_id, v_apv_verification, v_apv_created_at
        FROM core.approvals a
        WHERE a.tenant_id = v_inv.tenant_id
          AND a.invoice_id = v_inv.invoice_id
          AND a.approval_id = v_link_approval_id;
    ELSE
        SELECT
            a.approval_id, a.job_id, a.status, a.method, a.channel, a.amount_vnd,
            a.payee_account_id, a.approver_user_id, a.verification, a.created_at
        INTO
            v_apv_id, v_apv_job_id, v_apv_status, v_apv_method, v_apv_channel, v_apv_amount,
            v_apv_payee_account_id, v_apv_approver_user_id, v_apv_verification, v_apv_created_at
        FROM core.approvals a
        WHERE a.tenant_id = v_inv.tenant_id AND a.invoice_id = v_inv.invoice_id
        ORDER BY a.created_at DESC
        LIMIT 1;
    END IF;

    IF v_apv_id IS NOT NULL THEN
        IF v_apv_approver_user_id IS NOT NULL THEN
            SELECT u.role INTO v_apv_role
            FROM core.users u
            WHERE u.tenant_id = v_inv.tenant_id AND u.user_id = v_apv_approver_user_id;
        END IF;
        SELECT
            CASE
                WHEN va.account_number IS NOT NULL AND length(va.account_number) >= 4
                    THEN '****' || right(va.account_number, 4)
                WHEN va.merchant_id IS NOT NULL
                    THEN '****' || right(va.merchant_id, 4)
                ELSE '***'
            END
        INTO v_payee_acct
        FROM core.vendor_accounts va
        WHERE va.tenant_id = v_inv.tenant_id AND va.vendor_account_id = v_apv_payee_account_id;
    END IF;

    -- Use the job that produced the decision being shown (approval.job_id), else latest completed investigation job
    v_job_id := v_apv_job_id;
    IF v_job_id IS NULL THEN
        SELECT j.job_id
        INTO v_job_id
        FROM core.jobs j
        WHERE j.tenant_id = v_inv.tenant_id
          AND j.invoice_id = v_inv.invoice_id
          AND j.task_type = 'investigate_invoice'
          AND j.status = 'completed'
        ORDER BY j.completed_at DESC NULLS LAST, j.created_at DESC
        LIMIT 1;
    END IF;

    -- Return ONLY typed allowlisted finding fields (NO free-text reason)
    IF v_job_id IS NOT NULL THEN
        SELECT COALESCE(jsonb_agg(
            jsonb_build_object(
                'finding_id', f.finding_id,
                'bot_id', f.bot_id,
                'severity', f.severity,
                'reason_codes', to_jsonb(f.reason_codes),
                'provenance', f.provenance,
                'created_at', f.created_at
            ) ORDER BY f.created_at ASC
        ), '[]'::jsonb)
        INTO v_findings
        FROM core.findings f
        WHERE f.tenant_id = v_inv.tenant_id
          AND f.invoice_id = v_inv.invoice_id
          AND (f.job_id = v_job_id OR f.job_id IS NULL)
          AND f.superseded = FALSE;

        SELECT COALESCE(jsonb_agg(
            jsonb_build_object(
                'tool_call_id', tc.tool_call_id,
                'tool_id', tc.tool_id,
                'bot_id', tc.bot_id,
                'provenance', tc.provenance,
                'at', tc.created_at
            ) ORDER BY tc.created_at ASC
        ), '[]'::jsonb)
        INTO v_tool_calls
        FROM core.tool_calls tc
        WHERE tc.tenant_id = v_inv.tenant_id
          AND tc.job_id = v_job_id;
    END IF;

    -- Contract items effective at the invoice date and actually matched/cited in that job's findings
    IF v_inv.vendor_id IS NOT NULL AND v_job_id IS NOT NULL THEN
        SELECT COALESCE(jsonb_agg(
            jsonb_build_object(
                'item_id', ci.item_id,
                'sku', ci.sku,
                'name', ci.name,
                'base_unit', ci.base_unit,
                'pack_spec', ci.pack_spec,
                'unit_price', ci.unit_price::text
            ) ORDER BY ci.sku ASC
        ), '[]'::jsonb)
        INTO v_contracts
        FROM core.vendor_contracts vc
        JOIN core.contract_items ci
          ON ci.contract_id = vc.contract_id AND ci.tenant_id = vc.tenant_id
        WHERE vc.tenant_id = v_inv.tenant_id
          AND vc.vendor_id = v_inv.vendor_id
          AND vc.status IN ('active', 'ended')
          AND vc.valid_from <= v_effective_date
          AND (vc.valid_to IS NULL OR vc.valid_to >= v_effective_date)
          AND EXISTS (
              SELECT 1
              FROM core.findings f,
                   jsonb_array_elements(f.evidence) AS ev
              WHERE f.tenant_id = v_inv.tenant_id
                AND f.invoice_id = v_inv.invoice_id
                AND f.job_id = v_job_id
                AND f.superseded = FALSE
                AND ev->>'kind' = 'contract_item'
                AND ev->>'ref_id' = ci.item_id
          );
    END IF;

    v_tenant_ref := 'ref_' || substr(encode(sha256((p_tenant_ref_salt || ':' || v_inv.tenant_id)::bytea), 'hex'), 1, 12);

    -- Grant 1-hour document access pinned to the looked-up invoice (commits only if outer transaction succeeds).
    -- No approval here: two chains of one document share the grant, so the document view carries no payee.
    INSERT INTO risk.evidence_document_grants (ticket_id, document_id, invoice_id, granted_at)
    VALUES (p_ticket_id, v_inv.document_id, v_inv.invoice_id, v_now)
    ON CONFLICT (ticket_id, document_id) DO UPDATE SET
        invoice_id = EXCLUDED.invoice_id,
        granted_at = EXCLUDED.granted_at;

    RETURN jsonb_build_object(
        'found', TRUE,
        'ticket_id', p_ticket_id,
        'tenant_ref', v_tenant_ref,
        'payment_intent_id', v_payment_intent_id,
        'rail_txn_id', v_rail_txn_id,
        'trace_id', v_job_id,
        'invoice', jsonb_build_object(
            'invoice_id', v_inv.invoice_id,
            'document_id', v_inv.document_id,
            'document_format', v_doc.format,
            'document_sha256', v_doc.sha256,
            'seller_name', v_vendor_name,
            -- Only an MST that matches this tenant's vendor registry is shown (an XML field may hold anything, e.g. a phone)
            'seller_tax_id', CASE
                WHEN v_inv.seller_tax_id IS NULL THEN NULL
                WHEN v_vendor_tax_id IS NOT NULL AND v_inv.seller_tax_id = v_vendor_tax_id THEN v_inv.seller_tax_id
                ELSE 'không xác minh được'
            END,
            'symbol', CASE
                WHEN v_inv.symbol ~ '^[1-9][A-Z0-9]{2,10}$' THEN v_inv.symbol
                ELSE 'không xác minh được'
            END,
            'number', CASE
                WHEN v_inv.number ~ '^[0-9]{1,8}$' THEN v_inv.number
                ELSE 'không xác minh được'
            END,
            'issued_on', v_inv.issued_on,
            'total_vnd', v_inv.total_vnd,
            'status', v_inv.status,
            'severity', v_inv.severity,
            'reason_codes', to_jsonb(v_inv.reason_codes),
            'payee_account_masked', v_payee_acct,
            'seller_phone_masked', CASE
                WHEN v_vendor_phone IS NULL OR length(trim(v_vendor_phone)) = 0 THEN NULL
                WHEN length(trim(v_vendor_phone)) >= 4
                    THEN '***' || right(trim(v_vendor_phone), 4)
                ELSE '***'
            END
        ),
        'contract_items_matched', v_contracts,
        'findings', v_findings,
        'tool_calls', v_tool_calls,
        'approval', CASE
            WHEN v_apv_id IS NULL THEN NULL
            ELSE jsonb_build_object(
                'approval_id', v_apv_id,
                'status', v_apv_status,
                'method', v_apv_method,
                'channel', v_apv_channel,
                'amount_vnd', v_apv_amount,
                'payee_account_masked', v_payee_acct,
                'approver_role', v_apv_role,
                'verification_result', v_apv_verification->>'result',
                'created_at', v_apv_created_at
            )
        END
    );
END;
$$;

-- 6. Narrow SECURITY DEFINER helper: returns ONLY typed allowlisted metadata + sha256
--    (NEVER raw_bytes, NEVER original XML) for same ticket within DB 1-hour window.
--    EXECUTE granted ONLY to console_api login role (NEVER to staff).
DROP FUNCTION IF EXISTS risk.lookup_evidence_document(TEXT, TEXT, TEXT, TEXT, TIMESTAMPTZ);
DROP FUNCTION IF EXISTS risk.lookup_evidence_document(TEXT, TEXT, TEXT);
CREATE OR REPLACE FUNCTION risk.lookup_evidence_document(
    p_staff_id TEXT,
    p_ticket_id TEXT,
    p_document_id TEXT
)
RETURNS TABLE (
    allowed BOOLEAN,
    found BOOLEAN,
    document_id TEXT,
    format TEXT,
    content_type TEXT,
    sha256 TEXT,
    received_at TIMESTAMPTZ,
    seller_name TEXT,
    seller_tax_id TEXT,
    symbol TEXT,
    invoice_number TEXT,
    issued_on DATE,
    total_vnd BIGINT,
    status TEXT,
    severity TEXT,
    reason_codes TEXT[],
    seller_phone_masked TEXT
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, core, risk, control, pg_temp
AS $$
DECLARE
    v_now TIMESTAMPTZ := now();
    v_grant RECORD;
    v_doc RECORD;
    v_inv RECORD;
    v_vendor_name TEXT := NULL;
    v_vendor_phone TEXT := NULL;
    v_vendor_tax_id TEXT := NULL;
BEGIN
    IF p_staff_id IS NULL OR NOT EXISTS (
        SELECT 1
        FROM control.staff_users su
        JOIN control.staff_roles sr ON sr.staff_id = su.staff_id
        WHERE su.staff_id = p_staff_id
          AND sr.role IN ('support_agent', 'risk_lead')
    ) THEN
        RAISE EXCEPTION 'STAFF_FORBIDDEN';
    END IF;
    IF p_ticket_id IS NULL OR p_ticket_id !~ '^CS-[0-9]{8}-[0-9]{4}$' THEN
        RAISE EXCEPTION 'TICKET_REQUIRED';
    END IF;

    SELECT g.granted_at, g.invoice_id INTO v_grant
    FROM risk.evidence_document_grants g
    WHERE g.ticket_id = p_ticket_id
      AND g.document_id = p_document_id
      AND g.granted_at >= v_now - INTERVAL '1 hour';

    IF NOT FOUND OR v_grant.granted_at IS NULL THEN
        RETURN QUERY SELECT
            FALSE, FALSE, NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TIMESTAMPTZ,
            NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::DATE, NULL::BIGINT,
            NULL::TEXT, NULL::TEXT, NULL::TEXT[], NULL::TEXT;
        RETURN;
    END IF;

    SELECT d.document_id, d.format, d.content_type, d.sha256, d.received_at
    INTO v_doc
    FROM core.invoice_documents d
    WHERE d.document_id = p_document_id;

    IF NOT FOUND THEN
        RETURN QUERY SELECT
            TRUE, FALSE, NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TIMESTAMPTZ,
            NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::DATE, NULL::BIGINT,
            NULL::TEXT, NULL::TEXT, NULL::TEXT[], NULL::TEXT;
        RETURN;
    END IF;

    IF v_grant.invoice_id IS NOT NULL THEN
        SELECT
            i.tenant_id, i.invoice_id, i.vendor_id, i.seller_tax_id, i.symbol, i.number,
            i.issued_on, i.total_vnd, i.status, i.severity, i.reason_codes
        INTO v_inv
        FROM core.invoices i
        WHERE i.invoice_id = v_grant.invoice_id;
    ELSE
        SELECT
            i.tenant_id, i.invoice_id, i.vendor_id, i.seller_tax_id, i.symbol, i.number,
            i.issued_on, i.total_vnd, i.status, i.severity, i.reason_codes
        INTO v_inv
        FROM core.invoices i
        WHERE i.document_id = p_document_id
        ORDER BY i.created_at DESC
        LIMIT 1;
    END IF;

    IF FOUND AND v_inv.vendor_id IS NOT NULL THEN
        SELECT v.name, v.phone_on_file, v.tax_id
        INTO v_vendor_name, v_vendor_phone, v_vendor_tax_id
        FROM core.vendors v
        WHERE v.vendor_id = v_inv.vendor_id AND v.tenant_id = v_inv.tenant_id;

    END IF;

    RETURN QUERY SELECT
        TRUE,
        TRUE,
        v_doc.document_id,
        v_doc.format,
        v_doc.content_type,
        v_doc.sha256,
        v_doc.received_at,
        v_vendor_name,
        CASE
            WHEN v_inv.seller_tax_id IS NULL THEN NULL
            WHEN v_vendor_tax_id IS NOT NULL AND v_inv.seller_tax_id = v_vendor_tax_id THEN v_inv.seller_tax_id
            ELSE 'không xác minh được'
        END,
        CASE
            WHEN v_inv.symbol IS NULL THEN NULL
            WHEN v_inv.symbol ~ '^[1-9][A-Z0-9]{2,10}$' THEN v_inv.symbol
            ELSE 'không xác minh được'
        END,
        CASE
            WHEN v_inv.number IS NULL THEN NULL
            WHEN v_inv.number ~ '^[0-9]{1,8}$' THEN v_inv.number
            ELSE 'không xác minh được'
        END,
        v_inv.issued_on,
        v_inv.total_vnd,
        v_inv.status,
        v_inv.severity,
        v_inv.reason_codes,
        CASE
            WHEN v_vendor_phone IS NULL OR length(trim(v_vendor_phone)) = 0 THEN NULL
            WHEN length(trim(v_vendor_phone)) >= 4
                THEN '***' || right(trim(v_vendor_phone), 4)
            ELSE '***'
        END;
END;
$$;

ALTER FUNCTION risk.lookup_evidence_chain(TEXT, TEXT, TEXT, TEXT, TEXT) OWNER TO migrator;
ALTER FUNCTION risk.lookup_evidence_document(TEXT, TEXT, TEXT) OWNER TO migrator;

REVOKE ALL ON FUNCTION risk.lookup_evidence_chain(TEXT, TEXT, TEXT, TEXT, TEXT) FROM PUBLIC, staff;
REVOKE ALL ON FUNCTION risk.lookup_evidence_document(TEXT, TEXT, TEXT) FROM PUBLIC, staff;

GRANT USAGE ON SCHEMA risk TO console_api;
GRANT EXECUTE ON FUNCTION risk.lookup_evidence_chain(TEXT, TEXT, TEXT, TEXT, TEXT) TO console_api, migrator;
GRANT EXECUTE ON FUNCTION risk.lookup_evidence_document(TEXT, TEXT, TEXT) TO console_api, migrator;

-- 7. Update core.truncate_for_demo_reset() to include risk.evidence_document_grants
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
        risk.evidence_document_grants,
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
