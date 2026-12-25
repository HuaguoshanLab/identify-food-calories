"""Pin a serving snapshot for future edits without rewriting historical records."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("meal_record_items", sa.Column("original_serving", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("meal_record_items", "original_serving")
