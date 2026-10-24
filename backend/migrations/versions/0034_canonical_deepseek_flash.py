"""Allow the canonical Flash model while preserving immutable legacy policies.

Revision ID: 0034
Revises: 0033
"""

from alembic import op
import sqlalchemy as sa

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_agent_runtime_config_model", "agent_runtime_config_versions", type_="check"
    )
    op.create_check_constraint(
        "ck_agent_runtime_config_model",
        "agent_runtime_config_versions",
        "model_alias IN ('deepseek-v4-flash', 'deepseek-flash')",
    )


def downgrade() -> None:
    # Historical snapshots must never be rewritten or deleted to make a downgrade succeed.
    if (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT EXISTS (SELECT 1 FROM agent_runtime_config_versions WHERE model_alias = 'deepseek-flash')"
            )
        )
        .scalar()
    ):
        # A prior schema can retain the wider identity constraint. Its provider
        # still rejects unsupported calls; deleting immutable policies is not a rollback.
        return
    op.drop_constraint(
        "ck_agent_runtime_config_model", "agent_runtime_config_versions", type_="check"
    )
    op.create_check_constraint(
        "ck_agent_runtime_config_model",
        "agent_runtime_config_versions",
        "model_alias IN ('deepseek-v4-flash')",
    )
