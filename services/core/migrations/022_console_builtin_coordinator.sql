-- T17b: read-only catalog entry for the built-in coordinator; no changes to agent sessions.
CREATE OR REPLACE FUNCTION control.console_bots(p_staff TEXT)
RETURNS TABLE (bot_id TEXT, name TEXT, enabled BOOLEAN, archived BOOLEAN, active_version INT, tenant_bot_count BIGINT)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, core, control, pg_temp
AS $$
SELECT b.bot_id, v.manifest->>'name', b.enabled, b.archived, b.active_version,
 NULL::BIGINT -- No persisted tenant-template relationship; do not infer it.
FROM control.bot_definitions b LEFT JOIN control.bot_versions v
 ON v.bot_id=b.bot_id AND v.tenant_id=b.tenant_id AND v.version=b.active_version
WHERE b.scope='system'
 AND EXISTS (SELECT 1 FROM control.staff_roles WHERE staff_id=p_staff AND role='platform_admin')
UNION ALL
SELECT 'chief-accountant', 'Kế toán trưởng', TRUE, FALSE, NULL::INT, NULL::BIGINT
FROM control.model_configs c
WHERE c.purpose='brief'
 AND EXISTS (SELECT 1 FROM control.staff_roles WHERE staff_id=p_staff AND role='platform_admin')
 AND NOT EXISTS (SELECT 1 FROM control.bot_definitions WHERE bot_id='chief-accountant' AND scope='system')
ORDER BY bot_id
$$;
ALTER FUNCTION control.console_bots(TEXT) OWNER TO migrator;
REVOKE ALL ON FUNCTION control.console_bots(TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION control.console_bots(TEXT) TO console_api;

CREATE OR REPLACE FUNCTION control.console_bot_metrics(p_staff TEXT, p_bot TEXT, p_from TIMESTAMPTZ, p_to TIMESTAMPTZ)
RETURNS TABLE (jobs BIGINT, green BIGINT, yellow BIGINT, red BIGINT)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, core, control, pg_temp
AS $$
SELECT count(DISTINCT f.job_id), count(*) FILTER (WHERE f.severity='green'),
 count(*) FILTER (WHERE f.severity='yellow'), count(*) FILTER (WHERE f.severity='red')
FROM core.findings f JOIN core.jobs j ON j.job_id=f.job_id AND j.tenant_id=f.tenant_id AND j.attempt=f.attempt
WHERE f.bot_id=p_bot AND NOT f.superseded AND f.created_at BETWEEN p_from AND p_to
 AND EXISTS (SELECT 1 FROM control.staff_roles WHERE staff_id=p_staff AND role='platform_admin')
HAVING (EXISTS (SELECT 1 FROM control.bot_definitions WHERE bot_id=p_bot AND scope='system')
 OR (p_bot='chief-accountant' AND EXISTS (SELECT 1 FROM control.model_configs WHERE purpose='brief')))
 AND EXISTS (SELECT 1 FROM control.staff_roles WHERE staff_id=p_staff AND role='platform_admin')
$$;
ALTER FUNCTION control.console_bot_metrics(TEXT, TEXT, TIMESTAMPTZ, TIMESTAMPTZ) OWNER TO migrator;
REVOKE ALL ON FUNCTION control.console_bot_metrics(TEXT, TEXT, TIMESTAMPTZ, TIMESTAMPTZ) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION control.console_bot_metrics(TEXT, TEXT, TIMESTAMPTZ, TIMESTAMPTZ) TO console_api;
