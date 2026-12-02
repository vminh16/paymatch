-- 025_bot_memories.sql
-- Phase 2 E1: Tenant-scoped long-term bot memory store, immutable revision history, and approval proposals.
-- Reserved at migration 025 so parallel tracks A2/B2/C/D keep 021..024 without renumbering.
--
-- Demo reset integration note (A2 reconciliation):
--   Every table below has `tenant_id REFERENCES core.tenants(tenant_id)` and is owned by `migrator`.
--   Therefore existing `core.truncate_for_demo_reset()` (017_console_c3.sql) and any A2 update that
--   truncates `core.tenants ... RESTART IDENTITY CASCADE` automatically clears these three tables
--   and restarts their identity sequences. We intentionally do NOT redefine `core.truncate_for_demo_reset()`
--   here so applying 025 after A2's migrations never overwrites A2's trace table list.
--   After A2 merges, explicitly append `core.bot_memory_revisions, core.memory_proposals, core.bot_memories`
--   to the reconciled `core.truncate_for_demo_reset()` definition.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uq_findings_tenant_finding') THEN
        ALTER TABLE core.findings ADD CONSTRAINT uq_findings_tenant_finding UNIQUE (tenant_id, finding_id);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uq_users_tenant_user') THEN
        ALTER TABLE core.users ADD CONSTRAINT uq_users_tenant_user UNIQUE (tenant_id, user_id);
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS core.bot_memories (
    memory_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES core.tenants(tenant_id),
    bot_id TEXT NOT NULL CHECK (char_length(btrim(bot_id)) BETWEEN 1 AND 64),
    subject_type TEXT NOT NULL CHECK (subject_type IN ('vendor', 'store')),
    subject_id TEXT NOT NULL,
    vendor_id TEXT NULL,
    store_id TEXT NULL,
    content TEXT NOT NULL CHECK (char_length(btrim(content)) >= 1),
    content_hash TEXT NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    provenance TEXT NOT NULL CHECK (provenance IN ('trusted', 'untrusted')),
    source_kind TEXT NOT NULL CHECK (source_kind IN ('merchant_note', 'merchant_proposal', 'finding_proposal')),
    source_finding_id TEXT NULL,
    source_proposal_id TEXT NULL,
    source_evidence_refs JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(source_evidence_refs) = 'array'),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'superseded', 'revoked')),
    version INT NOT NULL DEFAULT 1 CHECK (version >= 1),
    supersedes_memory_id TEXT NULL,
    superseded_by_memory_id TEXT NULL,
    created_by TEXT NOT NULL,
    approved_by TEXT NOT NULL,
    approved_at TIMESTAMPTZ NOT NULL,
    updated_by TEXT NOT NULL,
    revoked_by TEXT NULL,
    revoked_at TIMESTAMPTZ NULL,
    revoke_reason TEXT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- Deterministic pagination order even when the demo clock repeats timestamps.
    seq BIGINT GENERATED ALWAYS AS IDENTITY,
    CONSTRAINT uq_bot_memories_tenant_memory UNIQUE (tenant_id, memory_id),
    CONSTRAINT chk_bot_memories_subject_match CHECK (
        (subject_type = 'vendor' AND vendor_id = subject_id AND store_id IS NULL)
        OR (subject_type = 'store' AND store_id = subject_id AND vendor_id IS NULL)
    ),
    CONSTRAINT chk_bot_memories_revoke_consistency CHECK (
        (status = 'revoked' AND revoked_by IS NOT NULL AND revoked_at IS NOT NULL)
        OR (status <> 'revoked' AND revoked_by IS NULL AND revoked_at IS NULL)
    ),
    CONSTRAINT chk_bot_memories_no_self_supersede CHECK (
        (supersedes_memory_id IS NULL OR supersedes_memory_id <> memory_id)
        AND (superseded_by_memory_id IS NULL OR superseded_by_memory_id <> memory_id)
    ),
    CONSTRAINT fk_bot_memories_tenant_vendor FOREIGN KEY (tenant_id, vendor_id)
        REFERENCES core.vendors(tenant_id, vendor_id),
    CONSTRAINT fk_bot_memories_tenant_store FOREIGN KEY (tenant_id, store_id)
        REFERENCES core.stores(tenant_id, store_id),
    CONSTRAINT fk_bot_memories_tenant_finding FOREIGN KEY (tenant_id, source_finding_id)
        REFERENCES core.findings(tenant_id, finding_id),
    CONSTRAINT fk_bot_memories_tenant_approver FOREIGN KEY (tenant_id, approved_by)
        REFERENCES core.users(tenant_id, user_id),
    CONSTRAINT fk_bot_memories_tenant_updater FOREIGN KEY (tenant_id, updated_by)
        REFERENCES core.users(tenant_id, user_id),
    CONSTRAINT fk_bot_memories_tenant_revoker FOREIGN KEY (tenant_id, revoked_by)
        REFERENCES core.users(tenant_id, user_id),
    CONSTRAINT fk_bot_memories_supersedes FOREIGN KEY (tenant_id, supersedes_memory_id)
        REFERENCES core.bot_memories(tenant_id, memory_id),
    CONSTRAINT fk_bot_memories_superseded_by FOREIGN KEY (tenant_id, superseded_by_memory_id)
        REFERENCES core.bot_memories(tenant_id, memory_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_bot_memories_source_proposal
    ON core.bot_memories(tenant_id, source_proposal_id)
    WHERE source_proposal_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_bot_memories_tenant_bot_seq
    ON core.bot_memories(tenant_id, bot_id, seq DESC);
CREATE INDEX IF NOT EXISTS idx_bot_memories_lookup
    ON core.bot_memories(tenant_id, bot_id, subject_type, subject_id, status, expires_at DESC);
CREATE INDEX IF NOT EXISTS idx_bot_memories_active_hash
    ON core.bot_memories(tenant_id, bot_id, subject_type, subject_id, content_hash)
    WHERE status = 'active';

CREATE TABLE IF NOT EXISTS core.bot_memory_revisions (
    revision_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES core.tenants(tenant_id),
    memory_id TEXT NOT NULL,
    version INT NOT NULL CHECK (version >= 1),
    action TEXT NOT NULL CHECK (action IN ('created', 'edited', 'superseded', 'revoked')),
    content TEXT NOT NULL,
    content_hash TEXT NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    expires_at TIMESTAMPTZ NOT NULL,
    actor_id TEXT NOT NULL,
    note TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_bot_memory_revisions_ver UNIQUE (tenant_id, memory_id, version),
    CONSTRAINT fk_bot_memory_revisions_memory FOREIGN KEY (tenant_id, memory_id)
        REFERENCES core.bot_memories(tenant_id, memory_id),
    CONSTRAINT fk_bot_memory_revisions_actor FOREIGN KEY (tenant_id, actor_id)
        REFERENCES core.users(tenant_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_bot_memory_revisions_lookup
    ON core.bot_memory_revisions(tenant_id, memory_id, version DESC);

CREATE TABLE IF NOT EXISTS core.memory_proposals (
    proposal_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES core.tenants(tenant_id),
    bot_id TEXT NOT NULL CHECK (char_length(btrim(bot_id)) BETWEEN 1 AND 64),
    subject_type TEXT NOT NULL CHECK (subject_type IN ('vendor', 'store')),
    subject_id TEXT NOT NULL,
    vendor_id TEXT NULL,
    store_id TEXT NULL,
    content TEXT NOT NULL CHECK (char_length(btrim(content)) >= 1),
    content_hash TEXT NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    provenance TEXT NOT NULL CHECK (provenance IN ('trusted', 'untrusted')),
    source_kind TEXT NOT NULL CHECK (source_kind IN ('merchant_proposal', 'finding_proposal')),
    source_finding_id TEXT NULL,
    source_job_id TEXT NULL,
    source_attempt INT NULL CHECK (source_attempt IS NULL OR source_attempt >= 1),
    source_evidence_refs JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(source_evidence_refs) = 'array'),
    supersedes_memory_id TEXT NULL,
    proposed_ttl_days INT NULL CHECK (proposed_ttl_days IS NULL OR proposed_ttl_days >= 1),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected', 'expired')),
    version INT NOT NULL DEFAULT 1 CHECK (version >= 1),
    proposed_by_type TEXT NOT NULL CHECK (proposed_by_type IN ('user', 'bot')),
    proposed_by_id TEXT NOT NULL,
    reviewed_by TEXT NULL,
    reviewed_at TIMESTAMPTZ NULL,
    decision_note TEXT NULL,
    approved_memory_id TEXT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    seq BIGINT GENERATED ALWAYS AS IDENTITY,
    CONSTRAINT uq_memory_proposals_tenant_proposal UNIQUE (tenant_id, proposal_id),
    CONSTRAINT chk_memory_proposals_subject_match CHECK (
        (subject_type = 'vendor' AND vendor_id = subject_id AND store_id IS NULL)
        OR (subject_type = 'store' AND store_id = subject_id AND vendor_id IS NULL)
    ),
    CONSTRAINT chk_memory_proposals_decision_consistency CHECK (
        (status = 'approved' AND approved_memory_id IS NOT NULL AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)
        OR (status = 'rejected' AND approved_memory_id IS NULL AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)
        OR (status IN ('pending', 'expired') AND approved_memory_id IS NULL)
    ),
    CONSTRAINT fk_memory_proposals_tenant_vendor FOREIGN KEY (tenant_id, vendor_id)
        REFERENCES core.vendors(tenant_id, vendor_id),
    CONSTRAINT fk_memory_proposals_tenant_store FOREIGN KEY (tenant_id, store_id)
        REFERENCES core.stores(tenant_id, store_id),
    CONSTRAINT fk_memory_proposals_tenant_finding FOREIGN KEY (tenant_id, source_finding_id)
        REFERENCES core.findings(tenant_id, finding_id),
    CONSTRAINT fk_memory_proposals_tenant_job FOREIGN KEY (tenant_id, source_job_id)
        REFERENCES core.jobs(tenant_id, job_id),
    CONSTRAINT fk_memory_proposals_tenant_reviewer FOREIGN KEY (tenant_id, reviewed_by)
        REFERENCES core.users(tenant_id, user_id),
    CONSTRAINT fk_memory_proposals_supersedes FOREIGN KEY (tenant_id, supersedes_memory_id)
        REFERENCES core.bot_memories(tenant_id, memory_id),
    CONSTRAINT fk_memory_proposals_approved_memory FOREIGN KEY (tenant_id, approved_memory_id)
        REFERENCES core.bot_memories(tenant_id, memory_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_memory_proposals_pending_dedup
    ON core.memory_proposals(tenant_id, bot_id, subject_type, subject_id, content_hash)
    WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS idx_memory_proposals_tenant_bot_seq
    ON core.memory_proposals(tenant_id, bot_id, seq DESC);
CREATE INDEX IF NOT EXISTS idx_memory_proposals_lookup
    ON core.memory_proposals(tenant_id, bot_id, status, expires_at DESC);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_bot_memories_source_proposal') THEN
        ALTER TABLE core.bot_memories
            ADD CONSTRAINT fk_bot_memories_source_proposal
            FOREIGN KEY (tenant_id, source_proposal_id)
            REFERENCES core.memory_proposals(tenant_id, proposal_id)
            DEFERRABLE INITIALLY DEFERRED;
    END IF;
END
$$;

-- Row-Level Security: strict tenant isolation for role `merchant`.
DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY['bot_memories', 'bot_memory_revisions', 'memory_proposals'] LOOP
        EXECUTE format('ALTER TABLE core.%I ENABLE ROW LEVEL SECURITY;', tbl);
        EXECUTE format('ALTER TABLE core.%I FORCE ROW LEVEL SECURITY;', tbl);
        EXECUTE format('DROP POLICY IF EXISTS merchant_tenant_isolation ON core.%I;', tbl);
        EXECUTE format(
            'CREATE POLICY merchant_tenant_isolation ON core.%I FOR ALL TO merchant '
            'USING (tenant_id = current_setting(''app.tenant_id'', true)) '
            'WITH CHECK (tenant_id = current_setting(''app.tenant_id'', true));',
            tbl
        );
        EXECUTE format('REVOKE ALL ON core.%I FROM PUBLIC;', tbl);
    END LOOP;
END
$$;

-- Least-privilege grants:
-- - `merchant` gets SELECT/INSERT and narrow column UPDATEs (no DELETE; revisions are append-only).
-- - `staff` and `gate` get NO access to memory tables.
-- - `migrator` owns all three tables so demo reset TRUNCATE ... CASCADE works cleanly.
GRANT SELECT, INSERT ON core.bot_memories, core.bot_memory_revisions, core.memory_proposals TO merchant;
GRANT UPDATE (
    content,
    content_hash,
    status,
    version,
    superseded_by_memory_id,
    updated_by,
    revoked_by,
    revoked_at,
    revoke_reason,
    expires_at,
    updated_at
) ON core.bot_memories TO merchant;
GRANT UPDATE (
    status,
    version,
    reviewed_by,
    reviewed_at,
    decision_note,
    approved_memory_id,
    updated_at
) ON core.memory_proposals TO merchant;

GRANT ALL ON core.bot_memories, core.bot_memory_revisions, core.memory_proposals TO migrator;
ALTER TABLE core.bot_memories OWNER TO migrator;
ALTER TABLE core.bot_memory_revisions OWNER TO migrator;
ALTER TABLE core.memory_proposals OWNER TO migrator;
