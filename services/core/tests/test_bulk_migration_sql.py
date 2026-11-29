"""SQL privilege/reset contract for the batch tables, without PostgreSQL."""
from pathlib import Path
import re


MIGRATIONS = Path(__file__).resolve().parents[1] / 'migrations'


def test_bulk_table_grants_cover_operations_without_service_wide_access():
    sql = (MIGRATIONS / '012_approval_batches.sql').read_text()
    grants = {}
    for privileges, tables, roles in re.findall(r'GRANT\s+(.+?)\s+ON\s+(.+?)\s+TO\s+(.+?);', sql, re.S):
        for table in tables.split(','):
            for role in roles.split(','):
                grants.setdefault((table.strip(), role.strip()), set()).update(
                    p.strip() for p in privileges.split(','))
    # SELECT FOR UPDATE needs UPDATE on at least one column, despite changing no values.
    assert grants[('core.approval_batch_previews', 'merchant')] == {
        'SELECT', 'INSERT', 'DELETE', 'UPDATE (preview_id)',
    }
    assert grants[('core.approval_batches', 'merchant')] == {'SELECT', 'INSERT'}
    for table in ('core.approval_batch_previews', 'core.approval_batches'):
        assert grants[(table, 'migrator')] == {'ALL'}
        assert {role for relation, role in grants if relation == table} == {'merchant', 'migrator'}


def test_demo_reset_and_seeder_explicitly_truncate_both_batch_tables():
    sql = (MIGRATIONS / '012_approval_batches.sql').read_text()
    assert 'CREATE OR REPLACE FUNCTION core.truncate_for_demo_reset()' in sql
    reset = sql.split('CREATE OR REPLACE FUNCTION core.truncate_for_demo_reset()', 1)[-1]
    seeder = (MIGRATIONS.parent / 'src/core/persistence/seeder.py').read_text()
    for table in ('core.approval_batch_previews', 'core.approval_batches'):
        assert table in reset.split('TRUNCATE TABLE', 1)[-1].split('RESTART IDENTITY', 1)[0]
        assert table in seeder.split('TRUNCATE TABLE', 1)[-1].split('RESTART IDENTITY', 1)[0]
    assert 'SECURITY DEFINER' in reset
    assert 'SET search_path = pg_catalog, core, control, risk, pg_temp' in reset
