-- T17: allowlisted catalog and aggregate reads, never invoice contents.
-- Direct staff privileges and all existing RLS policies remain unchanged.
GRANT USAGE ON SCHEMA control TO console_api;

CREATE OR REPLACE FUNCTION control.console_tenants(p_staff TEXT, p_at TIMESTAMPTZ, p_id TEXT, p_limit INT)
RETURNS TABLE (tenant_id TEXT, name TEXT, created_at TIMESTAMPTZ, mandate_mode TEXT)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, core, control, pg_temp
AS $$
SELECT t.tenant_id, t.name, t.created_at,
       (SELECT m.mode FROM core.mandates m WHERE m.tenant_id = t.tenant_id ORDER BY version DESC LIMIT 1)
FROM core.tenants t
WHERE EXISTS (SELECT 1 FROM control.staff_roles WHERE staff_id = p_staff AND role IN ('platform_admin', 'risk_lead'))
  AND (p_at IS NULL OR (t.created_at, t.tenant_id) < (p_at, p_id))
ORDER BY t.created_at DESC, t.tenant_id DESC LIMIT p_limit
$$;
ALTER FUNCTION control.console_tenants(TEXT, TIMESTAMPTZ, TEXT, INT) OWNER TO migrator;
REVOKE ALL ON FUNCTION control.console_tenants(TEXT, TIMESTAMPTZ, TEXT, INT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION control.console_tenants(TEXT, TIMESTAMPTZ, TEXT, INT) TO console_api;

CREATE OR REPLACE FUNCTION control.console_stores(p_staff TEXT, p_tenant TEXT)
RETURNS TABLE (store_id TEXT, name TEXT, address TEXT)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, core, control, pg_temp
AS $$
SELECT s.store_id, s.name, s.address FROM core.tenants t
LEFT JOIN core.stores s ON s.tenant_id = t.tenant_id
WHERE t.tenant_id = p_tenant
  AND EXISTS (SELECT 1 FROM control.staff_roles WHERE staff_id = p_staff AND role IN ('platform_admin', 'risk_lead'))
ORDER BY s.name, s.store_id
$$;
ALTER FUNCTION control.console_stores(TEXT, TEXT) OWNER TO migrator;
REVOKE ALL ON FUNCTION control.console_stores(TEXT, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION control.console_stores(TEXT, TEXT) TO console_api;

CREATE OR REPLACE FUNCTION control.console_tool_grants(p_staff TEXT, p_tenant TEXT, p_tool TEXT, p_at TIMESTAMPTZ, p_id TEXT, p_limit INT)
RETURNS TABLE (grant_id TEXT, tenant_id TEXT, tenant_name TEXT, tool_id TEXT, enabled BOOLEAN, created_at TIMESTAMPTZ)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, core, control, pg_temp
AS $$
SELECT g.grant_id, g.tenant_id, t.name, g.tool_id, g.enabled, g.created_at
FROM control.tool_grants g JOIN core.tenants t ON t.tenant_id = g.tenant_id
WHERE EXISTS (SELECT 1 FROM control.staff_roles WHERE staff_id = p_staff AND role = 'platform_admin')
 AND (p_tenant IS NULL OR g.tenant_id = p_tenant) AND (p_tool IS NULL OR g.tool_id = p_tool)
 AND (p_at IS NULL OR (g.created_at, g.grant_id) < (p_at, p_id))
ORDER BY g.created_at DESC, g.grant_id DESC LIMIT p_limit
$$;
ALTER FUNCTION control.console_tool_grants(TEXT, TEXT, TEXT, TIMESTAMPTZ, TEXT, INT) OWNER TO migrator;
REVOKE ALL ON FUNCTION control.console_tool_grants(TEXT, TEXT, TEXT, TIMESTAMPTZ, TEXT, INT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION control.console_tool_grants(TEXT, TEXT, TEXT, TIMESTAMPTZ, TEXT, INT) TO console_api;

CREATE OR REPLACE FUNCTION control.console_tools(p_staff TEXT)
RETURNS TABLE (tool_id TEXT, description TEXT, input_schema JSONB, output_schema JSONB, default_provenance TEXT, scope TEXT, granted_tenant_count BIGINT)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, core, control, pg_temp
AS $$
SELECT t.tool_id, t.description, t.input_schema, t.output_schema, t.default_provenance, t.scope,
 (SELECT count(DISTINCT g.tenant_id) FROM control.tool_grants g WHERE g.tool_id=t.tool_id AND g.enabled)
FROM control.tools t
WHERE EXISTS (SELECT 1 FROM control.staff_roles WHERE staff_id=p_staff AND role='platform_admin')
ORDER BY t.tool_id
$$;
ALTER FUNCTION control.console_tools(TEXT) OWNER TO migrator;
REVOKE ALL ON FUNCTION control.console_tools(TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION control.console_tools(TEXT) TO console_api;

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
ORDER BY b.bot_id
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
HAVING EXISTS (SELECT 1 FROM control.bot_definitions WHERE bot_id=p_bot AND scope='system')
 AND EXISTS (SELECT 1 FROM control.staff_roles WHERE staff_id=p_staff AND role='platform_admin')
$$;
ALTER FUNCTION control.console_bot_metrics(TEXT, TEXT, TIMESTAMPTZ, TIMESTAMPTZ) OWNER TO migrator;
REVOKE ALL ON FUNCTION control.console_bot_metrics(TEXT, TEXT, TIMESTAMPTZ, TIMESTAMPTZ) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION control.console_bot_metrics(TEXT, TEXT, TIMESTAMPTZ, TIMESTAMPTZ) TO console_api;
