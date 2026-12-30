"""Facebook and Instagram: pictures, scheduled posts, audiences, ads and the changes made to them."""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op
from growthos.config import get_settings

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

TENANT_TABLES = ("media_assets", "social_posts", "ad_sets", "ads", "ad_metrics_daily", "ad_changes")


def upgrade() -> None:
    op.create_table('media_assets',
    sa.Column('kind', sa.Text(), nullable=False),
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('mime', sa.Text(), nullable=False),
    sa.Column('width', sa.Integer(), nullable=False),
    sa.Column('height', sa.Integer(), nullable=False),
    sa.Column('seconds', sa.Float(), nullable=False),
    sa.Column('data', sa.LargeBinary(), nullable=False),
    sa.Column('poster', sa.LargeBinary(), nullable=True),
    sa.Column('spec_hash', sa.Text(), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('org_id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('image', 'reel', 'photo', 'logo')", name=op.f('ck_media_assets_kind')),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], name=op.f('fk_media_assets_org_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_media_assets')),
    sa.UniqueConstraint('org_id', 'kind', 'spec_hash', name=op.f('uq_media_assets_org_id_kind_spec_hash'))
    )
    op.create_index(op.f('ix_media_assets_org_id'), 'media_assets', ['org_id'], unique=False)
    op.create_table('ad_changes',
    sa.Column('campaign_id', sa.UUID(), nullable=False),
    sa.Column('kind', sa.Text(), nullable=False),
    sa.Column('title', sa.Text(), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('evidence', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('org_id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['campaign_id'], ['campaigns.id'], name=op.f('fk_ad_changes_campaign_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], name=op.f('fk_ad_changes_org_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ad_changes'))
    )
    op.create_index(op.f('ix_ad_changes_org_id'), 'ad_changes', ['org_id'], unique=False)
    op.create_table('ad_sets',
    sa.Column('campaign_id', sa.UUID(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('audience', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('budget', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('status', sa.Text(), nullable=False),
    sa.Column('provider_ref', sa.Text(), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('org_id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('active', 'paused')", name=op.f('ck_ad_sets_status')),
    sa.CheckConstraint('budget >= 0', name=op.f('ck_ad_sets_budget_positive')),
    sa.ForeignKeyConstraint(['campaign_id'], ['campaigns.id'], name=op.f('fk_ad_sets_campaign_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], name=op.f('fk_ad_sets_org_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ad_sets'))
    )
    op.create_index(op.f('ix_ad_sets_org_id'), 'ad_sets', ['org_id'], unique=False)
    op.create_table('social_posts',
    sa.Column('campaign_id', sa.UUID(), nullable=False),
    sa.Column('platform', sa.Text(), nullable=False),
    sa.Column('format', sa.Text(), nullable=False),
    sa.Column('status', sa.Text(), nullable=False),
    sa.Column('caption', sa.Text(), nullable=False),
    sa.Column('hashtags', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
    sa.Column('design', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('alt_text', sa.Text(), nullable=False),
    sa.Column('media_id', sa.UUID(), nullable=True),
    sa.Column('scheduled_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('approved_hash', sa.Text(), nullable=False),
    sa.Column('stage', sa.Text(), nullable=False),
    sa.Column('container_ref', sa.Text(), nullable=False),
    sa.Column('next_check_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('provider_ref', sa.Text(), nullable=True),
    sa.Column('permalink', sa.Text(), nullable=False),
    sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('error', sa.Text(), nullable=False),
    sa.Column('metrics', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('metrics_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('simulated', sa.Boolean(), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('org_id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("format IN ('image', 'reel')", name=op.f('ck_social_posts_format')),
    sa.CheckConstraint("platform IN ('facebook', 'instagram')", name=op.f('ck_social_posts_platform')),
    sa.CheckConstraint("status IN ('draft', 'scheduled', 'publishing', 'published', 'failed', 'cancelled')", name=op.f('ck_social_posts_status')),
    sa.ForeignKeyConstraint(['campaign_id'], ['campaigns.id'], name=op.f('fk_social_posts_campaign_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['media_id'], ['media_assets.id'], name=op.f('fk_social_posts_media_id'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], name=op.f('fk_social_posts_org_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_social_posts'))
    )
    op.create_index('ix_social_posts_due', 'social_posts', ['org_id', 'status', 'scheduled_at'], unique=False)
    op.create_index(op.f('ix_social_posts_org_id'), 'social_posts', ['org_id'], unique=False)
    op.create_table('ads',
    sa.Column('campaign_id', sa.UUID(), nullable=False),
    sa.Column('ad_set_id', sa.UUID(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('creative', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('status', sa.Text(), nullable=False),
    sa.Column('provider_ref', sa.Text(), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('org_id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('active', 'paused')", name=op.f('ck_ads_status')),
    sa.ForeignKeyConstraint(['ad_set_id'], ['ad_sets.id'], name=op.f('fk_ads_ad_set_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['campaign_id'], ['campaigns.id'], name=op.f('fk_ads_campaign_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], name=op.f('fk_ads_org_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ads'))
    )
    op.create_index(op.f('ix_ads_org_id'), 'ads', ['org_id'], unique=False)
    op.create_table('ad_metrics_daily',
    sa.Column('ad_id', sa.UUID(), nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('impressions', sa.Integer(), nullable=False),
    sa.Column('reach', sa.Integer(), nullable=False),
    sa.Column('clicks', sa.Integer(), nullable=False),
    sa.Column('engagements', sa.Integer(), nullable=False),
    sa.Column('spend', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('org_id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['ad_id'], ['ads.id'], name=op.f('fk_ad_metrics_daily_ad_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], name=op.f('fk_ad_metrics_daily_org_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ad_metrics_daily')),
    sa.UniqueConstraint('ad_id', 'day', name=op.f('uq_ad_metrics_daily_ad_id_day'))
    )
    op.create_index(op.f('ix_ad_metrics_daily_org_id'), 'ad_metrics_daily', ['org_id'], unique=False)
    op.add_column('campaigns', sa.Column('optimised_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('leads', sa.Column('ad_id', sa.UUID(), nullable=True))
    op.create_foreign_key(op.f('fk_leads_ad_id'), 'leads', 'ads', ['ad_id'], ['id'], ondelete='SET NULL')
    op.add_column('metrics_daily', sa.Column('reach', sa.Integer(), server_default='0', nullable=False))
    op.add_column('metrics_daily', sa.Column('engagements', sa.Integer(), server_default='0', nullable=False))
    role = get_settings().db_app_role
    for t in TENANT_TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"""CREATE POLICY tenant_isolation ON {t} TO "{role}"
            USING (org_id = current_org_id()) WITH CHECK (org_id = current_org_id())""")
        op.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO "{role}"')
    # Supabase exposes `public` through its Data API. These tables are not meant to be reached that way.
    op.execute("""DO $$ DECLARE r text; t text; BEGIN
        FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                FOREACH t IN ARRAY ARRAY['media_assets', 'social_posts', 'ad_sets', 'ads', 'ad_metrics_daily', 'ad_changes'] LOOP
                    EXECUTE format('REVOKE ALL ON %I FROM %I', t, r);
                END LOOP;
            END IF;
        END LOOP; END $$""")



def downgrade() -> None:
    op.drop_column('metrics_daily', 'engagements')
    op.drop_column('metrics_daily', 'reach')
    op.drop_constraint(op.f('fk_leads_ad_id'), 'leads', type_='foreignkey')
    op.drop_column('leads', 'ad_id')
    op.drop_column('campaigns', 'optimised_at')
    op.drop_index(op.f('ix_ad_metrics_daily_org_id'), table_name='ad_metrics_daily')
    op.drop_table('ad_metrics_daily')
    op.drop_index(op.f('ix_ads_org_id'), table_name='ads')
    op.drop_table('ads')
    op.drop_index(op.f('ix_social_posts_org_id'), table_name='social_posts')
    op.drop_index('ix_social_posts_due', table_name='social_posts')
    op.drop_table('social_posts')
    op.drop_index(op.f('ix_ad_sets_org_id'), table_name='ad_sets')
    op.drop_table('ad_sets')
    op.drop_index(op.f('ix_ad_changes_org_id'), table_name='ad_changes')
    op.drop_table('ad_changes')
    op.drop_index(op.f('ix_media_assets_org_id'), table_name='media_assets')
    op.drop_table('media_assets')
