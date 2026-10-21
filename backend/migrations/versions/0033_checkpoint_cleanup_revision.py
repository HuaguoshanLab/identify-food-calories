"""Persist checkpoint cleanup completion independently of retained conversation headers."""

from alembic import op
import sqlalchemy as sa

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade():
    # NULL means not yet cleaned; never guess completion from an empty event table.
    op.add_column("agent_threads", sa.Column("checkpoint_cleared_revision", sa.Integer(), nullable=True))


def downgrade():
    op.drop_column("agent_threads", "checkpoint_cleared_revision")
