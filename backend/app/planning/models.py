"""Minimal, owner-bound persisted inputs for deterministic diet planning."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, Numeric, String, UniqueConstraint, Uuid, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.auth.models import Base


class PlanningProfile(Base):
    """One active snapshot per user; preferences remain exclusively in the memory ledger."""

    __tablename__ = "planning_profiles"
    __table_args__ = (
        CheckConstraint("height_cm >= 100 AND height_cm <= 250", name="ck_planning_profiles_height_range"),
        CheckConstraint("weight_kg >= 20 AND weight_kg <= 350", name="ck_planning_profiles_weight_range"),
        CheckConstraint("age_years >= 1 AND age_years <= 130", name="ck_planning_profiles_age_range"),
        CheckConstraint("formula_variant IN ('mifflin_st_jeor_male', 'mifflin_st_jeor_female')", name="ck_planning_profiles_formula_variant"),
        CheckConstraint("activity_level IN ('sedentary', 'light', 'moderate', 'high', 'very_high')", name="ck_planning_profiles_activity_level"),
        CheckConstraint("goal IN ('maintain', 'loss', 'gain')", name="ck_planning_profiles_goal"),
        CheckConstraint("goal_speed IN ('maintain', 'gradual_loss', 'gradual_gain')", name="ck_planning_profiles_goal_speed"),
        UniqueConstraint("user_id", "id", name="uq_planning_profiles_user_id"),
        Index("uq_planning_profiles_active_user", "user_id", unique=True, postgresql_where=text("deleted_at IS NULL")),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    height_cm: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    weight_kg: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    age_years: Mapped[int] = mapped_column(Integer, nullable=False)
    formula_variant: Mapped[str] = mapped_column(String(48), nullable=False)
    activity_level: Mapped[str] = mapped_column(String(24), nullable=False)
    goal: Mapped[str] = mapped_column(String(16), nullable=False)
    goal_speed: Mapped[str] = mapped_column(String(24), nullable=False)
    target_policy_version: Mapped[str] = mapped_column(String(80), nullable=False)
    formula_version: Mapped[str] = mapped_column(String(80), nullable=False)
    # A completed-plan projection pins this value; every profile mutation revokes that fact.
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PlanningCompletionProjection(Base):
    """Auditable fact that one validated planning run may authorize dashboard targets."""

    __tablename__ = "planning_completion_projections"
    __table_args__ = (
        CheckConstraint("profile_revision >= 1", name="ck_planning_completion_projections_profile_revision"),
        CheckConstraint("target_version = btrim(target_version) AND target_version <> ''", name="ck_planning_completion_projections_target_version"),
        CheckConstraint(
            "energy_kcal_lower >= 0 AND energy_kcal_upper >= energy_kcal_lower "
            "AND carbohydrate_g_lower >= 0 AND carbohydrate_g_upper >= carbohydrate_g_lower "
            "AND protein_g_lower >= 0 AND protein_g_upper >= protein_g_lower "
            "AND fat_g_lower >= 0 AND fat_g_upper >= fat_g_lower",
            name="ck_planning_completion_projections_target_ranges",
        ),
        CheckConstraint(
            "(revoked_at IS NULL AND revocation_reason IS NULL) OR "
            "(revoked_at IS NOT NULL AND revocation_reason IN ('profile_revision_changed', 'profile_deleted'))",
            name="ck_planning_completion_projections_revocation",
        ),
        UniqueConstraint("user_id", "completed_run_id", name="uq_planning_completion_projections_user_run"),
        ForeignKeyConstraint(
            ["user_id", "profile_id"], ["planning_profiles.user_id", "planning_profiles.id"],
            name="fk_planning_completion_projections_profile", ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["user_id", "completed_thread_id"], ["agent_threads.user_id", "agent_threads.id"],
            name="fk_planning_completion_projections_thread", ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["user_id", "completed_thread_id", "completed_run_id"],
            ["agent_runs.user_id", "agent_runs.thread_id", "agent_runs.id"],
            name="fk_planning_completion_projections_run", ondelete="RESTRICT",
        ),
        Index(
            "ix_planning_completion_projections_user_active",
            "user_id",
            "completed_at",
            "id",
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    profile_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    completed_thread_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    completed_run_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    profile_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    target_version: Mapped[str] = mapped_column(String(80), nullable=False)
    energy_kcal_lower: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False)
    energy_kcal_upper: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False)
    carbohydrate_g_lower: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False)
    carbohydrate_g_upper: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False)
    protein_g_lower: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False)
    protein_g_upper: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False)
    fat_g_lower: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False)
    fat_g_upper: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revocation_reason: Mapped[str | None] = mapped_column(String(48))


class DietPlan(Base):
    """Durable day identity. Deleted identities remain only to reject stale Agent writes."""

    __tablename__ = "diet_plans"
    __table_args__ = (
        UniqueConstraint("user_id", "id", name="uq_diet_plans_user_id"),
        CheckConstraint("current_version >= 1", name="ck_diet_plans_version"),
        Index("uq_diet_plans_active_day", "user_id", "plan_date", unique=True, postgresql_where=text("deleted_at IS NULL")),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    plan_date: Mapped[date] = mapped_column(Date, nullable=False)
    time_zone: Mapped[str] = mapped_column(String(100), nullable=False)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DietPlanVersion(Base):
    """Immutable snapshots are independent of runtime retention and mutable recipe rows."""

    __tablename__ = "diet_plan_versions"
    __table_args__ = (
        ForeignKeyConstraint(["user_id", "plan_id"], ["diet_plans.user_id", "diet_plans.id"], ondelete="CASCADE"),
        UniqueConstraint("user_id", "source_run_id", name="uq_diet_plan_versions_run"),
        UniqueConstraint("plan_id", "version", name="uq_diet_plan_versions_number"),
        CheckConstraint("version >= 1", name="ck_diet_plan_versions_number"),
        Index("ix_diet_plan_versions_thread", "user_id", "source_thread_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    plan_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    # No FK to Agent: audit/checkpoint cleanup must never remove the user's saved plan.
    source_run_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    source_thread_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    report: Mapped[dict[str, object] | None] = mapped_column(JSONB(none_as_null=True))
    totals: Mapped[dict[str, object] | None] = mapped_column(JSONB(none_as_null=True))
    provenance: Mapped[dict[str, object] | None] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
