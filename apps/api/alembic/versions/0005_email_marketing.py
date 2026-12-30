"""Email marketing: runs and schedules that prepare one email campaign, and standing permission to send it."""
import sqlalchemy as sa

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("agent_runs", "agent_schedules"):
        op.add_column(table, sa.Column("kind", sa.Text(), server_default="growth", nullable=False))
        op.create_check_constraint(op.f(f"ck_{table}_kind"), table, "kind IN ('growth', 'email')")
    op.add_column("agent_schedules", sa.Column("auto_send", sa.Boolean(), server_default="false", nullable=False))
    op.add_column("agent_schedules", sa.Column("max_emails", sa.Integer(), server_default="20", nullable=False))


def downgrade() -> None:
    op.drop_column("agent_schedules", "max_emails")
    op.drop_column("agent_schedules", "auto_send")
    for table in ("agent_schedules", "agent_runs"):
        op.drop_constraint(op.f(f"ck_{table}_kind"), table, type_="check")
        op.drop_column(table, "kind")
