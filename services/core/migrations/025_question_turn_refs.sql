ALTER TABLE core.conversation_messages
    ADD COLUMN turn_refs JSONB NOT NULL DEFAULT '[]'::jsonb
    CHECK (jsonb_typeof(turn_refs) = 'array');

GRANT UPDATE (turn_refs) ON core.conversation_messages TO merchant;
