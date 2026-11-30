-- 014_manual_invoice_lines.sql
-- Manual entry replaces only the current invoice line set, after preserving the
-- previous invoice and lines in append-only audit_events in the same transaction.
-- GRANT is idempotent. Keep ENABLE/FORCE RLS and merchant_tenant_isolation (004).
GRANT DELETE ON core.invoice_lines TO merchant;
