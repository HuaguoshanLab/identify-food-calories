"""Admin recipes use cases; authorization and transaction ownership are shared."""

from __future__ import annotations

import uuid


import hashlib






from typing import Literal

from app.admin.models import (
    AdminAuditEvent,
)






from app.admin.catalog_csv import (
    MAX_EXPORT_ROWS,
)

from app.admin.recipe_csv import (
    RecipeCandidateCsvInvalid,
    parse_recipe_candidate_csv,
    write_recipe_candidate_csv,
)

from app.admin.recipe_classification import classify_recipe, PURPOSE_LABELS, ROLE_LABELS, TAG_LABELS

from app.admin.schemas import (
    RecipeClassificationCommand, RecipeClassificationPreviewCommand, RecipeClassificationPreview, RecipeClassificationEntry,
    RecipeCandidateBulkCommand,
    RecipeClassificationResponse,
    RecipeCandidateCsvPreview,
    RecipeCandidateImportCommand,
    RecipeCandidateImportResponse,
    RecipeCandidateListQuery,
    RecipeCandidateListResponse,
    RecipeCandidateResponse,
)

from app.auth.models import UserRole

from app.planning.models import ManagedRecipeCandidate


from app.admin.errors import (
    RecipeCandidateConflict,
)
from app.admin.service_base import AdminServiceBase

def _uuid_list(value: object) -> list[uuid.UUID]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise RecipeCandidateConflict("stored command result is malformed")
    return [uuid.UUID(item) for item in value]



