"""Tenant isolation, appointment exclusion, and append-only audit log"""
from alembic import op

from growthos.config import get_settings

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TENANT_TABLES = """business_profiles knowledge leads lead_identities contacts evidence activities consents
suppressions market_areas property_assessments campaigns metrics_daily landing_pages referral_links experiments
recommendations conversations messages follow_ups appointments agent_runs agent_events tool_calls
agent_schedules approvals budget_months budget_entries usage_records integrations webhook_events
idempotency_keys audit_logs sim_events memberships""".split()


def upgrade() -> None:
    role = get_settings().db_app_role
    op.execute(f"""DO $$ BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN CREATE ROLE "{role}" NOLOGIN; END IF;
    END $$""")
    op.execute(f'GRANT "{role}" TO CURRENT_USER')
    op.execute(f'GRANT USAGE ON SCHEMA public TO "{role}"')
    op.execute("""CREATE FUNCTION current_org_id() RETURNS uuid LANGUAGE sql STABLE AS
        $$ SELECT nullif(current_setting('app.org_id', true), '')::uuid $$""")
    for t in TENANT_TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"""CREATE POLICY tenant_isolation ON {t} TO "{role}"
            USING (org_id = current_org_id()) WITH CHECK (org_id = current_org_id())""")
        op.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO "{role}"')
    op.execute("ALTER TABLE organizations ENABLE ROW LEVEL SECURITY")
    op.execute(f"""CREATE POLICY own_org ON organizations TO "{role}"
        USING (id = current_org_id()) WITH CHECK (id = current_org_id())""")
    op.execute(f'GRANT SELECT, UPDATE ON organizations TO "{role}"')
    # Tenant sessions may read colleagues' names but never password hashes.
    op.execute("ALTER TABLE users ENABLE ROW LEVEL SECURITY")
    op.execute(f"""CREATE POLICY colleagues ON users FOR SELECT TO "{role}"
        USING (EXISTS (SELECT 1 FROM memberships m WHERE m.user_id = users.id AND m.org_id = current_org_id()))""")
    op.execute(f'GRANT SELECT (id, email, name, created_at) ON users TO "{role}"')
    op.execute(f'REVOKE UPDATE, DELETE ON audit_logs FROM "{role}"')
    op.execute(f'GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO "{role}"')

    # Supabase exposes `public` through its Data API. Nothing here is meant to be reached that way.
    op.execute("""DO $$ DECLARE r text; BEGIN
        FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA public FROM %I', r);
            END IF;
        END LOOP; END $$""")

    op.execute("""ALTER TABLE appointments ADD CONSTRAINT appointments_no_overlap
        EXCLUDE USING gist (org_id WITH =, resource WITH =, tstzrange(starts_at, ends_at) WITH &&)
        WHERE (status = 'booked')""")
    op.execute("CREATE INDEX ix_knowledge_fts ON knowledge USING gin (to_tsvector('simple', title || ' ' || content))")
    op.execute("CREATE UNIQUE INDEX uq_approvals_open ON approvals (org_id, subject_type, subject_id, kind) "
               "WHERE status IN ('pending', 'approved', 'executing')")


def downgrade() -> None:
    op.execute("DROP INDEX uq_approvals_open")
    op.execute("DROP INDEX ix_knowledge_fts")
    op.execute("ALTER TABLE appointments DROP CONSTRAINT appointments_no_overlap")
    op.execute("DROP POLICY colleagues ON users")
    op.execute("ALTER TABLE users DISABLE ROW LEVEL SECURITY")
    op.execute("DROP POLICY own_org ON organizations")
    op.execute("ALTER TABLE organizations DISABLE ROW LEVEL SECURITY")
    for t in TENANT_TABLES:
        op.execute(f"DROP POLICY tenant_isolation ON {t}")
        op.execute(f"ALTER TABLE {t} DISABLE ROW LEVEL SECURITY")
    op.execute("DROP FUNCTION current_org_id()")
