-- Internal tenant setting: collection is unconditional, investigation may wait for a user command.
-- Kept on tenants so existing RLS, grants and demo truncate apply without a new table.
ALTER TABLE core.tenants ADD COLUMN auto_investigate BOOLEAN NOT NULL DEFAULT TRUE;
-- Living demo restores historical bulk approvals using the same narrow seeder role.
GRANT SELECT, INSERT ON core.approval_batches TO demo_reset;
