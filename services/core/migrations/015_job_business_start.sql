-- Business history uses the Clock port; lease eligibility and fencing still use DB time.
DROP FUNCTION core.claim_next_job(TEXT, TEXT[], INT, INT);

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
    v_locked_id TEXT;
BEGIN
    -- N6: Round-robin per-tenant window (top 3 per tenant) so a saturated tenant cannot starve others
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
        -- Serialize concurrent claims per tenant so max_concurrent cannot be exceeded (I4)
        PERFORM pg_advisory_xact_lock(hashtextextended('paymatch:claim:' || v_cand.tenant_id, 0));

        -- Sample clock_timestamp() AFTER any advisory-lock wait so the lease window is full-length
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

        SELECT j.job_id INTO v_locked_id
        FROM core.jobs j
        WHERE j.job_id = v_cand.job_id
          AND (
            j.status = 'queued'
            OR (j.status = 'running' AND j.lease_expires_at < v_now)
          )
        FOR UPDATE SKIP LOCKED;

        IF v_locked_id IS NULL THEN
            CONTINUE;
        END IF;

        RETURN QUERY
        UPDATE core.jobs j
        SET status = 'running',
            attempt = j.attempt + 1,
            worker_id = p_worker_id,
            lease_expires_at = v_lease_until,
            started_at = COALESCE(j.started_at, p_business_now),
            updated_at = v_now
        WHERE j.job_id = v_locked_id
        RETURNING j.job_id, j.task_type, j.tenant_id, j.attempt, j.lease_expires_at, j.subject;
        RETURN;
    END LOOP;
END;
$$;


ALTER FUNCTION core.claim_next_job(TEXT, TEXT[], INT, INT, TIMESTAMPTZ) OWNER TO migrator;
REVOKE ALL ON FUNCTION core.claim_next_job(TEXT, TEXT[], INT, INT, TIMESTAMPTZ) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core.claim_next_job(TEXT, TEXT[], INT, INT, TIMESTAMPTZ) TO internal_api;
