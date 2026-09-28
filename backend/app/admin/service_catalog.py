"""Admin catalog use cases; authorization and transaction ownership are shared."""

from __future__ import annotations

import uuid


import hashlib


import json


from datetime import datetime, timedelta


from typing import Literal, cast

from app.admin.models import (
    AdminAuditEvent,
    CatalogDraft,
    CatalogDraftChangeSet,
    CatalogDraftReview,
    CatalogDraftRevision,
    CatalogPublication,
    CatalogPublicationEligibility,
)

from app.nutrition.search_models import (
    CatalogEmbeddingJob,
    CatalogSearchRelationEvidence,
    CatalogSearchName,
    CatalogSearchVersion,
)





from app.admin.catalog_csv import (
    MAX_EXPORT_ROWS,
    CatalogCsvInvalid,
    parse_catalog_csv,
    write_catalog_csv,
)



from app.admin.schemas import (
    CatalogDraftCreateCommand,
    CatalogDraftDiffField,
    CatalogDraftFieldDiff,
    CatalogDraftPatchCommand,
    CatalogDraftPreviewCommand,
    CatalogDraftPreviewResponse,
    CatalogDraftResponse,
    CatalogListQuery,
    CatalogListItem,
    CatalogListResponse,
    CatalogCsvPreview,
    CatalogCsvImportCommand,
    CatalogCsvImportResponse,
    CatalogLifecycleCommand,
    CatalogLifecycleFieldDiff,
    CatalogLifecycleImpact,
    CatalogLifecyclePreviewResponse,
    CatalogLifecyclePublicationResponse,
    CatalogPublicationResponse,
    CatalogRelationEvidenceCommand,
    CatalogRelationEvidenceResponse,
    CatalogRelationEvidenceRevokeCommand,
)

from app.auth.models import UserRole



from app.admin.errors import (
    CatalogDraftConflict,
    CatalogVectorSpaceBuildConflict,
    CatalogRelationEvidenceConflict,
)
from app.admin.service_base import AdminServiceBase

_CATALOG_LIFECYCLE_FIELDS: tuple[CatalogDraftDiffField, ...] = (
    "canonical_name",
    "aliases",
    "energy_kcal_per_100g",
    "protein_g_per_100g",
    "fat_g_per_100g",
    "carbohydrate_g_per_100g",
    "source_name",
    "source_url",
    "authorization_status",
)



