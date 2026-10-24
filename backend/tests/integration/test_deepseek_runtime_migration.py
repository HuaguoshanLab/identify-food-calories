"""Real PostgreSQL keeps both historical and current model policy identities."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import text

from app.agent.models import AgentRuntimeConfigVersion
from app.auth.models import User


def test_schema_preserves_legacy_policy_and_accepts_canonical_model(db_session):
    now = datetime.now(UTC)
    actor = User(
        id=uuid.uuid4(),
        email=f"model-migration-{uuid.uuid4().hex}@example.test",
        password_hash="test-hash",
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    db_session.add(actor)
    db_session.flush()
    for i, alias in enumerate(["deepseek-v4-flash", "deepseek-flash"]):
        db_session.add(
            AgentRuntimeConfigVersion(
                id=uuid.uuid4(),
                version=10000 + i,
                provider="deepseek",
                model_alias=alias,
                enabled=False,
                single_call_cap_usd=Decimal("0.02"),
                period_cap_usd=Decimal("0.10"),
                input_usd_per_m=Decimal("0.30"),
                output_usd_per_m=Decimal("1.20"),
                reason="migration identity fixture",
                actor_user_id=actor.id,
                command_key=f"model-migration-{uuid.uuid4().hex}",
                created_at=now,
            )
        )
    db_session.flush()
    assert (
        db_session.execute(text("SELECT version_num FROM alembic_version")).scalar()
        == "0034"
    )
