from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import event

from app.admin.repository import SqlAlchemyAdminRepository
from app.admin.schemas import CatalogLifecycleCommand
from app.admin.service import AdminService
from app.nutrition.repository import ADMIN_PUBLICATION_VERSION, SqlAlchemyNutritionRepository
from app.nutrition.schemas import NutritionCalculationInput
from app.nutrition.service import NutritionService
from app.nutrition.snapshot import NutritionScanSnapshot
from tests.integration.test_catalog_publish_eligibility import _actor, _draft_command


def test_repeated_portions_use_one_batch_and_disqualification_is_seen(db_session):
    now = datetime.now(UTC)
    actor = _actor(now)
    db_session.add(actor)
    db_session.flush()
    admin = AdminService(repository=SqlAlchemyAdminRepository(db_session), now=lambda: now,
                         commit=db_session.commit, rollback=db_session.rollback)
    command = CatalogLifecycleCommand(reason="review complete", confirm=True)
    publications = []
    for index in range(3):
        draft = admin.create_catalog_draft(actor_user_id=actor.id, command=_draft_command(), command_key=f"batch-create-{index}")
        admin.review_catalog_draft(actor_user_id=actor.id, draft_id=draft.id, expected_revision=1,
                                  command=command, command_key=f"batch-review-{index}")
        publications.append(admin.publish_catalog_draft(actor_user_id=actor.id, draft_id=draft.id,
            expected_revision=1, command=command, command_key=f"batch-publish-{index}"))
    queries = []
    connection = db_session.connection()

    def record(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().startswith("SELECT"):
            queries.append(statement)

    event.listen(connection, "before_cursor_execute", record)
    try:
        snapshot = NutritionScanSnapshot(SqlAlchemyNutritionRepository(db_session))
        nutrition = NutritionService(repository=snapshot)
        snapshot.prefetch(tuple((item.id, ADMIN_PUBLICATION_VERSION) for item in publications))
        for item in publications:
            for grams in (Decimal(100), Decimal(150)):
                result = nutrition.calculate_nutrition(NutritionCalculationInput(
                    food_id=item.id, catalog_version=ADMIN_PUBLICATION_VERSION, grams=grams))
                assert result.nutrients.energy_kcal == Decimal(389) * grams / 100
        assert len(queries) == 1
        assert snapshot.is_current()
        assert len(queries) == 2
    finally:
        event.remove(connection, "before_cursor_execute", record)
    admin.disqualify_catalog_publication(actor_user_id=actor.id, publication_id=publications[0].id,
        command=CatalogLifecycleCommand(reason="authorization revoked", confirm=True), command_key="batch-disqualify")
    assert not snapshot.is_current()