class AdminCatalogService(AdminServiceBase):
    def list_catalog_drafts(
        self, *, actor_user_id: uuid.UUID, query: CatalogListQuery
    ) -> CatalogListResponse:
        self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        drafts, total = self._repository.list_catalog_drafts(
            query=query,
            limit=query.page_size,
            offset=(query.page - 1) * query.page_size,
        )
        return CatalogListResponse(
            items=[
                CatalogListItem(
                    **self._catalog_response(draft).model_dump(),
                    updated_at=draft.updated_at,
                )
                for draft in drafts
            ],
            total=total,
            page=query.page,
            page_size=query.page_size,
        )


    def export_catalog_csv(
        self, *, actor_user_id: uuid.UUID, query: CatalogListQuery
    ) -> bytes:
        self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        drafts, total = self._repository.list_catalog_drafts(
            query=query, limit=MAX_EXPORT_ROWS + 1, offset=0
        )
        if total > MAX_EXPORT_ROWS or len(drafts) > MAX_EXPORT_ROWS:
            raise CatalogCsvInvalid("每次最多导出 10000 条，请缩小筛选范围。")
        return write_catalog_csv([self._catalog_response(draft) for draft in drafts])


    def catalog_csv_template(self, *, actor_user_id: uuid.UUID) -> bytes:
        self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        return write_catalog_csv([])


    def preview_catalog_csv(
        self, *, actor_user_id: uuid.UUID, csv_text: str
    ) -> CatalogCsvPreview:
        self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        return parse_catalog_csv(csv_text)


    def import_catalog_csv(
        self,
        *,
        actor_user_id: uuid.UUID,
        command: CatalogCsvImportCommand,
        command_key: str,
    ) -> CatalogCsvImportResponse:
        actor = self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        preview = parse_catalog_csv(command.csv_text)
        if preview.errors:
            raise CatalogCsvInvalid("文件存在错误，请修正全部错误后再导入。")
        # Reuse append-only draft commands for atomic batch replay; no second ledger.
        batch_key = hashlib.sha256(f"{actor.id}:{command_key}".encode()).hexdigest()
        request_hash = self._request_hash("csv_import", command.model_dump())
        self._repository.acquire_catalog_import_lock(batch_key)
        ids: list[uuid.UUID] = []
        try:
            for index, candidate in enumerate(preview.rows):
                row_key = f"csv:{batch_key}:{index}"
                replay = self._catalog_replay(row_key, request_hash)
                if replay is not None:
                    ids.append(replay.id)
                    continue
                payload = self._catalog_payload(candidate)
                now = self._now()
                draft = CatalogDraft(
                    id=uuid.uuid4(),
                    **payload,
                    revision=1,
                    created_at=now,
                    updated_at=now,
                )
                self._repository.add_catalog_draft(draft)
                self._record_catalog_mutation(
                    actor_identifier=str(actor.id),
                    draft=draft,
                    command_key=row_key,
                    operation="create",
                    reason=command.reason,
                    before={"revision": 0},
                    after=self._audit_catalog_payload(draft),
                    request_hash=request_hash,
                    revision_before=0,
                )
                ids.append(draft.id)
            self._commit_catalog_mutation()
        except Exception:
            self._rollback()
            raise
        return CatalogCsvImportResponse(imported_count=len(ids), draft_ids=ids)


    def create_catalog_draft(
        self,
        *,
        actor_user_id: uuid.UUID,
        command: CatalogDraftCreateCommand,
        command_key: str,
    ) -> CatalogDraftResponse:
        """Create a mutable draft and its evidence in one service-owned transaction."""

        actor = self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        payload = self._catalog_payload(command)
        replay = self._catalog_replay(
            command_key, self._request_hash("create", payload)
        )
        if replay is not None:
            return self._catalog_response(replay)
        now = self._now()
        draft = CatalogDraft(
            id=uuid.uuid4(), **payload, revision=1, created_at=now, updated_at=now
        )
        self._repository.add_catalog_draft(draft)
        self._record_catalog_mutation(
            actor_identifier=str(actor.id),
            draft=draft,
            command_key=command_key,
            operation="create",
            reason=command.reason,
            revision_before=0,
            before={field: None for field in payload} | {"revision": 0},
            after=self._audit_catalog_payload(draft),
            request_hash=self._request_hash("create", payload),
        )
        self._commit_catalog_mutation()
        return self._catalog_response(draft)


    def patch_catalog_draft(
        self,
        *,
        actor_user_id: uuid.UUID,
        draft_id: uuid.UUID,
        expected_revision: int,
        command: CatalogDraftPatchCommand,
        command_key: str,
    ) -> CatalogDraftResponse:
        """Apply an optimistic, server-diffed patch; no client diff is accepted."""

        actor = self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        patch = self._catalog_payload(command, partial=True)
        replay = self._catalog_replay(
            command_key,
            self._request_hash(
                "patch",
                {
                    "draft_id": str(draft_id),
                    "expected_revision": expected_revision,
                    **patch,
                },
            ),
        )
        if replay is not None:
            return self._catalog_response(replay)
        draft = self._repository.get_catalog_draft(draft_id)
        if draft is None:
            raise KeyError("catalog draft not found")
        if expected_revision != draft.revision:
            raise CatalogDraftConflict("catalog draft revision does not match If-Match")
        before_all = self._audit_catalog_payload(draft)
        before = {
            name: before_all[name]
            for name in patch
            if before_all[name] != self._audit_scalar(patch[name])
        }
        if not before:
            raise CatalogDraftConflict("catalog draft patch makes no change")
        for name, value in patch.items():
            setattr(draft, name, value)
        revision_before = draft.revision
        draft.revision += 1
        draft.updated_at = self._now()
        after_all = self._audit_catalog_payload(draft)
        after = {name: after_all[name] for name in before}
        self._record_catalog_mutation(
            actor_identifier=str(actor.id),
            draft=draft,
            command_key=command_key,
            operation="patch",
            reason=command.reason,
            revision_before=revision_before,
            before=before,
            after=after,
            request_hash=self._request_hash(
                "patch",
                {
                    "draft_id": str(draft_id),
                    "expected_revision": expected_revision,
                    **patch,
                },
            ),
        )
        self._commit_catalog_mutation()
        return self._catalog_response(draft)


    def read_catalog_draft(
        self, *, actor_user_id: uuid.UUID, draft_id: uuid.UUID
    ) -> CatalogDraftResponse:
        """Return only the safe current projection after a fresh database RBAC check."""

        self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        draft = self._repository.get_catalog_draft(draft_id)
        if draft is None:
            raise KeyError("catalog draft not found")
        return self._catalog_response(draft)


    def preview_catalog_draft(
        self, *, actor_user_id: uuid.UUID, command: CatalogDraftPreviewCommand
    ) -> CatalogDraftPreviewResponse:
        """Compute display-safe diffs from the current database record, without mutation.

        The browser sends a candidate only.  It cannot select a base revision,
        declare an impact, or manufacture the before side of a difference.
        """

        self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        candidate = self._catalog_payload(command)
        draft = (
            self._repository.get_catalog_draft(command.draft_id)
            if command.draft_id is not None
            else None
        )
        if command.draft_id is not None and draft is None:
            raise KeyError("catalog draft not found")

        before = (
            self._audit_catalog_payload(draft)
            if draft is not None
            else {field: None for field in candidate}
        )
        diffs = [
            CatalogDraftFieldDiff(
                field=cast(CatalogDraftDiffField, field),
                before=cast(str | None, before[field]),
                after=str(self._audit_scalar(candidate[field])),
            )
            for field in candidate
            if before[field] != self._audit_scalar(candidate[field])
        ]
        if not diffs:
            raise CatalogDraftConflict("catalog draft preview makes no change")
        impacts = self._catalog_preview_impacts(diffs)
        return CatalogDraftPreviewResponse(
            draft_id=command.draft_id,
            base_revision=draft.revision if draft is not None else 0,
            field_diffs=diffs,
            impact_categories=impacts,
        )


    def preview_catalog_lifecycle(
        self, *, actor_user_id: uuid.UUID, draft_id: uuid.UUID
    ) -> CatalogLifecyclePreviewResponse:
        """Project only server-held immutable/current values for a risky command.

        The browser cannot select a historical baseline, claim publication
        eligibility, or send a diff.  Reading the current DB role before either
        projection prevents an expired or demoted session from receiving audit
        evidence.
        """

        self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        draft = self._repository.get_catalog_draft(draft_id)
        if draft is None:
            raise KeyError("catalog draft not found")
        publication = self._repository.get_active_catalog_publication(draft_id)
        publication_response: CatalogLifecyclePublicationResponse | None = None
        before: dict[str, object | None]
        if publication is None:
            before = {field: None for field in _CATALOG_LIFECYCLE_FIELDS}
            description = "首次发布后，新分析和新餐单将使用此不可变版本；历史已确认餐食不会被改写。"
        else:
            eligibility = self._repository.get_latest_catalog_eligibility(
                publication.id
            )
            if eligibility is None:
                raise CatalogDraftConflict(
                    "active publication has no eligibility state"
                )
            before = {
                field: publication.snapshot.get(field)
                for field in _CATALOG_LIFECYCLE_FIELDS
            }
            publication_response = CatalogLifecyclePublicationResponse(
                id=publication.id,
                draft_revision=publication.draft_revision,
                eligibility=cast(
                    Literal["eligible", "disqualified"], eligibility.status
                ),
                related_version=publication.content_hash,
            )
            description = (
                "发布后，新分析和新餐单将使用此不可变版本；历史已确认餐食不会被改写。"
            )

        candidate = self._publication_snapshot(draft)
        field_diffs = [
            CatalogLifecycleFieldDiff(
                field=field,
                before=self._lifecycle_scalar(before[field]),
                after=self._lifecycle_scalar(candidate[field]),
                change=self._lifecycle_change(before[field], candidate[field]),
            )
            for field in _CATALOG_LIFECYCLE_FIELDS
        ]
        return CatalogLifecyclePreviewResponse(
            draft=self._catalog_response(draft),
            publication=publication_response,
            field_diffs=field_diffs,
            impact=CatalogLifecycleImpact(
                affected_catalog_items=1, description=description
            ),
        )


    def review_catalog_draft(
        self,
        *,
        actor_user_id: uuid.UUID,
        draft_id: uuid.UUID,
        expected_revision: int,
        command: CatalogLifecycleCommand,
        command_key: str,
    ) -> CatalogPublicationResponse:
        """Freeze a server-derived candidate; publication may only consume this review."""

        self._repository.acquire_catalog_publication_lock(draft_id)
        actor = self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        draft = self._repository.get_catalog_draft(draft_id, for_update=True)
        if draft is None:
            raise KeyError("catalog draft not found")
        if draft.revision != expected_revision:
            raise CatalogDraftConflict("catalog draft revision does not match If-Match")
        existing = self._repository.get_catalog_review(
            draft_id=draft_id, revision=draft.revision
        )
        if existing is not None:
            if existing.command_key != command_key.strip():
                raise CatalogDraftConflict("draft revision has already been reviewed")
            return self._review_response(existing)
        snapshot = self._publication_snapshot(draft)
        content_hash = self._content_hash(snapshot)
        review = self._repository.add_catalog_review(
            CatalogDraftReview(
                id=uuid.uuid4(),
                draft_id=draft.id,
                draft_revision=draft.revision,
                snapshot=snapshot,
                content_hash=content_hash,
                actor_identifier=str(actor.id),
                reason=command.reason,
                command_key=command_key.strip(),
                reviewed_at=self._now(),
            )
        )
        self._record_catalog_lifecycle_audit(
            actor_identifier=str(actor.id),
            action="catalog.review",
            object_id=str(draft.id),
            reason=command.reason,
            command_key=command_key,
            before={"revision": draft.revision},
            after={"content_hash": content_hash, "revision": draft.revision},
            related_version=content_hash,
        )
        self._commit_catalog_mutation()
        return self._review_response(review)


    def publish_catalog_draft(
        self,
        *,
        actor_user_id: uuid.UUID,
        draft_id: uuid.UUID,
        expected_revision: int,
        command: CatalogLifecycleCommand,
        command_key: str,
    ) -> CatalogPublicationResponse:
        """Atomically advance one pointer to a reviewed immutable publication."""

        actor = self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        self._repository.acquire_catalog_publication_lock(draft_id)
        replay = self._repository.get_catalog_publication_command(command_key.strip())
        if replay is not None:
            return self._publication_response(replay, eligibility="eligible")
        draft = self._repository.get_catalog_draft(draft_id, for_update=True)
        if draft is None:
            raise KeyError("catalog draft not found")
        if draft.revision != expected_revision:
            raise CatalogDraftConflict("catalog draft revision does not match If-Match")
        if draft.authorization_status != "authorized":
            raise CatalogDraftConflict("only authorized drafts may be published")
        review = self._repository.get_catalog_review(
            draft_id=draft_id, revision=draft.revision
        )
        if review is None:
            raise CatalogDraftConflict(
                "a current immutable review is required before publication"
            )
        snapshot = self._publication_snapshot(draft)
        content_hash = self._content_hash(snapshot)
        if content_hash != review.content_hash or snapshot != review.snapshot:
            raise CatalogDraftConflict("draft changed after review")
        publication = self._repository.add_catalog_publication(
            CatalogPublication(
                id=uuid.uuid4(),
                draft_id=draft.id,
                review_id=review.id,
                draft_revision=draft.revision,
                snapshot=dict(review.snapshot),
                content_hash=review.content_hash,
                actor_identifier=str(actor.id),
                reason=command.reason,
                command_key=command_key.strip(),
                published_at=self._now(),
            )
        )
        self._repository.advance_active_catalog_publication(
            draft_id=draft.id, publication_id=publication.id
        )
        self._repository.add_catalog_eligibility(
            CatalogPublicationEligibility(
                id=uuid.uuid4(),
                publication_id=publication.id,
                status="eligible",
                actor_identifier=str(actor.id),
                reason=command.reason,
                command_key=f"eligibility-{command_key.strip()}",
                occurred_at=self._lifecycle_now(),
            )
        )
        self._enqueue_catalog_embedding_jobs(publication)
        self._record_catalog_lifecycle_audit(
            actor_identifier=str(actor.id),
            action="catalog.publish",
            object_id=str(publication.id),
            reason=command.reason,
            command_key=command_key,
            before={"draft_revision": draft.revision},
            after={
                "content_hash": publication.content_hash,
                "publication_id": str(publication.id),
            },
            related_version=publication.content_hash,
        )
        self._commit_catalog_mutation()
        return self._publication_response(publication, eligibility="eligible")


    def create_catalog_relation_evidence(
        self,
        *,
        actor_user_id: uuid.UUID,
        command: CatalogRelationEvidenceCommand,
        command_key: str,
    ) -> CatalogRelationEvidenceResponse:
        """Append a controlled, version-bound relation without changing eligibility."""

        actor = self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        normalized_key = command_key.strip()
        existing = self._repository.get_catalog_relation_evidence_by_command_key(
            normalized_key
        )
        if existing is not None:
            if not self._relation_command_matches(existing, actor.id, command):
                raise CatalogRelationEvidenceConflict(
                    "idempotency key was reused for a different relation command"
                )
            return self._relation_evidence_response(existing)

        source = self._repository.get_catalog_search_name_for_publication(
            name_id=command.source_name_id,
            publication_id=command.source_publication_id,
        )
        target = self._repository.get_catalog_search_name_for_publication(
            name_id=command.target_name_id,
            publication_id=command.target_publication_id,
        )
        if source is None or target is None:
            raise KeyError("relation names must belong to their current publications")
        if source.id == target.id:
            raise CatalogRelationEvidenceConflict("relation endpoints must differ")

        evidence = self._repository.add_catalog_relation_evidence(
            CatalogSearchRelationEvidence(
                id=uuid.uuid4(),
                source_name_id=source.id,
                target_name_id=target.id,
                relation=command.relation,
                status="active",
                actor_identifier=str(actor.id),
                reason=command.reason,
                command_key=normalized_key,
                occurred_at=self._now(),
            )
        )
        self._record_relation_audit(
            actor_identifier=str(actor.id),
            evidence=evidence,
            action="catalog.relation_evidence.create",
            before={"status": None},
            after={"status": "active", "relation": evidence.relation},
        )
        self._commit_catalog_mutation()
        return self._relation_evidence_response(evidence)


    def revoke_catalog_relation_evidence(
        self,
        *,
        actor_user_id: uuid.UUID,
        evidence_id: uuid.UUID,
        command: CatalogRelationEvidenceRevokeCommand,
        command_key: str,
    ) -> CatalogRelationEvidenceResponse:
        """Append a revocation record; historical relationship evidence remains intact."""

        actor = self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        normalized_key = command_key.strip()
        previous = self._repository.get_catalog_relation_evidence(evidence_id)
        if previous is None:
            raise KeyError("catalog relation evidence not found")
        existing = self._repository.get_catalog_relation_evidence_by_command_key(
            normalized_key
        )
        if existing is not None:
            if (
                existing.status != "revoked"
                or existing.actor_identifier != str(actor.id)
                or existing.reason != command.reason
                or existing.source_name_id != previous.source_name_id
                or existing.target_name_id != previous.target_name_id
                or existing.relation != previous.relation
            ):
                raise CatalogRelationEvidenceConflict(
                    "idempotency key was reused for a different relation revocation"
                )
            return self._relation_evidence_response(existing)
        evidence = self._repository.add_catalog_relation_evidence(
            CatalogSearchRelationEvidence(
                id=uuid.uuid4(),
                source_name_id=previous.source_name_id,
                target_name_id=previous.target_name_id,
                relation=previous.relation,
                status="revoked",
                actor_identifier=str(actor.id),
                reason=command.reason,
                command_key=normalized_key,
                occurred_at=self._now(),
            )
        )
        self._record_relation_audit(
            actor_identifier=str(actor.id),
            evidence=evidence,
            action="catalog.relation_evidence.revoke",
            before={"status": previous.status, "evidence_id": str(previous.id)},
            after={"status": "revoked", "evidence_id": str(evidence.id)},
        )
        self._commit_catalog_mutation()
        return self._relation_evidence_response(evidence)


    def disqualify_catalog_publication(
        self,
        *,
        actor_user_id: uuid.UUID,
        publication_id: uuid.UUID,
        command: CatalogLifecycleCommand,
        command_key: str,
    ) -> CatalogPublicationResponse:
        """Append a blocking future-use overlay; historical meal snapshots are untouched."""

        actor = self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        publication = self._repository.get_catalog_publication(publication_id)
        if publication is None:
            raise KeyError("catalog publication not found")
        self._repository.acquire_catalog_publication_lock(publication.draft_id)
        replay = self._repository.get_catalog_eligibility_command(command_key.strip())
        if replay is not None:
            return self._publication_response(
                publication,
                eligibility=cast(Literal["eligible", "disqualified"], replay.status),
            )
        self._repository.add_catalog_eligibility(
            CatalogPublicationEligibility(
                id=uuid.uuid4(),
                publication_id=publication.id,
                status="disqualified",
                actor_identifier=str(actor.id),
                reason=command.reason,
                command_key=command_key.strip(),
                occurred_at=self._lifecycle_now(),
            )
        )
        self._record_catalog_lifecycle_audit(
            actor_identifier=str(actor.id),
            action="catalog.disqualify",
            object_id=str(publication.id),
            reason=command.reason,
            command_key=command_key,
            before={"eligibility": "eligible"},
            after={"eligibility": "disqualified"},
            related_version=publication.content_hash,
        )
        self._commit_catalog_mutation()
        return self._publication_response(publication, eligibility="disqualified")


    def _record_catalog_mutation(
        self,
        *,
        actor_identifier: str,
        draft: CatalogDraft,
        command_key: str,
        operation: str,
        reason: str,
        revision_before: int,
        before: dict[str, object],
        after: dict[str, object],
        request_hash: str,
    ) -> None:
        """Persist only server-derived scalars and a historical revision snapshot."""

        now = self._now()
        normalized_command_key = self._normalized_command_fields(
            action=f"catalog_draft.{operation}",
            object_type="catalog_draft",
            object_id=str(draft.id),
            reason=reason,
            command_key=command_key,
        )["command_key"]
        change_set = self._repository.add_catalog_draft_change_set(
            CatalogDraftChangeSet(
                id=uuid.uuid4(),
                draft_id=draft.id,
                actor_identifier=actor_identifier,
                occurred_at=now,
                reason=reason.strip(),
                command_key=normalized_command_key,
                request_hash=request_hash,
                revision_before=revision_before,
                revision_after=draft.revision,
                before_diff=self._safe_diff(before),
                after_diff=self._safe_diff(after),
            )
        )
        self._repository.add_catalog_draft_revision(
            CatalogDraftRevision(
                id=uuid.uuid4(),
                draft_id=draft.id,
                change_set_id=change_set.id,
                revision=draft.revision,
                snapshot=self._audit_catalog_payload(draft),
                created_at=now,
            )
        )
        self._repository.add_audit_event(
            AdminAuditEvent(
                id=uuid.uuid4(),
                actor_identifier=actor_identifier,
                occurred_at=now,
                action=f"catalog_draft.{operation}",
                object_type="catalog_draft",
                object_id=str(draft.id),
                reason=reason.strip(),
                before_diff=self._safe_diff(before),
                after_diff=self._safe_diff(after),
                related_version=None,
                command_key=f"audit-{normalized_command_key}",
            )
        )


    def _catalog_replay(
        self, command_key: str, request_hash: str
    ) -> CatalogDraft | None:
        existing = self._repository.get_catalog_draft_command(command_key.strip())
        if existing is None:
            return None
        if existing.request_hash != request_hash:
            raise CatalogDraftConflict(
                "Idempotency-Key was reused for a different command"
            )
        draft = self._repository.get_catalog_draft(existing.draft_id)
        if draft is None:
            raise CatalogDraftConflict("idempotent command has no draft")
        return draft


    @staticmethod
    def _catalog_payload(
        command: CatalogDraftCreateCommand
        | CatalogDraftPatchCommand
        | CatalogDraftPreviewCommand,
        *,
        partial: bool = False,
    ) -> dict[str, object]:
        excluded = {"reason", "draft_id"}
        raw = command.model_dump(exclude=excluded, exclude_none=partial)
        if "source_url" in raw:
            raw["source_url"] = str(raw["source_url"])
        return raw


    @staticmethod
    def _audit_scalar(value: object) -> object:
        if isinstance(value, list):
            return ", ".join(value)
        return str(value) if hasattr(value, "as_tuple") else value


    @classmethod
    def _audit_catalog_payload(cls, draft: CatalogDraft) -> dict[str, object]:
        return {
            "canonical_name": draft.canonical_name,
            "aliases": cls._audit_scalar(draft.aliases),
            "energy_kcal_per_100g": cls._audit_scalar(draft.energy_kcal_per_100g),
            "protein_g_per_100g": cls._audit_scalar(draft.protein_g_per_100g),
            "fat_g_per_100g": cls._audit_scalar(draft.fat_g_per_100g),
            "carbohydrate_g_per_100g": cls._audit_scalar(draft.carbohydrate_g_per_100g),
            "source_name": draft.source_name,
            "source_url": draft.source_url,
            "authorization_status": draft.authorization_status,
            "revision": draft.revision,
        }


    @staticmethod
    def _publication_snapshot(draft: CatalogDraft) -> dict[str, object]:
        """Keep typed content immutable; audit diffs intentionally remain scalar-only."""

        return {
            "canonical_name": draft.canonical_name,
            "aliases": list(draft.aliases),
            "energy_kcal_per_100g": str(draft.energy_kcal_per_100g),
            "protein_g_per_100g": str(draft.protein_g_per_100g),
            "fat_g_per_100g": str(draft.fat_g_per_100g),
            "carbohydrate_g_per_100g": str(draft.carbohydrate_g_per_100g),
            "source_name": draft.source_name,
            "source_url": draft.source_url,
            "authorization_status": draft.authorization_status,
            "revision": draft.revision,
        }


    @staticmethod
    def _catalog_preview_impacts(
        diffs: list[CatalogDraftFieldDiff],
    ) -> list[
        Literal[
            "catalog_identity",
            "nutrition_per_100g",
            "source_evidence",
            "authorization_status",
        ]
    ]:
        """Classify only known catalog fields; no raw request payload reaches the UI."""

        changed = {diff.field for diff in diffs}
        impacts: list[
            Literal[
                "catalog_identity",
                "nutrition_per_100g",
                "source_evidence",
                "authorization_status",
            ]
        ] = []
        if changed & {"canonical_name", "aliases"}:
            impacts.append("catalog_identity")
        if changed & {
            "energy_kcal_per_100g",
            "protein_g_per_100g",
            "fat_g_per_100g",
            "carbohydrate_g_per_100g",
        }:
            impacts.append("nutrition_per_100g")
        if changed & {"source_name", "source_url"}:
            impacts.append("source_evidence")
        if "authorization_status" in changed:
            impacts.append("authorization_status")
        return impacts


    @staticmethod
    def _lifecycle_scalar(value: object | None) -> str | None:
        return None if value is None else str(AdminCatalogService._audit_scalar(value))


    @staticmethod
    def _lifecycle_change(
        before: object | None, after: object | None
    ) -> Literal["added", "modified", "removed", "unchanged"]:
        if before is None and after is not None:
            return "added"
        if before is not None and after is None:
            return "removed"
        return (
            "unchanged"
            if AdminCatalogService._lifecycle_scalar(before)
            == AdminCatalogService._lifecycle_scalar(after)
            else "modified"
        )


    @staticmethod
    def _catalog_response(draft: CatalogDraft) -> CatalogDraftResponse:
        return CatalogDraftResponse(
            id=draft.id,
            canonical_name=draft.canonical_name,
            aliases=list(draft.aliases),
            energy_kcal_per_100g=draft.energy_kcal_per_100g,
            protein_g_per_100g=draft.protein_g_per_100g,
            fat_g_per_100g=draft.fat_g_per_100g,
            carbohydrate_g_per_100g=draft.carbohydrate_g_per_100g,
            source_name=draft.source_name,
            source_url=draft.source_url,
            authorization_status=cast(
                Literal["authorized", "pending", "revoked"], draft.authorization_status
            ),
            revision=draft.revision,
        )


    @staticmethod
    def _content_hash(snapshot: dict[str, object]) -> str:
        """Hash the exact server-derived snapshot, never a client-provided diff."""

        normalized = json.dumps(
            snapshot, sort_keys=True, default=str, separators=(",", ":")
        )
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


    def _lifecycle_now(self) -> datetime:
        """Give append-only overlay events a deterministic total order per command flow."""

        current = self._now()
        if self._last_lifecycle_at is not None and current <= self._last_lifecycle_at:
            current = self._last_lifecycle_at + timedelta(microseconds=1)
        self._last_lifecycle_at = current
        return current


    @staticmethod
    def _review_response(review: CatalogDraftReview) -> CatalogPublicationResponse:
        return CatalogPublicationResponse(
            id=review.id,
            draft_id=review.draft_id,
            draft_revision=review.draft_revision,
            content_hash=review.content_hash,
            eligibility="eligible",
        )


    @staticmethod
    def _publication_response(
        publication: CatalogPublication,
        *,
        eligibility: Literal["eligible", "disqualified"],
    ) -> CatalogPublicationResponse:
        return CatalogPublicationResponse(
            id=publication.id,
            draft_id=publication.draft_id,
            draft_revision=publication.draft_revision,
            content_hash=publication.content_hash,
            eligibility=eligibility,
        )


    def _enqueue_catalog_embedding_jobs(self, publication: CatalogPublication) -> None:
        """Create derived name work in the same publication transaction, never via I/O."""

        search_version = self._repository.add_catalog_search_version(
            CatalogSearchVersion(
                id=uuid.uuid4(),
                publication_id=publication.id,
                content_hash=publication.content_hash,
                created_at=self._now(),
            )
        )
        aliases = publication.snapshot.get("aliases")
        if not isinstance(aliases, list):
            raise CatalogVectorSpaceBuildConflict("publication aliases are malformed")
        candidates = [
            (str(publication.snapshot["canonical_name"]), "canonical"),
            *(
                (str(alias), "controlled_alias")
                for alias in aliases
            ),
        ]
        unique_names: dict[str, tuple[str, Literal["canonical", "controlled_alias"]]] = {}
        for display_name, name_kind in candidates:
            normalized_name = " ".join(display_name.casefold().split())
            if normalized_name:
                unique_names.setdefault(
                    normalized_name,
                    (display_name, cast(Literal["canonical", "controlled_alias"], name_kind)),
                )
        names = self._repository.add_catalog_search_names(
            [
                CatalogSearchName(
                    id=uuid.uuid4(),
                    publication_id=publication.id,
                    search_version_id=search_version.id,
                    display_name=display_name,
                    normalized_name=normalized_name,
                    name_kind=name_kind,
                    created_at=self._now(),
                )
                for normalized_name, (display_name, name_kind) in sorted(
                    unique_names.items()
                )
            ]
        )
        spaces = self._repository.list_active_catalog_vector_spaces()
        now = self._now()
        self._repository.add_catalog_embedding_jobs(
            [
                CatalogEmbeddingJob(
                    id=uuid.uuid4(),
                    publication_id=publication.id,
                    name_id=name.id,
                    vector_space_id=space.id,
                    status="pending",
                    attempt_count=0,
                    max_attempts=5,
                    not_before=now,
                    lease_owner=None,
                    leased_at=None,
                    lease_expires_at=None,
                    last_error_code=None,
                    created_at=now,
                    updated_at=now,
                )
                for name in names
                for space in spaces
            ]
        )


    def _relation_evidence_response(
        self, evidence: CatalogSearchRelationEvidence
    ) -> CatalogRelationEvidenceResponse:
        source = self._repository.get_catalog_search_name(evidence.source_name_id)
        target = self._repository.get_catalog_search_name(evidence.target_name_id)
        if source is None or target is None:
            # FK RESTRICT makes this unreachable for correctly migrated production data.
            raise CatalogRelationEvidenceConflict("relation evidence endpoints are missing")
        return CatalogRelationEvidenceResponse(
            id=evidence.id,
            source_publication_id=source.publication_id,
            target_publication_id=target.publication_id,
            relation=cast(
                Literal[
                    "name_variant",
                    "regional_preparation_variant",
                    "same_category_food",
                ],
                evidence.relation,
            ),
            status=cast(Literal["active", "revoked"], evidence.status),
        )


    @staticmethod
    def _relation_command_matches(
        evidence: CatalogSearchRelationEvidence,
        actor_id: uuid.UUID,
        command: CatalogRelationEvidenceCommand,
    ) -> bool:
        return (
            evidence.status == "active"
            and evidence.actor_identifier == str(actor_id)
            and evidence.source_name_id == command.source_name_id
            and evidence.target_name_id == command.target_name_id
            and evidence.relation == command.relation
            and evidence.reason == command.reason
        )


    def _record_relation_audit(
        self,
        *,
        actor_identifier: str,
        evidence: CatalogSearchRelationEvidence,
        action: str,
        before: dict[str, object],
        after: dict[str, object],
    ) -> None:
        self._repository.add_audit_event(
            AdminAuditEvent(
                id=uuid.uuid4(),
                actor_identifier=actor_identifier,
                occurred_at=evidence.occurred_at,
                action=action,
                object_type="catalog_relation_evidence",
                object_id=str(evidence.id),
                reason=evidence.reason,
                before_diff=before,
                after_diff=after,
                related_version=str(evidence.id),
                command_key=f"relation-audit-{evidence.command_key}",
            )
        )


    def _record_catalog_lifecycle_audit(
        self,
        *,
        actor_identifier: str,
        action: str,
        object_id: str,
        reason: str,
        command_key: str,
        before: dict[str, object],
        after: dict[str, object],
        related_version: str,
    ) -> None:
        self._repository.add_audit_event(
            AdminAuditEvent(
                id=uuid.uuid4(),
                actor_identifier=actor_identifier,
                occurred_at=self._now(),
                action=action,
                object_type="catalog_publication",
                object_id=object_id,
                reason=reason.strip(),
                before_diff=self._safe_diff(before),
                after_diff=self._safe_diff(after),
                related_version=related_version,
                command_key=f"audit-{command_key.strip()}",
            )
        )