class AdminRecipeService(AdminServiceBase):
    def list_recipe_candidates(
        self, *, actor_user_id: uuid.UUID, query: RecipeCandidateListQuery
    ) -> RecipeCandidateListResponse:
        self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        rows, total = self._repository.list_recipe_candidates(
            search=query.search,
            meal_slot=query.meal_slot,
            status=query.status,
            limit=query.page_size,
            offset=(query.page - 1) * query.page_size,
        )
        return RecipeCandidateListResponse(
            items=[self._recipe_candidate_response(row) for row in rows],
            total=total,
            page=query.page,
            page_size=query.page_size,
        )


    def preview_recipe_candidate_csv(
        self, *, actor_user_id: uuid.UUID, csv_text: str
    ) -> RecipeCandidateCsvPreview:
        self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        return parse_recipe_candidate_csv(csv_text)


    def recipe_candidate_csv_template(self, *, actor_user_id: uuid.UUID) -> bytes:
        self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        return write_recipe_candidate_csv([])


    def export_recipe_candidate_csv(
        self, *, actor_user_id: uuid.UUID, query: RecipeCandidateListQuery
    ) -> bytes:
        self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        rows, total = self._repository.list_recipe_candidates(
            search=query.search,
            meal_slot=query.meal_slot,
            status=query.status,
            limit=MAX_EXPORT_ROWS + 1,
            offset=0,
        )
        if total > MAX_EXPORT_ROWS or len(rows) > MAX_EXPORT_ROWS:
            raise RecipeCandidateCsvInvalid("每次最多导出 10000 条，请缩小筛选范围。")
        return write_recipe_candidate_csv(
            [self._recipe_candidate_response(row) for row in rows]
        )


    def import_recipe_candidates(
        self,
        *,
        actor_user_id: uuid.UUID,
        command: RecipeCandidateImportCommand,
        command_key: str,
    ) -> RecipeCandidateImportResponse:
        actor = self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        preview = parse_recipe_candidate_csv(command.csv_text)
        if preview.errors:
            raise RecipeCandidateCsvInvalid("文件存在错误，请修正全部错误后再导入。")
        self._repository.acquire_recipe_candidate_lock(command_key)
        batch_key = f"recipe-import-batch:{command_key}"
        request_hash = self._request_hash("recipe-import", command.model_dump())
        replay = self._repository.get_audit_event_by_command_key(batch_key)
        if replay is not None:
            if replay.after_diff.get("request_hash") != request_hash:
                raise RecipeCandidateConflict(
                    "Idempotency-Key was reused for a different command"
                )
            candidate_ids = _uuid_list(replay.after_diff.get("candidate_ids"))
            return RecipeCandidateImportResponse(
                imported_count=len(candidate_ids), candidate_ids=candidate_ids
            )
        now = self._now()
        ids: list[uuid.UUID] = []
        try:
            for row_number, row in enumerate(preview.rows, start=2):
                foods = self._repository.resolve_qualified_food_by_name(
                    row.catalog_food_name
                )
                if len(foods) != 1:
                    raise RecipeCandidateCsvInvalid(
                        f"第 {row_number} 行“{row.catalog_food_name}”在当前合格目录中"
                        "不存在或营养值不一致，无法自动创建或猜测关联。"
                    )
                food = foods[0]
                candidate = ManagedRecipeCandidate(
                    id=uuid.uuid4(),
                    food_catalog_item_id=(
                        food.id if food.source_kind == "food_catalog_item" else None
                    ),
                    catalog_publication_id=(
                        food.id if food.source_kind == "catalog_publication" else None
                    ),
                    catalog_food_name=food.canonical_name,
                    nutrition_catalog_version=food.nutrition_catalog_version,
                    meal_slots=list(row.meal_slots),
                    classification=row.classification.model_dump(mode="json") if row.classification else None,
                    portion_grams=row.portion_grams,
                    portion_description=row.portion_description,
                    method_tags="|".join(row.method_tags),
                    flavour_tags="|".join(row.flavour_tags),
                    status=row.status,
                    revision=1,
                    created_at=now,
                    updated_at=now,
                )
                self._repository.add_recipe_candidate(candidate)
                ids.append(candidate.id)
                self._repository.add_audit_event(
                    AdminAuditEvent(
                        id=uuid.uuid4(),
                        actor_identifier=str(actor.id),
                        occurred_at=now,
                        action="recipe_candidate.import",
                        object_type="managed_recipe_candidate",
                        object_id=str(candidate.id),
                        reason=command.reason,
                        before_diff={},
                        after_diff={
                            "nutrition_item_id": str(food.id),
                            "nutrition_catalog_version": food.nutrition_catalog_version,
                            "meal_slots": candidate.meal_slots,
                            "classification": candidate.classification,
                            "status": candidate.status,
                            "revision": 1,
                        },
                        related_version=None,
                        command_key=f"recipe-import:{command_key}:{candidate.id}",
                    )
                )
            self._repository.add_audit_event(
                AdminAuditEvent(
                    id=uuid.uuid4(),
                    actor_identifier=str(actor.id),
                    occurred_at=now,
                    action="recipe_candidate.import_batch",
                    object_type="managed_recipe_candidate_batch",
                    object_id=command_key,
                    reason=command.reason,
                    before_diff={},
                    after_diff={
                        "request_hash": request_hash,
                        "candidate_ids": [str(candidate_id) for candidate_id in ids],
                    },
                    related_version=None,
                    command_key=batch_key,
                )
            )
            self._commit()
        except Exception:
            self._rollback()
            raise
        return RecipeCandidateImportResponse(imported_count=len(ids), candidate_ids=ids)


    def preview_recipe_classification(self, *, actor_user_id, command: RecipeClassificationPreviewCommand):
        self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        entries = []
        skipped = 0
        for identity in sorted(command.ids):
            row = self._repository.get_recipe_candidate(identity)
            if row is None or row.deleted_at is not None:
                raise KeyError("recipe candidate not found")
            if row.classification is not None and not (command.review_unknown and row.classification.get("role") == "unknown" and classify_recipe(row.catalog_food_name).role != "unknown"):
                skipped += 1
                continue
            entries.append(RecipeClassificationEntry(id=row.id, revision=row.revision,
                catalog_food_name=row.catalog_food_name, classification=classify_recipe(row.catalog_food_name)))
        return RecipeClassificationPreview(entries=entries, skipped_count=skipped)


    def backfill_recipe_classification(self, *, actor_user_id, command: RecipeClassificationCommand, command_key: str, review: bool = False):
        actor = self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        operation = "recipe-classification-review" if review else "recipe-classification"
        batch_key = operation + ":" + hashlib.sha256(f"{actor.id}:{command_key}".encode()).hexdigest()
        request_hash = self._request_hash(operation, command.model_dump())
        self._repository.acquire_recipe_candidate_lock(batch_key)
        replay = self._repository.get_audit_event_by_command_key(batch_key)
        if replay is not None:
            if replay.after_diff.get("request_hash") != request_hash:
                raise RecipeCandidateConflict("command changed")
            return RecipeClassificationResponse(
                changed_count=len(_uuid_list(replay.after_diff.get("candidate_ids")))
            )
        try:
            pairs = [(entry, self._repository.get_recipe_candidate(entry.id, for_update=True))
                     for entry in sorted(command.entries, key=lambda entry: entry.id)]
            # Validate the entire preview before mutating any member of the batch.
            for entry, row in pairs:
                if row is None or row.deleted_at is not None:
                    raise KeyError("recipe candidate not found")
                if row.revision != entry.revision or (not review and row.classification is not None and not (command.review_unknown and row.classification.get("role") == "unknown")) or row.catalog_food_name != entry.catalog_food_name:
                    raise RecipeCandidateConflict("classification preview is stale")
                if review and entry.classification.basis != "admin_review":
                    raise RecipeCandidateConflict("manual review requires review evidence")
                if not review and entry.meal_slots is not None:
                    raise RecipeCandidateConflict("meal slots require manual review")
                if not review and entry.classification != classify_recipe(row.catalog_food_name):
                    raise RecipeCandidateConflict("classification preview changed")
            now = self._now()
            for entry, row in pairs:
                assert row is not None
                before: dict[str, object] = {"classification": row.classification, "revision": row.revision, "meal_slots": list(row.meal_slots)}
                if row.classification is not None:
                    before.update(classification_purpose=PURPOSE_LABELS[row.classification["purpose"]],
                                  classification_role=ROLE_LABELS[row.classification["role"]],
                                  classification_tags="、".join(TAG_LABELS[tag] for tag in row.classification["ingredient_tags"]) or "待确认")
                row.classification = entry.classification.model_dump(mode="json")
                if entry.meal_slots is not None:
                    row.meal_slots = list(entry.meal_slots)
                row.revision += 1
                row.updated_at = now
                self._repository.add_audit_event(AdminAuditEvent(id=uuid.uuid4(), actor_identifier=str(actor.id), occurred_at=now,
                    action="recipe_candidate.classified", object_type="managed_recipe_candidate", object_id=str(row.id), reason=command.reason,
                    before_diff=before, after_diff={"classification": row.classification, "meal_slots": list(row.meal_slots), "revision": row.revision, "classification_purpose": PURPOSE_LABELS[entry.classification.purpose], "classification_role": ROLE_LABELS[entry.classification.role], "classification_tags": "、".join(TAG_LABELS[tag] for tag in entry.classification.ingredient_tags) or "待确认"},
                    related_version="recipe-classification.v1", command_key=f"{batch_key}:{row.id}"))
            ids = [str(entry.id) for entry, _ in pairs]
            self._repository.add_audit_event(AdminAuditEvent(id=uuid.uuid4(), actor_identifier=str(actor.id), occurred_at=now,
                action="recipe_candidate.classified_batch", object_type="managed_recipe_candidate_batch", object_id=command_key, reason=command.reason,
                before_diff={}, after_diff={"candidate_ids": ids, "request_hash": request_hash}, related_version="recipe-classification.v1", command_key=batch_key))
            self._commit()
        except Exception:
            self._rollback()
            raise
        return RecipeClassificationResponse(changed_count=len(ids))


    def change_recipe_candidate_status(
        self,
        *,
        actor_user_id: uuid.UUID,
        command: RecipeCandidateBulkCommand,
        status: Literal["enabled", "disabled", "deleted"],
        command_key: str,
    ) -> list[RecipeCandidateResponse]:
        actor = self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        self._repository.acquire_recipe_candidate_lock(command_key)
        batch_key = f"recipe-status-batch:{command_key}"
        request_hash = self._request_hash(
            "recipe-status", {"status": status, **command.model_dump()}
        )
        replay = self._repository.get_audit_event_by_command_key(batch_key)
        if replay is not None:
            if replay.after_diff.get("request_hash") != request_hash:
                raise RecipeCandidateConflict(
                    "Idempotency-Key was reused for a different command"
                )
            responses: list[RecipeCandidateResponse] = []
            for candidate_id in _uuid_list(replay.after_diff.get("candidate_ids")):
                candidate = self._repository.get_recipe_candidate(candidate_id)
                if candidate is not None:
                    responses.append(self._recipe_candidate_response(candidate))
            return responses
        now = self._now()
        changed = []
        try:
            for candidate_id in command.ids:
                candidate = self._repository.get_recipe_candidate(
                    candidate_id, for_update=True
                )
                if candidate is None or candidate.deleted_at is not None:
                    raise KeyError("recipe candidate not found")
                before = {"status": candidate.status, "revision": candidate.revision}
                if status == "deleted":
                    candidate.deleted_at = now
                else:
                    candidate.status = status
                candidate.revision += 1
                candidate.updated_at = now
                self._repository.add_audit_event(
                    AdminAuditEvent(
                        id=uuid.uuid4(),
                        actor_identifier=str(actor.id),
                        occurred_at=now,
                        action=f"recipe_candidate.{status}",
                        object_type="managed_recipe_candidate",
                        object_id=str(candidate.id),
                        reason=command.reason,
                        before_diff=before,
                        after_diff={
                            "status": candidate.status,
                            "deleted": candidate.deleted_at is not None,
                            "revision": candidate.revision,
                        },
                        related_version=None,
                        command_key=f"recipe-status:{command_key}:{candidate.id}",
                    )
                )
                changed.append(self._recipe_candidate_response(candidate))
            self._repository.add_audit_event(
                AdminAuditEvent(
                    id=uuid.uuid4(),
                    actor_identifier=str(actor.id),
                    occurred_at=now,
                    action=f"recipe_candidate.{status}_batch",
                    object_type="managed_recipe_candidate_batch",
                    object_id=command_key,
                    reason=command.reason,
                    before_diff={},
                    after_diff={
                        "request_hash": request_hash,
                        "candidate_ids": [str(candidate.id) for candidate in changed],
                    },
                    related_version=None,
                    command_key=batch_key,
                )
            )
            self._commit()
        except Exception:
            self._rollback()
            raise
        return changed


    @staticmethod
    def _recipe_candidate_response(
        candidate: ManagedRecipeCandidate,
    ) -> RecipeCandidateResponse:
        return RecipeCandidateResponse.model_validate({
            "id": candidate.id,
            "catalog_food_name": candidate.catalog_food_name,
            "meal_slots": tuple(candidate.meal_slots),
            "classification": candidate.classification,
            "portion_grams": candidate.portion_grams,
            "portion_description": candidate.portion_description,
            "method_tags": tuple(tag for tag in candidate.method_tags.split("|") if tag),
            "flavour_tags": tuple(tag for tag in candidate.flavour_tags.split("|") if tag),
            "status": candidate.status,
            "revision": candidate.revision,
        })
