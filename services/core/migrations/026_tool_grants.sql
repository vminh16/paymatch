ALTER TABLE control.tool_grants ADD COLUMN version INT NOT NULL DEFAULT 1 CHECK (version >= 1);
ALTER TABLE core.job_attempts ADD COLUMN tool_grant_versions JSONB
    CHECK (jsonb_typeof(tool_grant_versions) = 'object');

CREATE FUNCTION control.bump_tool_grant_version() RETURNS TRIGGER
LANGUAGE plpgsql SET search_path = pg_catalog
AS $$
BEGIN
    NEW.version := OLD.version + (NEW.enabled IS DISTINCT FROM OLD.enabled)::INT;
    RETURN NEW;
END
$$;
CREATE TRIGGER tool_grant_version BEFORE UPDATE ON control.tool_grants
FOR EACH ROW EXECUTE FUNCTION control.bump_tool_grant_version();

CREATE TABLE control.tool_grant_audit (
    seq BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    action TEXT NOT NULL CHECK (action IN ('tool_grant.created', 'tool_grant.revoked', 'bot.status_changed')),
    staff_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    tool_id TEXT NOT NULL,
    grant_id TEXT NOT NULL,
    previous_version INT,
    version INT NOT NULL,
    reason TEXT,
    bot_id TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE control.tool_grant_audit OWNER TO migrator;
REVOKE ALL ON control.tool_grant_audit FROM PUBLIC, merchant, staff, console_api;
CREATE INDEX tool_grant_audit_target_idx ON control.tool_grant_audit (tenant_id, tool_id, seq DESC);

CREATE POLICY console_tool_bot_outbox_insert ON core.outbox
FOR INSERT TO staff WITH CHECK (session_user = 'console_api' AND type = 'bot.status_changed' AND tenant_id IS NOT NULL);

CREATE FUNCTION control.check_tool_operator(p_staff TEXT, p_admin BOOLEAN) RETURNS VOID
LANGUAGE plpgsql STABLE SET search_path = pg_catalog
AS $$
BEGIN
    IF session_user <> 'console_api' OR NOT EXISTS (
        SELECT 1 FROM control.staff_roles r WHERE r.staff_id = p_staff
        AND (r.role = 'platform_admin' OR (NOT p_admin AND r.role = 'risk_lead'))
    ) THEN
        RAISE insufficient_privilege USING MESSAGE = 'Tool access role required';
    END IF;
END
$$;

CREATE FUNCTION control.required_tool_bots(p_tool TEXT) RETURNS TEXT[]
LANGUAGE sql STABLE SET search_path = pg_catalog
AS $$
    SELECT COALESCE(array_agg(d.bot_id ORDER BY d.bot_id), '{}'::TEXT[])
    FROM control.bot_definitions d JOIN control.bot_versions v
      ON (d.tenant_id, d.bot_id, d.active_version) = (v.tenant_id, v.bot_id, v.version)
    WHERE d.scope = 'system' AND d.enabled AND NOT d.archived AND v.status = 'active'
      AND p_tool = ANY(v.prefetch)
$$;

CREATE FUNCTION control.lock_tool_grant_version(p_tenant TEXT, p_tool TEXT) RETURNS INT
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog
AS $$
DECLARE grant_version INT;
BEGIN
    IF (session_user <> 'internal_api' AND NOT pg_has_role(session_user, 'migrator', 'MEMBER'))
        OR p_tenant IS DISTINCT FROM current_setting('app.tenant_id', true) THEN
        RAISE insufficient_privilege USING MESSAGE = 'Tenant grant lock denied';
    END IF;
    SELECT g.version INTO grant_version FROM control.tool_grants g
    WHERE g.tenant_id = p_tenant AND g.tool_id = p_tool AND g.enabled FOR SHARE;
    RETURN grant_version;
END
$$;

CREATE FUNCTION control.console_tool_tenants(p_staff TEXT, p_limit INT, p_offset INT)
RETURNS TABLE (tenant_id TEXT, name TEXT, created_at TIMESTAMPTZ, mandate_mode TEXT)
LANGUAGE plpgsql SECURITY DEFINER STABLE SET search_path = pg_catalog
AS $$
BEGIN
    PERFORM control.check_tool_operator(p_staff, FALSE);
    RETURN QUERY
    SELECT t.tenant_id, t.name, t.created_at, (
        SELECT m.mode FROM core.mandates m WHERE m.tenant_id = t.tenant_id ORDER BY m.version DESC LIMIT 1
    )
    FROM core.tenants t ORDER BY t.tenant_id LIMIT LEAST(p_limit, 201) OFFSET p_offset;
END
$$;

CREATE FUNCTION control.console_tool_catalog(p_staff TEXT)
RETURNS TABLE (tool_id TEXT, description TEXT, input_schema JSONB, output_schema JSONB,
               default_provenance TEXT, scope TEXT, granted_tenant_count BIGINT)
LANGUAGE plpgsql SECURITY DEFINER STABLE SET search_path = pg_catalog
AS $$
BEGIN
    PERFORM control.check_tool_operator(p_staff, TRUE);
    RETURN QUERY
    SELECT t.tool_id, t.description, t.input_schema, t.output_schema, t.default_provenance, t.scope,
           (SELECT count(*) FROM control.tool_grants g WHERE g.tool_id = t.tool_id AND g.enabled)
    FROM control.tools t ORDER BY t.tool_id;
END
$$;

CREATE FUNCTION control.console_tool_grants(p_staff TEXT, p_tenant TEXT, p_tool TEXT, p_limit INT, p_offset INT)
RETURNS TABLE (grant_id TEXT, tenant_id TEXT, tool_id TEXT, status TEXT, version INT,
               created_at TIMESTAMPTZ, required_bot_ids TEXT[])
LANGUAGE plpgsql SECURITY DEFINER STABLE SET search_path = pg_catalog
AS $$
BEGIN
    PERFORM control.check_tool_operator(p_staff, TRUE);
    RETURN QUERY
    SELECT g.grant_id, g.tenant_id, g.tool_id, CASE WHEN g.enabled THEN 'active' ELSE 'revoked' END,
           g.version, g.created_at, control.required_tool_bots(g.tool_id)
    FROM control.tool_grants g
    WHERE (p_tenant IS NULL OR g.tenant_id = p_tenant) AND (p_tool IS NULL OR g.tool_id = p_tool)
    ORDER BY g.tenant_id, g.tool_id LIMIT LEAST(p_limit, 201) OFFSET p_offset;
END
$$;

CREATE FUNCTION control.console_tool_grant_history(p_staff TEXT, p_tenant TEXT, p_tool TEXT, p_limit INT, p_offset INT)
RETURNS TABLE (action TEXT, staff_id TEXT, tenant_id TEXT, tool_id TEXT, grant_id TEXT,
               previous_version INT, version INT, reason TEXT, bot_id TEXT, created_at TIMESTAMPTZ)
LANGUAGE plpgsql SECURITY DEFINER STABLE SET search_path = pg_catalog
AS $$
BEGIN
    PERFORM control.check_tool_operator(p_staff, FALSE);
    RETURN QUERY
    SELECT a.action, a.staff_id, a.tenant_id, a.tool_id, a.grant_id, a.previous_version,
           a.version, a.reason, a.bot_id, a.created_at
    FROM control.tool_grant_audit a
    WHERE (p_tenant IS NULL OR a.tenant_id = p_tenant) AND (p_tool IS NULL OR a.tool_id = p_tool)
    ORDER BY a.seq DESC LIMIT LEAST(p_limit, 201) OFFSET p_offset;
END
$$;

CREATE FUNCTION control.console_set_tool_grant(p_staff TEXT, p_enable BOOLEAN, p_grant TEXT, p_tenant TEXT,
                                              p_tool TEXT, p_reason TEXT, p_confirm BOOLEAN)
RETURNS JSONB
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog
AS $$
DECLARE
    grant_row control.tool_grants%ROWTYPE;
    old_version INT;
    required_bots TEXT[];
    bots_disabled JSONB := '[]'::JSONB;
    created_rows INT;
BEGIN
    PERFORM control.check_tool_operator(p_staff, TRUE);
    IF p_enable THEN
        IF NOT EXISTS (SELECT 1 FROM core.tenants t WHERE t.tenant_id = p_tenant)
           OR NOT EXISTS (SELECT 1 FROM control.tools t WHERE t.tool_id = p_tool) THEN
            RETURN jsonb_build_object('error', 'NOT_FOUND');
        END IF;
        INSERT INTO control.tool_grants (grant_id, tenant_id, tool_id, enabled)
        VALUES (p_grant, p_tenant, p_tool, TRUE)
        ON CONFLICT (tenant_id, tool_id) DO NOTHING RETURNING * INTO grant_row;
        GET DIAGNOSTICS created_rows = ROW_COUNT;
        IF created_rows = 0 THEN
            SELECT g.* INTO grant_row FROM control.tool_grants g
            WHERE g.tenant_id = p_tenant AND g.tool_id = p_tool FOR UPDATE;
        END IF;
    ELSE
        SELECT g.* INTO grant_row FROM control.tool_grants g WHERE g.grant_id = p_grant FOR UPDATE;
        IF NOT FOUND THEN
            RETURN jsonb_build_object('error', 'NOT_FOUND');
        END IF;
        IF p_reason IS NULL OR length(trim(p_reason)) NOT BETWEEN 1 AND 512 THEN
            RETURN jsonb_build_object('error', 'VALIDATION_FAILED');
        END IF;
    END IF;

    required_bots := control.required_tool_bots(grant_row.tool_id);
    IF NOT p_enable AND grant_row.enabled AND cardinality(required_bots) > 0 AND p_confirm IS NOT TRUE THEN
        RETURN jsonb_build_object('error', 'INVALID_STATE', 'required_bot_ids', required_bots);
    END IF;
    IF grant_row.enabled IS DISTINCT FROM p_enable THEN
        old_version := grant_row.version;
        UPDATE control.tool_grants g SET enabled = p_enable
        WHERE g.grant_id = grant_row.grant_id RETURNING g.* INTO grant_row;
    END IF;

    IF old_version IS NOT NULL OR created_rows = 1 THEN
        INSERT INTO control.tool_grant_audit
            (action, staff_id, tenant_id, tool_id, grant_id, previous_version, version, reason)
        VALUES (CASE WHEN p_enable THEN 'tool_grant.created' ELSE 'tool_grant.revoked' END,
                p_staff, grant_row.tenant_id, grant_row.tool_id, grant_row.grant_id, old_version,
                grant_row.version, p_reason);
    END IF;

    IF NOT p_enable AND old_version IS NOT NULL THEN
        WITH disabled AS (
            UPDATE control.bot_definitions d SET enabled = FALSE, updated_at = clock_timestamp()
            FROM control.bot_versions v
            WHERE d.tenant_id = grant_row.tenant_id AND d.scope = 'tenant' AND d.enabled AND NOT d.archived
              AND (d.tenant_id, d.bot_id, d.active_version) = (v.tenant_id, v.bot_id, v.version)
              AND (v.manifest->'tools' ? grant_row.tool_id OR grant_row.tool_id = ANY(v.prefetch))
            RETURNING d.tenant_id, d.bot_id, d.active_version
        ), versions AS (
            UPDATE control.bot_versions v SET status = 'disabled' FROM disabled d
            WHERE (v.tenant_id, v.bot_id, v.version) = (d.tenant_id, d.bot_id, d.active_version)
            RETURNING v.bot_id, v.version
        ), audited AS (
            INSERT INTO control.tool_grant_audit
                (action, staff_id, tenant_id, tool_id, grant_id, previous_version, version, reason, bot_id)
            SELECT 'bot.status_changed', p_staff, grant_row.tenant_id, grant_row.tool_id, grant_row.grant_id,
                   old_version, grant_row.version, p_reason, v.bot_id FROM versions v
        )
        SELECT COALESCE(jsonb_agg(jsonb_build_object('bot_id', v.bot_id, 'version', v.version)), '[]'::JSONB)
        INTO bots_disabled FROM versions v;
    END IF;

    RETURN jsonb_build_object(
        'grant_id', grant_row.grant_id, 'tenant_id', grant_row.tenant_id, 'tool_id', grant_row.tool_id,
        'status', CASE WHEN grant_row.enabled THEN 'active' ELSE 'revoked' END,
        'version', grant_row.version, 'created_at', grant_row.created_at, 'required_bot_ids', required_bots,
        'disabled_bots', bots_disabled
    );
END
$$;

ALTER FUNCTION control.lock_tool_grant_version(TEXT, TEXT) OWNER TO migrator;
ALTER FUNCTION control.console_tool_tenants(TEXT, INT, INT) OWNER TO migrator;
ALTER FUNCTION control.console_tool_catalog(TEXT) OWNER TO migrator;
ALTER FUNCTION control.console_tool_grants(TEXT, TEXT, TEXT, INT, INT) OWNER TO migrator;
ALTER FUNCTION control.console_tool_grant_history(TEXT, TEXT, TEXT, INT, INT) OWNER TO migrator;
ALTER FUNCTION control.console_set_tool_grant(TEXT, BOOLEAN, TEXT, TEXT, TEXT, TEXT, BOOLEAN) OWNER TO migrator;

REVOKE ALL ON FUNCTION control.check_tool_operator(TEXT, BOOLEAN), control.required_tool_bots(TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION control.check_tool_operator(TEXT, BOOLEAN), control.required_tool_bots(TEXT) TO migrator;
REVOKE ALL ON FUNCTION control.lock_tool_grant_version(TEXT, TEXT),
    control.console_tool_tenants(TEXT, INT, INT), control.console_tool_catalog(TEXT),
    control.console_tool_grants(TEXT, TEXT, TEXT, INT, INT), control.console_tool_grant_history(TEXT, TEXT, TEXT, INT, INT),
    control.console_set_tool_grant(TEXT, BOOLEAN, TEXT, TEXT, TEXT, TEXT, BOOLEAN) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION control.lock_tool_grant_version(TEXT, TEXT) TO merchant;
GRANT USAGE ON SCHEMA control TO console_api;
GRANT EXECUTE ON FUNCTION control.console_tool_tenants(TEXT, INT, INT), control.console_tool_catalog(TEXT),
    control.console_tool_grants(TEXT, TEXT, TEXT, INT, INT), control.console_tool_grant_history(TEXT, TEXT, TEXT, INT, INT),
    control.console_set_tool_grant(TEXT, BOOLEAN, TEXT, TEXT, TEXT, TEXT, BOOLEAN) TO console_api;
