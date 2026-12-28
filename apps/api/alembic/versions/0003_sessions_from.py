"""Let a password change end older sessions."""
import sqlalchemy as sa

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("sessions_from", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("users", "sessions_from")
