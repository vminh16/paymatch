-- Membership only. Job subjects and the agent session payload remain unchanged.
-- Keeping batches on their private conversation also preserves demo-reset lifecycle.
ALTER TABLE core.conversations ADD COLUMN analysis_batches JSONB NOT NULL DEFAULT '[]'::jsonb
    CHECK (jsonb_typeof(analysis_batches) = 'array');
-- The merchant role updates columns one by one (013); the batch list needs its own grant.
GRANT UPDATE (analysis_batches) ON core.conversations TO merchant;
