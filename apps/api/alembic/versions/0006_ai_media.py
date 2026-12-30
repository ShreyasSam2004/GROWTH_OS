"""Pictures and videos made by AI, and the orders that wait for them."""
import sqlalchemy as sa

from alembic import op
from growthos.config import get_settings

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_media_assets_kind"), "media_assets", type_="check")
    op.create_check_constraint(op.f("ck_media_assets_kind"), "media_assets", "kind IN ('image', 'reel', 'photo', 'logo', 'source')")
    for name in ("ai", "simulated"):
        op.add_column("media_assets", sa.Column(name, sa.Boolean(), server_default=sa.text("false"), nullable=False))
    op.create_table(
        "media_jobs",
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("spec_hash", sa.Text(), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("shape", sa.Text(), nullable=False),
        sa.Column("seconds", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("ordered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("kind IN ('image', 'video')", name=op.f("ck_media_jobs_kind")),
        sa.CheckConstraint("status IN ('queued', 'making', 'done', 'failed')", name=op.f("ck_media_jobs_status")),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_media_jobs_org_id"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_media_jobs")),
        sa.UniqueConstraint("org_id", "spec_hash", name=op.f("uq_media_jobs_org_id_spec_hash")))
    op.create_index(op.f("ix_media_jobs_org_id"), "media_jobs", ["org_id"], unique=False)
    op.add_column("social_posts", sa.Column("media_job_id", sa.UUID(), nullable=True))
    op.create_foreign_key(op.f("fk_social_posts_media_job_id"), "social_posts", "media_jobs", ["media_job_id"], ["id"], ondelete="SET NULL")

    role = get_settings().db_app_role
    op.execute("ALTER TABLE media_jobs ENABLE ROW LEVEL SECURITY")
    op.execute(f"""CREATE POLICY tenant_isolation ON media_jobs TO "{role}"
        USING (org_id = current_org_id()) WITH CHECK (org_id = current_org_id())""")
    op.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON media_jobs TO "{role}"')
    op.execute("""DO $$ DECLARE r text; BEGIN
        FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                EXECUTE format('REVOKE ALL ON media_jobs FROM %I', r);
            END IF;
        END LOOP;
    END $$""")


def downgrade() -> None:
    op.drop_constraint(op.f("fk_social_posts_media_job_id"), "social_posts", type_="foreignkey")
    op.drop_column("social_posts", "media_job_id")
    op.drop_table("media_jobs")
    op.execute("DELETE FROM media_assets WHERE kind = 'source'")
    for name in ("simulated", "ai"):
        op.drop_column("media_assets", name)
    op.drop_constraint(op.f("ck_media_assets_kind"), "media_assets", type_="check")
    op.create_check_constraint(op.f("ck_media_assets_kind"), "media_assets", "kind IN ('image', 'reel', 'photo', 'logo')")
