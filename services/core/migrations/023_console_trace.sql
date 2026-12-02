-- 021_console_trace.sql
-- Phase 2 A2: Read-only Console operational trace model (allowlist-only metadata,
-- keyed HMAC tenant_ref, narrow SECURITY DEFINER read functions executable ONLY by
-- console_api login role with DB staff role verification, gateway-only LEASE_LOST
-- historical attempt recording, typed read audit with batch retention pruning, and
-- updated core.truncate_for_demo_reset()).

-- ---------------------------------------------------------------------------
-- 1. Operational trace metadata tables (STRICTLY allowlisted metadata; NO payloads,
--    prompt text, transcripts, stack traces, PII, or tokens)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS core.job_attempts (
    tenant_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    attempt INT NOT NULL CHECK (attempt >= 1),
    worker_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed', 'lease_lost', 'superseded')),
    trace_id TEXT NULL,
    started_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    ended_at TIMESTAMPTZ NULL,
    lease_expires_at TIMESTAMPTZ NOT NULL,
    duration_ms INT NULL CHECK (duration_ms IS NULL OR duration_ms >= 0),
    error_code TEXT NULL,
    bot_versions JSONB NOT NULL DEFAULT '{}'::jsonb,
    bot_skills JSONB NOT NULL DEFAULT '{}'::jsonb,
    skipped_bots JSONB NOT NULL DEFAULT '[]'::jsonb,
    required_bot_ids TEXT[] NOT NULL DEFAULT '{}',
    model TEXT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id, job_id, attempt),
    FOREIGN KEY (tenant_id, job_id) REFERENCES core.jobs(tenant_id, job_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_job_attempts_job_attempt
    ON core.job_attempts(job_id, attempt ASC);
CREATE INDEX IF NOT EXISTS idx_job_attempts_started_at
    ON core.job_attempts(started_at DESC, job_id DESC);
CREATE INDEX IF NOT EXISTS idx_job_attempts_status_started
    ON core.job_attempts(status, started_at DESC);

CREATE TABLE IF NOT EXISTS core.job_trace_spans (
    tenant_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    attempt INT NOT NULL CHECK (attempt >= 1),
    span_id TEXT NOT NULL,
    parent_span_id TEXT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('supervisor', 'bot', 'tool', 'rewrite', 'load_skill')),
    name TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('core', 'runtime', 'runtime_local')),
    bot_id TEXT NULL,
    bot_version INT NULL CHECK (bot_version IS NULL OR bot_version >= 1),
    tool_id TEXT NULL,
    tool_call_id TEXT NULL,
    correlation_id TEXT NULL,
    model TEXT NULL,
    prompt_hash TEXT NULL,
    skills_used JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL CHECK (status IN ('running', 'ok', 'error', 'denied', 'timeout', 'invalid_output', 'incomplete')),
    error_code TEXT NULL,
    provenance TEXT NULL CHECK (provenance IS NULL OR provenance IN ('trusted', 'untrusted')),
    started_at TIMESTAMPTZ NOT NULL,
    ended_at TIMESTAMPTZ NULL,
    duration_ms INT NULL CHECK (duration_ms IS NULL OR duration_ms >= 0),
    last_event_id TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id, job_id, attempt, span_id),
    FOREIGN KEY (tenant_id, job_id) REFERENCES core.jobs(tenant_id, job_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_job_trace_spans_timeline
    ON core.job_trace_spans(job_id, attempt, started_at ASC, span_id ASC);
CREATE INDEX IF NOT EXISTS idx_job_trace_spans_bot
    ON core.job_trace_spans(bot_id, started_at DESC)
    WHERE bot_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_job_trace_spans_created_at
    ON core.job_trace_spans(created_at);

CREATE TABLE IF NOT EXISTS core.job_trace_event_receipts (
    tenant_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    attempt INT NOT NULL CHECK (attempt >= 1),
    event_id TEXT NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id, job_id, attempt, event_id),
    FOREIGN KEY (tenant_id, job_id) REFERENCES core.jobs(tenant_id, job_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_job_trace_receipts_received
    ON core.job_trace_event_receipts(received_at);

CREATE TABLE IF NOT EXISTS core.job_tool_events (
    event_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    attempt INT NOT NULL CHECK (attempt >= 1),
    bot_id TEXT NOT NULL,
    bot_version INT NULL CHECK (bot_version IS NULL OR bot_version >= 1),
    tool_id TEXT NOT NULL,
    tool_call_id TEXT NULL,
    source TEXT NOT NULL CHECK (source IN ('core_gateway', 'runtime_local')),
    status TEXT NOT NULL CHECK (status IN ('ok', 'error', 'denied')),
    error_code TEXT NULL,
    provenance TEXT NULL CHECK (provenance IS NULL OR provenance IN ('trusted', 'untrusted')),
    parent_span_id TEXT NULL,
    correlation_id TEXT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    ended_at TIMESTAMPTZ NULL,
    duration_ms INT NULL CHECK (duration_ms IS NULL OR duration_ms >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (tenant_id, job_id) REFERENCES core.jobs(tenant_id, job_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_job_tool_events_job_attempt
    ON core.job_tool_events(job_id, attempt, started_at ASC, event_id ASC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_job_tool_events_tool_call
    ON core.job_tool_events(tool_call_id)
    WHERE tool_call_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_job_tool_events_bot
    ON core.job_tool_events(bot_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_job_tool_events_created_at
    ON core.job_tool_events(created_at);

-- Indexes on core.jobs for operational job listing by time/kind/status
CREATE INDEX IF NOT EXISTS idx_jobs_console_list
    ON core.jobs(created_at DESC, job_id DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_console_kind_status
    ON core.jobs(task_type, status, created_at DESC);

-- Typed operational trace read audit log (SEPARATE from risk.access_log for ticketed CSKH evidence)
CREATE TABLE IF NOT EXISTS risk.trace_access_log (
    log_id TEXT PRIMARY KEY,
    staff_id TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('list_jobs', 'get_job_trace')),
    target_job_id TEXT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('ok', 'refused', 'not_found', 'error')),
    filter_summary JSONB NOT NULL DEFAULT '{}'::jsonb,
    accessed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS idx_risk_trace_access_log_accessed
    ON risk.trace_access_log(accessed_at DESC, log_id DESC);
CREATE INDEX IF NOT EXISTS idx_risk_trace_access_log_staff
    ON risk.trace_access_log(staff_id, accessed_at DESC);

-- ---------------------------------------------------------------------------
-- 2. Ownership, RLS, and least-privilege grants
-- ---------------------------------------------------------------------------

ALTER TABLE core.job_attempts OWNER TO migrator;
ALTER TABLE core.job_trace_spans OWNER TO migrator;
ALTER TABLE core.job_trace_event_receipts OWNER TO migrator;
ALTER TABLE core.job_tool_events OWNER TO migrator;
ALTER TABLE risk.trace_access_log OWNER TO migrator;

DO $$
DECLARE
    tbl TEXT;
    trace_core_tables TEXT[] := ARRAY[
        'job_attempts',
        'job_trace_spans',
        'job_trace_event_receipts',
        'job_tool_events'
    ];
BEGIN
    FOREACH tbl IN ARRAY trace_core_tables LOOP
        EXECUTE format('ALTER TABLE core.%I ENABLE ROW LEVEL SECURITY;', tbl);
        EXECUTE format('ALTER TABLE core.%I FORCE ROW LEVEL SECURITY;', tbl);
        EXECUTE format('DROP POLICY IF EXISTS merchant_tenant_isolation ON core.%I;', tbl);
        EXECUTE format(
            'CREATE POLICY merchant_tenant_isolation ON core.%I FOR ALL TO merchant USING (tenant_id = current_setting(''app.tenant_id'', true)) WITH CHECK (tenant_id = current_setting(''app.tenant_id'', true));',
            tbl
        );
        EXECUTE format('DROP POLICY IF EXISTS worker_access ON core.%I;', tbl);
        EXECUTE format(
            'CREATE POLICY worker_access ON core.%I FOR ALL TO worker USING (true) WITH CHECK (true);',
            tbl
        );
        EXECUTE format('REVOKE ALL ON core.%I FROM PUBLIC, staff, gate;', tbl);
        EXECUTE format('GRANT ALL ON core.%I TO migrator;', tbl);
        EXECUTE format('GRANT SELECT ON core.%I TO worker;', tbl);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE ON core.%I TO demo_reset;', tbl);
    END LOOP;
END
$$;

-- internal_api writes operational trace spans/attempts under SET LOCAL ROLE merchant + tenant RLS
GRANT SELECT, INSERT, UPDATE ON core.job_attempts, core.job_trace_spans TO merchant;
GRANT SELECT, INSERT ON core.job_trace_event_receipts, core.job_tool_events TO merchant;

-- risk.trace_access_log: append-only for staff (NO UPDATE/DELETE), NEVER readable by merchant
REVOKE ALL ON risk.trace_access_log FROM PUBLIC, merchant, gate;
GRANT ALL ON risk.trace_access_log TO migrator;
GRANT SELECT, INSERT ON risk.trace_access_log TO staff;
GRANT SELECT, INSERT, UPDATE ON risk.trace_access_log TO demo_reset;

-- ---------------------------------------------------------------------------
-- 3. Pure-SQL RFC 2104 HMAC-SHA256 helper matching core.shared.hashing.anonymize_tenant_ref
--    (No pgcrypto extension or superuser privilege required)
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION risk._hmac_tenant_ref(p_tenant_id TEXT, p_secret TEXT)
RETURNS TEXT
LANGUAGE plpgsql
IMMUTABLE
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_key BYTEA := convert_to(COALESCE(p_secret, ''), 'UTF8');
    v_msg BYTEA := convert_to('alert-occurrence:' || COALESCE(p_tenant_id, ''), 'UTF8');
    v_ipad BYTEA := decode(repeat('36', 64), 'hex');
    v_opad BYTEA := decode(repeat('5c', 64), 'hex');
    v_i INT;
    v_kb INT;
    v_hmac BYTEA;
BEGIN
    IF octet_length(v_key) > 64 THEN
        v_key := pg_catalog.sha256(v_key);
    END IF;
    IF octet_length(v_key) < 64 THEN
        v_key := v_key || decode(repeat('00', 64 - octet_length(v_key)), 'hex');
    END IF;
    FOR v_i IN 0..63 LOOP
        v_kb := get_byte(v_key, v_i);
        v_ipad := set_byte(v_ipad, v_i, v_kb # 54); -- 0x36
        v_opad := set_byte(v_opad, v_i, v_kb # 92); -- 0x5c
    END LOOP;
    v_hmac := pg_catalog.sha256(v_opad || pg_catalog.sha256(v_ipad || v_msg));
    RETURN 'tref_' || substr(encode(v_hmac, 'hex'), 1, 16);
END;
$$;

ALTER FUNCTION risk._hmac_tenant_ref(TEXT, TEXT) OWNER TO migrator;
REVOKE ALL ON FUNCTION risk._hmac_tenant_ref(TEXT, TEXT) FROM PUBLIC;

-- Helper: sanitize error_code strictly against contract TraceErrorCode allowlist
CREATE OR REPLACE FUNCTION risk._allowlist_trace_error_code(p_code TEXT)
RETURNS TEXT
LANGUAGE sql
IMMUTABLE
SET search_path = pg_catalog, pg_temp
AS $$
    SELECT CASE
        WHEN p_code IN (
            'TOOL_NOT_GRANTED',
            'TOOL_NOT_GRANTED_LOCAL',
            'SKILL_NOT_GRANTED',
            'UNKNOWN_TOOL',
            'KILL_SWITCH_ACTIVE',
            'LEASE_LOST',
            'INVALID_INPUT',
            'NOT_FOUND',
            'BOT_TIMEOUT',
            'BOT_INVALID_OUTPUT',
            'BOT_NOT_RUN',
            'BOT_DISABLED',
            'UPSTREAM_TIMEOUT',
            'UPSTREAM_UNAVAILABLE',
            'UNTRUSTED_DATA_BLOCKED',
            'LLM_ERROR',
            'RUNTIME_ERROR',
            'TOOL_ERROR',
            'UNSUPPORTED_TASK_TYPE'
        ) THEN p_code
        WHEN p_code = 'VALIDATION_FAILED' THEN 'INVALID_INPUT'
        WHEN p_code IS NULL OR length(trim(p_code)) = 0 THEN NULL
        ELSE 'RUNTIME_ERROR'
    END;
$$;

ALTER FUNCTION risk._allowlist_trace_error_code(TEXT) OWNER TO migrator;
REVOKE ALL ON FUNCTION risk._allowlist_trace_error_code(TEXT) FROM PUBLIC;

-- ---------------------------------------------------------------------------
-- 4. Update core.claim_next_job to atomically record attempt rows and mark
--    reclaimed running attempts as superseded (LEASE_LOST) in the same txn
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION core.claim_next_job(
    p_worker_id TEXT,
    p_allowed_types TEXT[],
    p_lease_seconds INT,
    p_max_concurrent INT,
    p_business_now TIMESTAMPTZ
)
RETURNS TABLE (
    job_id TEXT,
    task_type TEXT,
    tenant_id TEXT,
    attempt INT,
    lease_expires_at TIMESTAMPTZ,
    subject JSONB
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, core, pg_temp
AS $$
DECLARE
    v_now TIMESTAMPTZ;
    v_lease_until TIMESTAMPTZ;
    v_cand RECORD;
    v_running INT;
    v_locked RECORD;
    v_updated RECORD;
BEGIN
    FOR v_cand IN
        SELECT ranked.job_id, ranked.tenant_id
        FROM (
            SELECT
                j.job_id,
                j.tenant_id,
                CASE j.task_type
                    WHEN 'question' THEN 0
                    WHEN 'investigate_invoice' THEN 1
                    ELSE 2
                END AS prio,
                j.created_at,
                ROW_NUMBER() OVER (
                    PARTITION BY j.tenant_id
                    ORDER BY
                        CASE j.task_type
                            WHEN 'question' THEN 0
                            WHEN 'investigate_invoice' THEN 1
                            ELSE 2
                        END ASC,
                        j.created_at ASC
                ) AS rn
            FROM core.jobs j
            WHERE j.task_type = ANY(p_allowed_types)
              AND (
                j.status = 'queued'
                OR (j.status = 'running' AND j.lease_expires_at < clock_timestamp())
              )
        ) ranked
        WHERE ranked.rn <= 3
        ORDER BY ranked.rn ASC, ranked.prio ASC, ranked.created_at ASC
    LOOP
        PERFORM pg_advisory_xact_lock(hashtextextended('paymatch:claim:' || v_cand.tenant_id, 0));

        v_now := clock_timestamp();
        v_lease_until := v_now + make_interval(secs => GREATEST(p_lease_seconds, 1));

        SELECT COUNT(*) INTO v_running
        FROM core.jobs r
        WHERE r.tenant_id = v_cand.tenant_id
          AND r.status = 'running'
          AND r.lease_expires_at >= v_now;

        IF v_running >= p_max_concurrent THEN
            CONTINUE;
        END IF;

        SELECT j.job_id, j.tenant_id, j.status, j.attempt
        INTO v_locked
        FROM core.jobs j
        WHERE j.job_id = v_cand.job_id
          AND (
            j.status = 'queued'
            OR (j.status = 'running' AND j.lease_expires_at < v_now)
          )
        FOR UPDATE SKIP LOCKED;

        IF v_locked.job_id IS NULL THEN
            CONTINUE;
        END IF;

        -- If reclaiming an expired running lease, close the prior attempt as superseded (LEASE_LOST)
        IF v_locked.status = 'running' AND v_locked.attempt >= 1 THEN
            UPDATE core.job_attempts ja
            SET status = 'superseded',
                ended_at = COALESCE(ja.ended_at, v_now),
                error_code = COALESCE(ja.error_code, 'LEASE_LOST'),
                duration_ms = COALESCE(
                    ja.duration_ms,
                    GREATEST(0, FLOOR(EXTRACT(EPOCH FROM (v_now - ja.started_at)) * 1000)::INT)
                ),
                updated_at = v_now
            WHERE ja.tenant_id = v_locked.tenant_id
              AND ja.job_id = v_locked.job_id
              AND ja.attempt = v_locked.attempt
              AND ja.status = 'running';
        END IF;

        UPDATE core.jobs j
        SET status = 'running',
            attempt = j.attempt + 1,
            worker_id = p_worker_id,
            lease_expires_at = v_lease_until,
            started_at = COALESCE(j.started_at, p_business_now),
            updated_at = v_now
        WHERE j.job_id = v_locked.job_id
        RETURNING j.job_id, j.task_type, j.tenant_id, j.attempt, j.lease_expires_at, j.subject
        INTO v_updated;

        INSERT INTO core.job_attempts (
            tenant_id, job_id, attempt, worker_id, status, started_at, lease_expires_at, updated_at
        )
        VALUES (
            v_updated.tenant_id,
            v_updated.job_id,
            v_updated.attempt,
            p_worker_id,
            'running',
            v_now,
            v_lease_until,
            v_now
        )
        ON CONFLICT ON CONSTRAINT job_attempts_pkey DO NOTHING;

        RETURN QUERY SELECT
            v_updated.job_id,
            v_updated.task_type,
            v_updated.tenant_id,
            v_updated.attempt,
            v_updated.lease_expires_at,
            v_updated.subject;
        RETURN;
    END LOOP;
END;
$$;

ALTER FUNCTION core.claim_next_job(TEXT, TEXT[], INT, INT, TIMESTAMPTZ) OWNER TO migrator;
REVOKE ALL ON FUNCTION core.claim_next_job(TEXT, TEXT[], INT, INT, TIMESTAMPTZ) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core.claim_next_job(TEXT, TEXT[], INT, INT, TIMESTAMPTZ) TO internal_api;

-- ---------------------------------------------------------------------------
-- 5. Narrow gateway-only writer for verified tool denial / LEASE_LOST metadata
--    Separate from worker evidence (core.tool_calls) and result writes.
--    EXECUTE granted ONLY to internal_api login role (NEVER to merchant/staff).
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION core.record_gateway_tool_event(
    p_event_id TEXT,
    p_tenant_id TEXT,
    p_job_id TEXT,
    p_attempt INT,
    p_worker_id TEXT,
    p_bot_id TEXT,
    p_bot_version INT,
    p_tool_id TEXT,
    p_tool_call_id TEXT,
    p_status TEXT,
    p_error_code TEXT,
    p_provenance TEXT,
    p_parent_span_id TEXT,
    p_correlation_id TEXT,
    p_started_at TIMESTAMPTZ,
    p_ended_at TIMESTAMPTZ,
    p_duration_ms INT
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, core, control, pg_temp
AS $$
DECLARE
    v_attempt_verified BOOLEAN := FALSE;
    v_has_attempts BOOLEAN := FALSE;
    v_safe_tool_id TEXT;
BEGIN
    IF p_event_id IS NULL OR p_tenant_id IS NULL OR p_job_id IS NULL OR p_attempt IS NULL OR p_attempt < 1 THEN
        RETURN FALSE;
    END IF;
    IF p_status NOT IN ('ok', 'error', 'denied') THEN
        RETURN FALSE;
    END IF;

    -- Verify the claimed attempt actually belonged to (tenant_id, job_id, attempt, worker_id)
    SELECT EXISTS (
        SELECT 1 FROM core.job_attempts ja
        WHERE ja.tenant_id = p_tenant_id
          AND ja.job_id = p_job_id
    ) INTO v_has_attempts;

    IF v_has_attempts THEN
        SELECT EXISTS (
            SELECT 1 FROM core.job_attempts ja
            WHERE ja.tenant_id = p_tenant_id
              AND ja.job_id = p_job_id
              AND ja.attempt = p_attempt
              AND ja.worker_id = p_worker_id
        ) INTO v_attempt_verified;
    ELSE
        -- Legacy job created before migration 021 without core.job_attempts rows
        SELECT EXISTS (
            SELECT 1 FROM core.jobs j
            WHERE j.tenant_id = p_tenant_id
              AND j.job_id = p_job_id
              AND j.attempt >= p_attempt
              AND (j.attempt > p_attempt OR j.worker_id = p_worker_id)
        ) INTO v_attempt_verified;
    END IF;

    IF NOT v_attempt_verified THEN
        RETURN FALSE;
    END IF;

    -- Normalize unknown tool IDs to fixed sentinel '__unknown_tool__'
    IF p_tool_id = 'load_skill' OR EXISTS (SELECT 1 FROM control.tools t WHERE t.tool_id = p_tool_id) THEN
        v_safe_tool_id := p_tool_id;
    ELSE
        v_safe_tool_id := '__unknown_tool__';
    END IF;

    INSERT INTO core.job_tool_events (
        event_id, tenant_id, job_id, attempt, bot_id, bot_version,
        tool_id, tool_call_id, source, status, error_code, provenance,
        parent_span_id, correlation_id, started_at, ended_at, duration_ms
    )
    VALUES (
        p_event_id, p_tenant_id, p_job_id, p_attempt, p_bot_id, p_bot_version,
        v_safe_tool_id, p_tool_call_id, 'core_gateway', p_status, p_error_code, p_provenance,
        p_parent_span_id, p_correlation_id, p_started_at, p_ended_at,
        CASE WHEN p_duration_ms IS NOT NULL AND p_duration_ms >= 0 THEN p_duration_ms ELSE NULL END
    )
    ON CONFLICT (event_id) DO NOTHING;

    RETURN TRUE;
END;
$$;

ALTER FUNCTION core.record_gateway_tool_event(
    TEXT, TEXT, TEXT, INT, TEXT, TEXT, INT, TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TIMESTAMPTZ, TIMESTAMPTZ, INT
) OWNER TO migrator;
REVOKE ALL ON FUNCTION core.record_gateway_tool_event(
    TEXT, TEXT, TEXT, INT, TEXT, TEXT, INT, TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TIMESTAMPTZ, TIMESTAMPTZ, INT
) FROM PUBLIC, merchant, staff;
GRANT EXECUTE ON FUNCTION core.record_gateway_tool_event(
    TEXT, TEXT, TEXT, INT, TEXT, TEXT, INT, TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TIMESTAMPTZ, TIMESTAMPTZ, INT
) TO internal_api, migrator;

-- ---------------------------------------------------------------------------
-- 6. Narrow Console read functions (EXECUTE granted ONLY to console_api login role,
--    NEVER to staff; verifies PA/RL role in DB; returns ONLY allowlisted fields)
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION risk.list_console_jobs(
    p_staff_id TEXT,
    p_tenant_ref_secret TEXT,
    p_task_type TEXT,
    p_status TEXT,
    p_bot_id TEXT,
    p_tenant_ref TEXT,
    p_from TIMESTAMPTZ,
    p_to TIMESTAMPTZ,
    p_cursor_ts TIMESTAMPTZ,
    p_cursor_id TEXT,
    p_limit INT
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, core, risk, control, pg_temp
AS $$
DECLARE
    v_limit INT := LEAST(GREATEST(COALESCE(p_limit, 50), 1), 200);
    v_items JSONB := '[]'::jsonb;
BEGIN
    IF p_staff_id IS NULL OR NOT EXISTS (
        SELECT 1
        FROM control.staff_users su
        JOIN control.staff_roles sr ON sr.staff_id = su.staff_id
        WHERE su.staff_id = p_staff_id
          AND sr.role IN ('platform_admin', 'risk_lead')
    ) THEN
        RAISE EXCEPTION 'STAFF_FORBIDDEN';
    END IF;

    SELECT COALESCE(jsonb_agg(row_obj ORDER BY created_at DESC, job_id DESC), '[]'::jsonb)
    INTO v_items
    FROM (
        SELECT
            j.created_at,
            j.job_id,
            jsonb_build_object(
                'job_id', j.job_id,
                'trace_id', COALESCE(
                    (SELECT ja.trace_id FROM core.job_attempts ja
                     WHERE ja.tenant_id = j.tenant_id AND ja.job_id = j.job_id AND ja.trace_id IS NOT NULL
                     ORDER BY ja.attempt DESC LIMIT 1),
                    j.job_id
                ),
                'task_type', j.task_type,
                'status', j.status,
                'tenant_ref', risk._hmac_tenant_ref(j.tenant_id, p_tenant_ref_secret),
                'current_attempt', j.attempt,
                'attempt_count', GREATEST(
                    (SELECT COUNT(*)::INT FROM core.job_attempts ja
                     WHERE ja.tenant_id = j.tenant_id AND ja.job_id = j.job_id),
                    j.attempt
                ),
                'bot_ids', COALESCE(
                    (
                        SELECT jsonb_agg(DISTINCT b ORDER BY b)
                        FROM (
                            SELECT s.bot_id AS b
                            FROM core.job_trace_spans s
                            WHERE s.tenant_id = j.tenant_id AND s.job_id = j.job_id AND s.bot_id IS NOT NULL
                            UNION
                            SELECT tc.bot_id AS b
                            FROM core.tool_calls tc
                            WHERE tc.tenant_id = j.tenant_id AND tc.job_id = j.job_id AND tc.bot_id IS NOT NULL AND tc.bot_id <> 'supervisor'
                            UNION
                            SELECT te.bot_id AS b
                            FROM core.job_tool_events te
                            WHERE te.tenant_id = j.tenant_id AND te.job_id = j.job_id AND te.bot_id IS NOT NULL AND te.bot_id <> 'supervisor'
                            UNION
                            SELECT f.bot_id AS b
                            FROM core.findings f
                            WHERE f.tenant_id = j.tenant_id AND f.job_id = j.job_id AND f.bot_id NOT IN ('ingest', 'system')
                            UNION
                            SELECT ba.bot_id AS b
                            FROM core.bot_answers ba
                            WHERE ba.tenant_id = j.tenant_id AND ba.job_id = j.job_id
                            UNION
                            SELECT bc->>'bot_id' AS b
                            FROM jsonb_array_elements(COALESCE(j.bots_called, '[]'::jsonb)) bc
                            WHERE bc->>'bot_id' IS NOT NULL
                        ) bots_u
                    ),
                    '[]'::jsonb
                ),
                'denied_count', (
                    SELECT COUNT(*)::INT
                    FROM core.job_tool_events te
                    WHERE te.tenant_id = j.tenant_id
                      AND te.job_id = j.job_id
                      AND te.tool_call_id IS NULL
                      AND te.status = 'denied'
                ),
                'error_code', risk._allowlist_trace_error_code(
                    COALESCE(
                        (SELECT ja.error_code FROM core.job_attempts ja
                         WHERE ja.tenant_id = j.tenant_id AND ja.job_id = j.job_id AND ja.error_code IS NOT NULL
                         ORDER BY ja.attempt DESC LIMIT 1),
                        j.last_error->>'error_code'
                    )
                ),
                'has_missing_logs', (
                    (j.attempt > 0 AND NOT EXISTS (
                        SELECT 1 FROM core.job_attempts ja
                        WHERE ja.tenant_id = j.tenant_id AND ja.job_id = j.job_id
                    ))
                    OR EXISTS (
                        SELECT 1 FROM core.job_trace_spans s
                        WHERE s.tenant_id = j.tenant_id AND s.job_id = j.job_id
                          AND (s.status = 'incomplete' OR (s.ended_at IS NULL AND j.status IN ('completed', 'failed')))
                    )
                    OR EXISTS (
                        SELECT 1 FROM core.job_attempts ja
                        WHERE ja.tenant_id = j.tenant_id AND ja.job_id = j.job_id
                          AND (
                              ja.status IN ('lease_lost', 'superseded')
                              OR (ja.status = 'running' AND ja.lease_expires_at < clock_timestamp())
                          )
                    )
                    OR (
                        j.status IN ('completed', 'failed')
                        AND EXISTS (
                            SELECT 1 FROM core.job_attempts ja
                            WHERE ja.tenant_id = j.tenant_id AND ja.job_id = j.job_id
                        )
                        AND NOT EXISTS (
                            SELECT 1 FROM core.job_trace_spans s
                            WHERE s.tenant_id = j.tenant_id AND s.job_id = j.job_id
                        )
                    )
                ),
                'legacy_data', (
                    j.attempt > 0 AND NOT EXISTS (
                        SELECT 1 FROM core.job_attempts ja
                        WHERE ja.tenant_id = j.tenant_id AND ja.job_id = j.job_id
                    )
                ),
                'created_at', j.created_at,
                'started_at', COALESCE(
                    (SELECT MIN(ja.started_at) FROM core.job_attempts ja
                     WHERE ja.tenant_id = j.tenant_id AND ja.job_id = j.job_id),
                    j.started_at
                ),
                'completed_at', COALESCE(
                    (SELECT MAX(ja.ended_at) FROM core.job_attempts ja
                     WHERE ja.tenant_id = j.tenant_id AND ja.job_id = j.job_id AND ja.status IN ('completed', 'failed')),
                    j.completed_at
                ),
                'duration_ms', (
                    SELECT CASE
                        WHEN ja.duration_ms IS NOT NULL THEN ja.duration_ms
                        WHEN ja.ended_at IS NOT NULL THEN GREATEST(0, FLOOR(EXTRACT(EPOCH FROM (ja.ended_at - ja.started_at)) * 1000)::INT)
                        ELSE NULL
                    END
                    FROM core.job_attempts ja
                    WHERE ja.tenant_id = j.tenant_id AND ja.job_id = j.job_id
                    ORDER BY ja.attempt DESC
                    LIMIT 1
                )
            ) AS row_obj
        FROM core.jobs j
        WHERE (p_task_type IS NULL OR j.task_type = p_task_type)
          AND (p_status IS NULL OR j.status = p_status)
          AND (p_from IS NULL OR j.created_at >= p_from)
          AND (p_to IS NULL OR j.created_at <= p_to)
          AND (p_tenant_ref IS NULL OR risk._hmac_tenant_ref(j.tenant_id, p_tenant_ref_secret) = p_tenant_ref)
          AND (
              p_bot_id IS NULL
              OR EXISTS (
                  SELECT 1 FROM core.job_trace_spans s
                  WHERE s.tenant_id = j.tenant_id AND s.job_id = j.job_id AND s.bot_id = p_bot_id
              )
              OR EXISTS (
                  SELECT 1 FROM core.tool_calls tc
                  WHERE tc.tenant_id = j.tenant_id AND tc.job_id = j.job_id AND tc.bot_id = p_bot_id
              )
              OR EXISTS (
                  SELECT 1 FROM core.job_tool_events te
                  WHERE te.tenant_id = j.tenant_id AND te.job_id = j.job_id AND te.bot_id = p_bot_id
              )
              OR EXISTS (
                  SELECT 1 FROM core.findings f
                  WHERE f.tenant_id = j.tenant_id AND f.job_id = j.job_id AND f.bot_id = p_bot_id
              )
              OR EXISTS (
                  SELECT 1 FROM core.bot_answers ba
                  WHERE ba.tenant_id = j.tenant_id AND ba.job_id = j.job_id AND ba.bot_id = p_bot_id
              )
              OR EXISTS (
                  SELECT 1 FROM jsonb_array_elements(COALESCE(j.bots_called, '[]'::jsonb)) bc
                  WHERE bc->>'bot_id' = p_bot_id
              )
          )
          AND (
              p_cursor_ts IS NULL
              OR (j.created_at, j.job_id) < (p_cursor_ts, p_cursor_id)
          )
        ORDER BY j.created_at DESC, j.job_id DESC
        LIMIT v_limit + 1
    ) sub;

    RETURN jsonb_build_object('items', v_items);
END;
$$;

CREATE OR REPLACE FUNCTION risk.get_console_job_trace(
    p_staff_id TEXT,
    p_job_id TEXT,
    p_tenant_ref_secret TEXT,
    p_attempt INT,
    p_timeline_limit INT,
    p_timeline_offset INT
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, core, risk, control, pg_temp
AS $$
DECLARE
    v_now TIMESTAMPTZ := clock_timestamp();
    v_limit INT := LEAST(GREATEST(COALESCE(p_timeline_limit, 100), 1), 200);
    v_offset INT := GREATEST(COALESCE(p_timeline_offset, 0), 0);
    v_job RECORD;
    v_has_attempt_rows BOOLEAN := FALSE;
    v_legacy BOOLEAN := FALSE;
    v_trace_id TEXT;
    v_tenant_ref TEXT;
    v_attempts JSONB := '[]'::jsonb;
    v_att_num INT;
    v_ja core.job_attempts%ROWTYPE;
    v_eff_status TEXT;
    v_spans JSONB;
    v_tool_calls JSONB;
    v_denied JSONB;
    v_bots JSONB;
    v_missing_reasons TEXT[];
    v_has_missing BOOLEAN;
    v_any_missing BOOLEAN := FALSE;
    v_total_spans INT;
    v_total_tcs INT;
    v_total_denied INT;
    v_timeline_total INT;
    v_has_more BOOLEAN;
    v_top_spans JSONB := '[]'::jsonb;
    v_top_tcs JSONB := '[]'::jsonb;
    v_att_obj JSONB;
BEGIN
    IF p_staff_id IS NULL OR NOT EXISTS (
        SELECT 1
        FROM control.staff_users su
        JOIN control.staff_roles sr ON sr.staff_id = su.staff_id
        WHERE su.staff_id = p_staff_id
          AND sr.role IN ('platform_admin', 'risk_lead')
    ) THEN
        RAISE EXCEPTION 'STAFF_FORBIDDEN';
    END IF;

    SELECT
        j.job_id, j.tenant_id, j.task_type, j.status, j.attempt,
        j.worker_id, j.lease_expires_at, j.required_bot_ids, j.skipped_bots,
        j.last_error, j.created_at, j.started_at, j.completed_at
    INTO v_job
    FROM core.jobs j
    WHERE j.job_id = p_job_id;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('found', FALSE);
    END IF;

    v_tenant_ref := risk._hmac_tenant_ref(v_job.tenant_id, p_tenant_ref_secret);

    SELECT EXISTS (
        SELECT 1 FROM core.job_attempts ja
        WHERE ja.tenant_id = v_job.tenant_id AND ja.job_id = v_job.job_id
    ) INTO v_has_attempt_rows;

    v_legacy := (NOT v_has_attempt_rows) AND (v_job.attempt > 0);
    IF v_legacy THEN
        v_any_missing := TRUE;
    END IF;

    SELECT COALESCE(
        (SELECT ja.trace_id FROM core.job_attempts ja
         WHERE ja.tenant_id = v_job.tenant_id AND ja.job_id = v_job.job_id AND ja.trace_id IS NOT NULL
         ORDER BY ja.attempt DESC LIMIT 1),
        v_job.job_id
    ) INTO v_trace_id;

    FOR v_att_num IN
        SELECT att FROM (
            SELECT ja.attempt AS att
            FROM core.job_attempts ja
            WHERE ja.tenant_id = v_job.tenant_id AND ja.job_id = v_job.job_id
            UNION
            SELECT s.attempt AS att
            FROM core.job_trace_spans s
            WHERE s.tenant_id = v_job.tenant_id AND s.job_id = v_job.job_id AND s.attempt >= 1
            UNION
            SELECT te.attempt AS att
            FROM core.job_tool_events te
            WHERE te.tenant_id = v_job.tenant_id AND te.job_id = v_job.job_id AND te.attempt >= 1
            UNION
            SELECT tc.attempt AS att
            FROM core.tool_calls tc
            WHERE tc.tenant_id = v_job.tenant_id AND tc.job_id = v_job.job_id AND tc.attempt >= 1
            UNION
            SELECT f.attempt AS att
            FROM core.findings f
            WHERE f.tenant_id = v_job.tenant_id AND f.job_id = v_job.job_id AND f.attempt >= 1
            UNION
            SELECT ba.attempt AS att
            FROM core.bot_answers ba
            WHERE ba.tenant_id = v_job.tenant_id AND ba.job_id = v_job.job_id AND ba.attempt >= 1
            UNION
            SELECT v_job.attempt AS att WHERE v_job.attempt >= 1
        ) all_atts
        WHERE p_attempt IS NULL OR att = p_attempt
        ORDER BY att ASC
    LOOP
        v_ja := NULL;
        SELECT * INTO v_ja
        FROM core.job_attempts ja
        WHERE ja.tenant_id = v_job.tenant_id
          AND ja.job_id = v_job.job_id
          AND ja.attempt = v_att_num;

        v_missing_reasons := ARRAY[]::TEXT[];
        IF NOT FOUND THEN
            v_eff_status := 'legacy';
            v_missing_reasons := array_append(v_missing_reasons, 'legacy_no_trace_rows');
        ELSE
            IF v_ja.status = 'running' AND v_ja.lease_expires_at < v_now THEN
                v_eff_status := 'lease_lost';
            ELSE
                v_eff_status := v_ja.status;
            END IF;
            IF v_eff_status IN ('lease_lost', 'superseded') THEN
                v_missing_reasons := array_append(v_missing_reasons, 'lease_lost');
            END IF;
        END IF;

        SELECT COUNT(*)::INT INTO v_total_spans
        FROM core.job_trace_spans s
        WHERE s.tenant_id = v_job.tenant_id AND s.job_id = v_job.job_id AND s.attempt = v_att_num;

        SELECT COUNT(*)::INT INTO v_total_tcs
        FROM core.tool_calls tc
        WHERE tc.tenant_id = v_job.tenant_id AND tc.job_id = v_job.job_id AND tc.attempt = v_att_num;

        SELECT COUNT(*)::INT INTO v_total_denied
        FROM core.job_tool_events te
        WHERE te.tenant_id = v_job.tenant_id
          AND te.job_id = v_job.job_id
          AND te.attempt = v_att_num
          AND te.tool_call_id IS NULL
          AND te.status = 'denied';

        IF v_has_attempt_rows AND v_total_spans = 0 AND v_eff_status <> 'running' THEN
            v_missing_reasons := array_append(v_missing_reasons, 'missing_runtime_spans');
        END IF;

        IF EXISTS (
            SELECT 1 FROM core.job_trace_spans s
            WHERE s.tenant_id = v_job.tenant_id
              AND s.job_id = v_job.job_id
              AND s.attempt = v_att_num
              AND (
                  s.status = 'incomplete'
                  OR (s.ended_at IS NULL AND v_eff_status IN ('completed', 'failed', 'lease_lost', 'superseded', 'legacy'))
              )
        ) THEN
            v_missing_reasons := array_append(v_missing_reasons, 'incomplete_span');
        END IF;

        v_has_missing := COALESCE(array_length(v_missing_reasons, 1), 0) > 0;
        IF v_has_missing THEN
            v_any_missing := TRUE;
        END IF;

        -- Spans (paginated by timeline_limit / timeline_offset)
        SELECT COALESCE(jsonb_agg(sp_obj ORDER BY started_at ASC, span_id ASC), '[]'::jsonb)
        INTO v_spans
        FROM (
            SELECT
                s.started_at,
                s.span_id,
                jsonb_build_object(
                    'span_id', s.span_id,
                    'parent_span_id', s.parent_span_id,
                    'kind', s.kind,
                    'name', s.name,
                    'source', s.source,
                    'bot_id', s.bot_id,
                    'bot_version', COALESCE(
                        s.bot_version,
                        CASE
                            WHEN v_ja.bot_versions IS NOT NULL AND s.bot_id IS NOT NULL AND (v_ja.bot_versions ? s.bot_id)
                            THEN (v_ja.bot_versions->>s.bot_id)::INT
                            ELSE NULL
                        END
                    ),
                    'tool_id', CASE
                        WHEN s.tool_id IS NULL THEN NULL
                        WHEN s.tool_id = 'load_skill' OR EXISTS (SELECT 1 FROM control.tools t WHERE t.tool_id = s.tool_id)
                        THEN s.tool_id
                        ELSE '__unknown_tool__'
                    END,
                    'tool_call_id', s.tool_call_id,
                    'correlation_id', s.correlation_id,
                    'model', s.model,
                    'prompt_hash', s.prompt_hash,
                    'skills_used', COALESCE(s.skills_used, '[]'::jsonb),
                    'started_at', s.started_at,
                    'ended_at', s.ended_at,
                    'duration_ms', s.duration_ms,
                    'status', CASE
                        WHEN s.ended_at IS NULL AND s.status = 'running' AND v_eff_status IN ('completed', 'failed', 'lease_lost', 'superseded', 'legacy')
                        THEN 'incomplete'
                        ELSE s.status
                    END,
                    'error_code', risk._allowlist_trace_error_code(s.error_code),
                    'provenance', s.provenance,
                    'missing_end', (
                        s.status = 'incomplete'
                        OR (s.ended_at IS NULL AND v_eff_status IN ('completed', 'failed', 'lease_lost', 'superseded', 'legacy'))
                    )
                ) AS sp_obj
            FROM core.job_trace_spans s
            WHERE s.tenant_id = v_job.tenant_id
              AND s.job_id = v_job.job_id
              AND s.attempt = v_att_num
            ORDER BY s.started_at ASC, s.span_id ASC
            OFFSET v_offset
            LIMIT v_limit
        ) sp_sub;

        -- Authoritative tool_calls joined with operational metadata from core.job_tool_events
        -- NEVER returns input, output, or error.detail!
        SELECT COALESCE(jsonb_agg(tc_obj ORDER BY sort_at ASC, tool_call_id ASC), '[]'::jsonb)
        INTO v_tool_calls
        FROM (
            SELECT
                COALESCE(te.started_at, tc.created_at) AS sort_at,
                tc.tool_call_id,
                jsonb_build_object(
                    'tool_call_id', tc.tool_call_id,
                    'tool_id', CASE
                        WHEN EXISTS (SELECT 1 FROM control.tools t WHERE t.tool_id = tc.tool_id)
                        THEN tc.tool_id
                        ELSE '__unknown_tool__'
                    END,
                    'bot_id', tc.bot_id,
                    'bot_version', COALESCE(
                        te.bot_version,
                        CASE
                            WHEN v_ja.bot_versions IS NOT NULL AND (v_ja.bot_versions ? tc.bot_id)
                            THEN (v_ja.bot_versions->>tc.bot_id)::INT
                            ELSE NULL
                        END
                    ),
                    'provenance', tc.provenance,
                    'status', CASE WHEN tc.error IS NULL THEN 'ok' ELSE 'error' END,
                    'error_code', CASE
                        WHEN tc.error IS NULL THEN NULL
                        ELSE risk._allowlist_trace_error_code(tc.error->>'code')
                    END,
                    'started_at', COALESCE(te.started_at, tc.created_at),
                    'ended_at', COALESCE(te.ended_at, tc.created_at),
                    'duration_ms', te.duration_ms,
                    'parent_span_id', te.parent_span_id,
                    'correlation_id', te.correlation_id,
                    'source', 'core_evidence'
                ) AS tc_obj
            FROM core.tool_calls tc
            LEFT JOIN core.job_tool_events te
              ON te.tool_call_id = tc.tool_call_id
             AND te.tenant_id = tc.tenant_id
            WHERE tc.tenant_id = v_job.tenant_id
              AND tc.job_id = v_job.job_id
              AND tc.attempt = v_att_num
            ORDER BY COALESCE(te.started_at, tc.created_at) ASC, tc.tool_call_id ASC
            OFFSET v_offset
            LIMIT v_limit
        ) tc_sub;

        -- Denied tool calls (core_gateway & runtime_local; NEVER stored in core.tool_calls)
        SELECT COALESCE(jsonb_agg(dn_obj ORDER BY started_at ASC, event_id ASC), '[]'::jsonb)
        INTO v_denied
        FROM (
            SELECT
                te.started_at,
                te.event_id,
                jsonb_build_object(
                    'event_id', te.event_id,
                    'tool_id', CASE
                        WHEN te.tool_id = 'load_skill' OR EXISTS (SELECT 1 FROM control.tools t WHERE t.tool_id = te.tool_id)
                        THEN te.tool_id
                        ELSE '__unknown_tool__'
                    END,
                    'bot_id', te.bot_id,
                    'bot_version', COALESCE(
                        te.bot_version,
                        CASE
                            WHEN v_ja.bot_versions IS NOT NULL AND (v_ja.bot_versions ? te.bot_id)
                            THEN (v_ja.bot_versions->>te.bot_id)::INT
                            ELSE NULL
                        END
                    ),
                    'source', te.source,
                    'status', 'denied',
                    'error_code', COALESCE(risk._allowlist_trace_error_code(te.error_code), 'TOOL_NOT_GRANTED'),
                    'at', te.started_at,
                    'duration_ms', te.duration_ms,
                    'parent_span_id', te.parent_span_id,
                    'correlation_id', te.correlation_id
                ) AS dn_obj
            FROM core.job_tool_events te
            WHERE te.tenant_id = v_job.tenant_id
              AND te.job_id = v_job.job_id
              AND te.attempt = v_att_num
              AND te.tool_call_id IS NULL
              AND te.status = 'denied'
            ORDER BY te.started_at ASC, te.event_id ASC
            OFFSET v_offset
            LIMIT v_limit
        ) dn_sub;

        -- Per-attempt bot identity summary (version, prompt_hash, skills_used, model, status)
        SELECT COALESCE(jsonb_agg(bot_obj ORDER BY bot_id ASC), '[]'::jsonb)
        INTO v_bots
        FROM (
            SELECT
                b_ids.bot_id,
                jsonb_build_object(
                    'bot_id', b_ids.bot_id,
                    'bot_version', COALESCE(
                        (SELECT s.bot_version FROM core.job_trace_spans s
                         WHERE s.tenant_id = v_job.tenant_id AND s.job_id = v_job.job_id
                           AND s.attempt = v_att_num AND s.bot_id = b_ids.bot_id AND s.bot_version IS NOT NULL
                         ORDER BY s.started_at DESC LIMIT 1),
                        (SELECT f.bot_version FROM core.findings f
                         WHERE f.tenant_id = v_job.tenant_id AND f.job_id = v_job.job_id
                           AND f.attempt = v_att_num AND f.bot_id = b_ids.bot_id
                         ORDER BY f.created_at DESC LIMIT 1),
                        CASE
                            WHEN v_ja.bot_versions IS NOT NULL AND (v_ja.bot_versions ? b_ids.bot_id)
                            THEN (v_ja.bot_versions->>b_ids.bot_id)::INT
                            ELSE NULL
                        END
                    ),
                    'prompt_hash', COALESCE(
                        (SELECT s.prompt_hash FROM core.job_trace_spans s
                         WHERE s.tenant_id = v_job.tenant_id AND s.job_id = v_job.job_id
                           AND s.attempt = v_att_num AND s.bot_id = b_ids.bot_id AND s.prompt_hash IS NOT NULL
                         ORDER BY s.started_at DESC LIMIT 1),
                        (SELECT f.prompt_hash FROM core.findings f
                         WHERE f.tenant_id = v_job.tenant_id AND f.job_id = v_job.job_id
                           AND f.attempt = v_att_num AND f.bot_id = b_ids.bot_id
                         ORDER BY f.created_at DESC LIMIT 1)
                    ),
                    'skills_used', COALESCE(
                        (SELECT s.skills_used FROM core.job_trace_spans s
                         WHERE s.tenant_id = v_job.tenant_id AND s.job_id = v_job.job_id
                           AND s.attempt = v_att_num AND s.bot_id = b_ids.bot_id AND s.kind = 'bot'
                           AND jsonb_array_length(COALESCE(s.skills_used, '[]'::jsonb)) > 0
                         ORDER BY s.started_at DESC LIMIT 1),
                        CASE
                            WHEN v_ja.bot_skills IS NOT NULL AND (v_ja.bot_skills ? b_ids.bot_id)
                            THEN v_ja.bot_skills->b_ids.bot_id
                            ELSE '[]'::jsonb
                        END
                    ),
                    'model', COALESCE(
                        (SELECT s.model FROM core.job_trace_spans s
                         WHERE s.tenant_id = v_job.tenant_id AND s.job_id = v_job.job_id
                           AND s.attempt = v_att_num AND s.bot_id = b_ids.bot_id AND s.model IS NOT NULL
                         ORDER BY s.started_at DESC LIMIT 1),
                        v_ja.model
                    ),
                    'status', COALESCE(
                        (SELECT CASE
                            WHEN s.ended_at IS NULL AND s.status = 'running' AND v_eff_status IN ('completed', 'failed', 'lease_lost', 'superseded', 'legacy')
                            THEN 'incomplete'
                            ELSE s.status
                         END
                         FROM core.job_trace_spans s
                         WHERE s.tenant_id = v_job.tenant_id AND s.job_id = v_job.job_id
                           AND s.attempt = v_att_num AND s.bot_id = b_ids.bot_id AND s.kind = 'bot'
                         ORDER BY s.started_at DESC LIMIT 1),
                        CASE
                            WHEN EXISTS (
                                SELECT 1 FROM core.findings f
                                WHERE f.tenant_id = v_job.tenant_id AND f.job_id = v_job.job_id
                                  AND f.attempt = v_att_num AND f.bot_id = b_ids.bot_id
                                  AND 'BOT_TIMEOUT' = ANY(f.reason_codes)
                            ) THEN 'timeout'
                            WHEN EXISTS (
                                SELECT 1 FROM core.findings f
                                WHERE f.tenant_id = v_job.tenant_id AND f.job_id = v_job.job_id
                                  AND f.attempt = v_att_num AND f.bot_id = b_ids.bot_id
                                  AND 'BOT_INVALID_OUTPUT' = ANY(f.reason_codes)
                            ) THEN 'invalid_output'
                            ELSE 'ok'
                        END
                    ),
                    'error_code', risk._allowlist_trace_error_code(
                        (SELECT s.error_code FROM core.job_trace_spans s
                         WHERE s.tenant_id = v_job.tenant_id AND s.job_id = v_job.job_id
                           AND s.attempt = v_att_num AND s.bot_id = b_ids.bot_id AND s.kind = 'bot'
                         ORDER BY s.started_at DESC LIMIT 1)
                    ),
                    'started_at', (
                        SELECT MIN(s.started_at) FROM core.job_trace_spans s
                        WHERE s.tenant_id = v_job.tenant_id AND s.job_id = v_job.job_id
                          AND s.attempt = v_att_num AND s.bot_id = b_ids.bot_id AND s.kind = 'bot'
                    ),
                    'ended_at', (
                        SELECT MAX(s.ended_at) FROM core.job_trace_spans s
                        WHERE s.tenant_id = v_job.tenant_id AND s.job_id = v_job.job_id
                          AND s.attempt = v_att_num AND s.bot_id = b_ids.bot_id AND s.kind = 'bot'
                    ),
                    'duration_ms', (
                        SELECT s.duration_ms FROM core.job_trace_spans s
                        WHERE s.tenant_id = v_job.tenant_id AND s.job_id = v_job.job_id
                          AND s.attempt = v_att_num AND s.bot_id = b_ids.bot_id AND s.kind = 'bot'
                        ORDER BY s.started_at DESC LIMIT 1
                    )
                ) AS bot_obj
            FROM (
                SELECT DISTINCT bot_id FROM (
                    SELECT s.bot_id FROM core.job_trace_spans s
                    WHERE s.tenant_id = v_job.tenant_id AND s.job_id = v_job.job_id
                      AND s.attempt = v_att_num AND s.bot_id IS NOT NULL
                    UNION
                    SELECT tc.bot_id FROM core.tool_calls tc
                    WHERE tc.tenant_id = v_job.tenant_id AND tc.job_id = v_job.job_id
                      AND tc.attempt = v_att_num AND tc.bot_id IS NOT NULL AND tc.bot_id <> 'supervisor'
                    UNION
                    SELECT te.bot_id FROM core.job_tool_events te
                    WHERE te.tenant_id = v_job.tenant_id AND te.job_id = v_job.job_id
                      AND te.attempt = v_att_num AND te.bot_id IS NOT NULL AND te.bot_id <> 'supervisor'
                    UNION
                    SELECT f.bot_id FROM core.findings f
                    WHERE f.tenant_id = v_job.tenant_id AND f.job_id = v_job.job_id
                      AND f.attempt = v_att_num AND f.bot_id NOT IN ('ingest', 'system')
                    UNION
                    SELECT ba.bot_id FROM core.bot_answers ba
                    WHERE ba.tenant_id = v_job.tenant_id AND ba.job_id = v_job.job_id
                      AND ba.attempt = v_att_num
                ) bu
            ) b_ids
        ) bots_sub;

        v_timeline_total := GREATEST(v_total_spans, v_total_tcs, v_total_denied);
        v_has_more := (v_offset + v_limit) < v_timeline_total;

        v_att_obj := jsonb_build_object(
            'attempt', v_att_num,
            'worker_id', COALESCE(v_ja.worker_id, CASE WHEN v_att_num = v_job.attempt THEN v_job.worker_id ELSE NULL END),
            'status', v_eff_status,
            'started_at', COALESCE(v_ja.started_at, CASE WHEN v_att_num = 1 THEN v_job.started_at ELSE NULL END),
            'ended_at', COALESCE(v_ja.ended_at, CASE WHEN v_att_num = v_job.attempt THEN v_job.completed_at ELSE NULL END),
            'lease_expires_at', COALESCE(v_ja.lease_expires_at, CASE WHEN v_att_num = v_job.attempt THEN v_job.lease_expires_at ELSE NULL END),
            'duration_ms', CASE
                WHEN v_ja.duration_ms IS NOT NULL THEN v_ja.duration_ms
                WHEN v_ja.started_at IS NOT NULL AND v_ja.ended_at IS NOT NULL
                THEN GREATEST(0, FLOOR(EXTRACT(EPOCH FROM (v_ja.ended_at - v_ja.started_at)) * 1000)::INT)
                ELSE NULL
            END,
            'error_code', risk._allowlist_trace_error_code(
                COALESCE(
                    v_ja.error_code,
                    CASE WHEN v_eff_status = 'lease_lost' THEN 'LEASE_LOST' ELSE NULL END,
                    CASE WHEN v_att_num = v_job.attempt THEN v_job.last_error->>'error_code' ELSE NULL END
                )
            ),
            'model', v_ja.model,
            'required_bot_ids', to_jsonb(COALESCE(
                CASE WHEN v_ja.required_bot_ids IS NOT NULL AND array_length(v_ja.required_bot_ids, 1) > 0 THEN v_ja.required_bot_ids ELSE NULL END,
                v_job.required_bot_ids,
                ARRAY[]::TEXT[]
            )),
            'skipped_bots', COALESCE(
                CASE WHEN v_ja.skipped_bots IS NOT NULL AND jsonb_array_length(v_ja.skipped_bots) > 0 THEN v_ja.skipped_bots ELSE NULL END,
                v_job.skipped_bots,
                '[]'::jsonb
            ),
            'bots', v_bots,
            'has_missing_logs', v_has_missing,
            'missing_reasons', to_jsonb(v_missing_reasons),
            'spans', v_spans,
            'tool_calls', v_tool_calls,
            'denied_tool_calls', v_denied,
            'timeline_total', v_timeline_total,
            'timeline_offset', v_offset,
            'timeline_limit', v_limit,
            'has_more_timeline', v_has_more
        );

        v_attempts := v_attempts || jsonb_build_array(v_att_obj);
        v_top_spans := v_spans;
        v_top_tcs := v_tool_calls;
    END LOOP;

    RETURN jsonb_build_object(
        'found', TRUE,
        'job_id', v_job.job_id,
        'trace_id', v_trace_id,
        'task_type', v_job.task_type,
        'status', v_job.status,
        'tenant_ref', v_tenant_ref,
        'current_attempt', v_job.attempt,
        'created_at', v_job.created_at,
        'started_at', COALESCE(
            (SELECT MIN(ja.started_at) FROM core.job_attempts ja
             WHERE ja.tenant_id = v_job.tenant_id AND ja.job_id = v_job.job_id),
            v_job.started_at
        ),
        'completed_at', COALESCE(
            (SELECT MAX(ja.ended_at) FROM core.job_attempts ja
             WHERE ja.tenant_id = v_job.tenant_id AND ja.job_id = v_job.job_id AND ja.status IN ('completed', 'failed')),
            v_job.completed_at
        ),
        'has_missing_logs', v_any_missing,
        'legacy_data', v_legacy,
        'spans', v_top_spans,
        'tool_calls', v_top_tcs,
        'attempts', v_attempts
    );
END;
$$;

ALTER FUNCTION risk.list_console_jobs(TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TIMESTAMPTZ, TIMESTAMPTZ, TIMESTAMPTZ, TEXT, INT) OWNER TO migrator;
ALTER FUNCTION risk.get_console_job_trace(TEXT, TEXT, TEXT, INT, INT, INT) OWNER TO migrator;

REVOKE ALL ON FUNCTION risk.list_console_jobs(TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TIMESTAMPTZ, TIMESTAMPTZ, TIMESTAMPTZ, TEXT, INT) FROM PUBLIC, staff, merchant;
REVOKE ALL ON FUNCTION risk.get_console_job_trace(TEXT, TEXT, TEXT, INT, INT, INT) FROM PUBLIC, staff, merchant;

GRANT EXECUTE ON FUNCTION risk.list_console_jobs(TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TIMESTAMPTZ, TIMESTAMPTZ, TIMESTAMPTZ, TEXT, INT) TO console_api, migrator;
GRANT EXECUTE ON FUNCTION risk.get_console_job_trace(TEXT, TEXT, TEXT, INT, INT, INT) TO console_api, migrator;

-- ---------------------------------------------------------------------------
-- 7. Batch retention cleanup for operational trace metadata & trace read audit
--    NEVER touches core.tool_calls, core.findings, core.audit_events, or risk.access_log.
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION core.prune_trace_metadata(
    p_metadata_cutoff TIMESTAMPTZ,
    p_audit_cutoff TIMESTAMPTZ,
    p_batch_size INT DEFAULT 500
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, core, risk, pg_temp
AS $$
DECLARE
    v_batch INT := LEAST(GREATEST(COALESCE(p_batch_size, 500), 1), 10000);
    v_receipts INT := 0;
    v_spans INT := 0;
    v_tool_events INT := 0;
    v_attempts INT := 0;
    v_audit INT := 0;
BEGIN
    WITH del AS (
        SELECT ctid FROM core.job_trace_event_receipts
        WHERE received_at < p_metadata_cutoff
        LIMIT v_batch
    )
    DELETE FROM core.job_trace_event_receipts t USING del WHERE t.ctid = del.ctid;
    GET DIAGNOSTICS v_receipts = ROW_COUNT;

    WITH del AS (
        SELECT ctid FROM core.job_trace_spans
        WHERE created_at < p_metadata_cutoff
        LIMIT v_batch
    )
    DELETE FROM core.job_trace_spans t USING del WHERE t.ctid = del.ctid;
    GET DIAGNOSTICS v_spans = ROW_COUNT;

    WITH del AS (
        SELECT ctid FROM core.job_tool_events
        WHERE created_at < p_metadata_cutoff
        LIMIT v_batch
    )
    DELETE FROM core.job_tool_events t USING del WHERE t.ctid = del.ctid;
    GET DIAGNOSTICS v_tool_events = ROW_COUNT;

    WITH del AS (
        SELECT ctid FROM core.job_attempts
        WHERE status <> 'running'
          AND COALESCE(ended_at, updated_at) < p_metadata_cutoff
        LIMIT v_batch
    )
    DELETE FROM core.job_attempts t USING del WHERE t.ctid = del.ctid;
    GET DIAGNOSTICS v_attempts = ROW_COUNT;

    WITH del AS (
        SELECT ctid FROM risk.trace_access_log
        WHERE accessed_at < p_audit_cutoff
        LIMIT v_batch
    )
    DELETE FROM risk.trace_access_log t USING del WHERE t.ctid = del.ctid;
    GET DIAGNOSTICS v_audit = ROW_COUNT;

    RETURN jsonb_build_object(
        'receipts_deleted', v_receipts,
        'spans_deleted', v_spans,
        'tool_events_deleted', v_tool_events,
        'attempts_deleted', v_attempts,
        'trace_access_log_deleted', v_audit
    );
END;
$$;

ALTER FUNCTION core.prune_trace_metadata(TIMESTAMPTZ, TIMESTAMPTZ, INT) OWNER TO migrator;
REVOKE ALL ON FUNCTION core.prune_trace_metadata(TIMESTAMPTZ, TIMESTAMPTZ, INT) FROM PUBLIC, merchant, staff, console_api;
GRANT EXECUTE ON FUNCTION core.prune_trace_metadata(TIMESTAMPTZ, TIMESTAMPTZ, INT) TO worker, migrator;

-- ---------------------------------------------------------------------------
-- 8. Update core.truncate_for_demo_reset() to include all new Phase 2 A2 tables
-- ---------------------------------------------------------------------------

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
        core.job_trace_event_receipts,
        core.job_trace_spans,
        core.job_tool_events,
        core.job_attempts,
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
        risk.trace_access_log,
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
