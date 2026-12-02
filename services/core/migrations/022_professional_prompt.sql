-- A job attempt pins authored prompt content before runtime receives it.
ALTER TABLE core.job_attempts
    ADD COLUMN professional_prompt JSONB;

ALTER TABLE core.findings
    ADD COLUMN skills_used JSONB NOT NULL DEFAULT '[]'::jsonb;
