ALTER TABLE core.findings ADD COLUMN memory_proposals JSONB NOT NULL DEFAULT '[]'::jsonb
    CHECK (jsonb_typeof(memory_proposals) = 'array');
