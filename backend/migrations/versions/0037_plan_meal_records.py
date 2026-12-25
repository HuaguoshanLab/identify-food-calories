"""Keep explicitly confirmed plan meals independent of agent run retention."""

from alembic import op
import sqlalchemy as sa

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None

_RUN_COLUMNS = ("source_run_id", "agent_thread_id", "agent_run_id")


def upgrade() -> None:
    op.add_column("meal_records", sa.Column("source_plan_id", sa.Uuid()))
    op.add_column("meal_records", sa.Column("source_plan_version", sa.Integer()))
    op.add_column("meal_records", sa.Column("source_plan_slot", sa.String(16)))
    for column in _RUN_COLUMNS:
        op.alter_column("meal_records", column, nullable=True)
    op.create_foreign_key(
        "fk_meal_records_owned_plan",
        "meal_records",
        "diet_plans",
        ["user_id", "source_plan_id"],
        ["user_id", "id"],
    )
    op.create_check_constraint(
        "ck_meal_records_snapshot_source",
        "meal_records",
        "(source_plan_id IS NULL AND source_plan_version IS NULL AND source_plan_slot IS NULL "
        "AND source_run_id IS NOT NULL AND agent_thread_id IS NOT NULL AND agent_run_id IS NOT NULL) "
        "OR (source_plan_id IS NOT NULL AND source_plan_version IS NOT NULL AND source_plan_version > 0 "
        "AND source_plan_slot IS NOT NULL AND source_plan_slot IN ('breakfast','lunch','dinner','snack') "
        "AND source_run_id IS NULL AND agent_thread_id IS NULL AND agent_run_id IS NULL)",
    )
    op.create_index(
        "uq_meal_records_active_plan_slot",
        "meal_records",
        ["user_id", "source_plan_id", "source_plan_slot"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL AND source_plan_id IS NOT NULL"),
    )


def downgrade() -> None:
    if op.get_bind().scalar(
        sa.text(
            "SELECT EXISTS(SELECT 1 FROM meal_records WHERE source_plan_id IS NOT NULL)"
        )
    ):
        raise RuntimeError(
            "Plan records exist. Restore the pre-migration backup to downgrade safely."
        )
    op.drop_index("uq_meal_records_active_plan_slot", table_name="meal_records")
    op.drop_constraint("ck_meal_records_snapshot_source", "meal_records", type_="check")
    op.drop_constraint("fk_meal_records_owned_plan", "meal_records", type_="foreignkey")
    for column in _RUN_COLUMNS:
        op.alter_column("meal_records", column, nullable=False)
    for column in ("source_plan_slot", "source_plan_version", "source_plan_id"):
        op.drop_column("meal_records", column)
