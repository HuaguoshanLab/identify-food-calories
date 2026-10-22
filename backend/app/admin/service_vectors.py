"""Admin vectors use cases; authorization and transaction ownership are shared."""

from __future__ import annotations

import uuid


import hashlib


import json



from pathlib import Path

from typing import Literal, cast

from app.admin.models import (
    AdminAuditEvent,
)

from app.nutrition.search_models import (
    CatalogEmbeddingJob,
    CatalogVectorSpaceActivationApproval,
    CatalogSearchName,
    CatalogSearchVersion,
    CatalogVectorSpace,
    CatalogVectorSpaceBuild,
)








from app.admin.schemas import (
    CatalogEmbeddingJobResponse,
    CatalogEmbeddingRetryCommand,
    CatalogEmbeddingRetryResponse,
    CatalogSearchIndexBackfillCommand,
    CatalogSearchIndexBackfillResponse,
    CatalogEmbeddingStatusResponse,
    CatalogVectorSpaceBuildCommand,
    CatalogVectorSpaceBuildResponse,
    CatalogVectorSpaceBuildPageResponse,
    CatalogVectorSpaceBuildRetryCommand,
    CatalogVectorSpaceBuildRetryResponse,
    CatalogVectorSpaceBuildStatusResponse,
)

from app.auth.models import UserRole



from app.admin.errors import (
    CatalogEmbeddingRetryConflict,
    CatalogVectorSpaceBuildConflict,
    CatalogVectorSpaceActivationConflict,
)
from app.admin.service_base import AdminServiceBase

_FOOD_SEARCH_RELEASE_SPACE = {
    # The evaluator remains deterministic and uses Fake vectors, but the
    # release it certifies is deliberately the only production retrieval
    # identity.  A completed build for this space proves that every frozen
    # catalog name was actually sent through the configured DashScope adapter;
    # the evaluator proves the policy around those vectors separately.
    "embedding_model": "text-embedding-v4",
    "embedding_dimension": 1024,
    "adapter_version": "dashscope-text-embedding-v4-1024.v1",
    "retrieval_version": "retrieval-06-3-v1",
}


def _diff_int(diff: dict[str, object], key: str) -> int:
    value = diff.get(key)
    if not isinstance(value, int) or isinstance(value, bool):
        raise CatalogVectorSpaceBuildConflict("stored command result is malformed")
    return value



class AdminVectorService(AdminServiceBase):
    def get_catalog_embedding_status(
        self, *, actor_user_id: uuid.UUID, publication_id: uuid.UUID
    ) -> CatalogEmbeddingStatusResponse:
        """Project publication work without leaking controlled names or provider data."""

        self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        if self._repository.get_catalog_publication(publication_id) is None:
            raise KeyError("catalog publication not found")
        return self._catalog_embedding_status(publication_id)


    def backfill_catalog_search_index(self, *, actor_user_id: uuid.UUID, command: CatalogSearchIndexBackfillCommand, command_key: str) -> CatalogSearchIndexBackfillResponse:
        """Repair derived names from immutable active publication snapshots only."""
        key = command_key.strip()
        if not key:
            raise CatalogVectorSpaceBuildConflict("an idempotency key is required")
        actor = self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        audit_key = f"catalog-search-index-backfill:{key}"
        self._repository.acquire_catalog_search_index_backfill_lock()
        replay = self._repository.get_audit_event_by_command_key(audit_key)
        if replay is not None:
            if replay.action != "catalog.search_index.backfill" or replay.actor_identifier != str(actor.id) or replay.reason != command.reason:
                raise CatalogVectorSpaceBuildConflict("idempotency key was reused for a different search-index backfill")
            after = replay.after_diff
            return CatalogSearchIndexBackfillResponse(
                audit_id=replay.id,
                publication_count=_diff_int(after, "publication_count"),
                name_count=_diff_int(after, "name_count"),
                embedding_job_count=_diff_int(after, "embedding_job_count"),
            )
        now = self._now()
        spaces = self._repository.list_active_catalog_vector_spaces()
        publications = names = jobs_count = 0
        for publication in self._repository.list_current_qualified_catalog_publications():
            version = self._repository.get_catalog_search_version(publication_id=publication.id, content_hash=publication.content_hash)
            if version is None:
                version = self._repository.add_catalog_search_version(CatalogSearchVersion(id=uuid.uuid4(), publication_id=publication.id, content_hash=publication.content_hash, created_at=now))
            desired: dict[str, tuple[str, Literal["canonical", "controlled_alias"]]] = {}
            raw_aliases = publication.snapshot.get("aliases")
            if not isinstance(raw_aliases, list):
                raise CatalogVectorSpaceBuildConflict("publication aliases are malformed")
            for display_name, kind in [(str(publication.snapshot["canonical_name"]), "canonical"), *((str(alias), "controlled_alias") for alias in raw_aliases)]:
                normalized = " ".join(display_name.casefold().split())
                if normalized:
                    desired.setdefault(normalized, (display_name, cast(Literal["canonical", "controlled_alias"], kind)))
            existing = {row.normalized_name for row in self._repository.list_catalog_search_names_for_publication(publication.id)}
            created = self._repository.add_catalog_search_names([CatalogSearchName(id=uuid.uuid4(), publication_id=publication.id, search_version_id=version.id, display_name=display, normalized_name=normalized, name_kind=kind, created_at=now) for normalized, (display, kind) in sorted(desired.items()) if normalized not in existing])
            if created:
                publications += 1
                names += len(created)
            new_jobs = [CatalogEmbeddingJob(id=uuid.uuid4(), publication_id=publication.id, name_id=name.id, vector_space_id=space.id, status="pending", attempt_count=0, max_attempts=5, not_before=now, lease_owner=None, leased_at=None, lease_expires_at=None, last_error_code=None, created_at=now, updated_at=now) for name in created for space in spaces]
            self._repository.add_catalog_embedding_jobs(new_jobs)
            jobs_count += len(new_jobs)
        audit = self._repository.add_audit_event(AdminAuditEvent(id=uuid.uuid4(), actor_identifier=str(actor.id), occurred_at=now, action="catalog.search_index.backfill", object_type="catalog_search_index", object_id="current-qualified-publications", reason=command.reason, before_diff={}, after_diff={"publication_count": publications, "name_count": names, "embedding_job_count": jobs_count}, related_version="catalog-search-index.v1", command_key=audit_key))
        self._commit_catalog_mutation()
        return CatalogSearchIndexBackfillResponse(audit_id=audit.id, publication_count=publications, name_count=names, embedding_job_count=jobs_count)


    def create_catalog_vector_space_build(
        self,
        *,
        actor_user_id: uuid.UUID,
        command: CatalogVectorSpaceBuildCommand,
        command_key: str,
    ) -> CatalogVectorSpaceBuildResponse:
        """Freeze current eligible names before workers are allowed to spend provider cost.

        The build is deliberately separate from activation and completion evidence:
        this command can only snapshot and enqueue deterministic database work.
        """

        normalized_key = command_key.strip()
        if not normalized_key:
            raise CatalogVectorSpaceBuildConflict("an idempotency key is required")
        actor = self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        self._repository.acquire_catalog_vector_space_build_lock()
        existing = self._repository.get_catalog_vector_space_build_by_command_key(normalized_key)
        if existing is not None:
            response = self._vector_space_build_response(existing)
            space = self._repository.get_catalog_vector_space(
                embedding_model=command.embedding_model,
                embedding_dimension=command.embedding_dimension,
                adapter_version=command.adapter_version,
                retrieval_version=command.retrieval_version,
            )
            if (
                space is None or existing.vector_space_id != space.id
                or existing.requested_by != str(actor.id) or existing.reason != command.reason
                or existing.retrieval_version != command.retrieval_version
            ):
                raise CatalogVectorSpaceBuildConflict("idempotency key was reused for a different vector-space build")
            return response

        names = self._repository.list_current_eligible_catalog_search_names()
        if not names:
            raise CatalogVectorSpaceBuildConflict(
                "no eligible catalog search names are available; backfill the search index before creating a build"
            )
        space = self._repository.get_catalog_vector_space(
            embedding_model=command.embedding_model,
            embedding_dimension=command.embedding_dimension,
            adapter_version=command.adapter_version,
            retrieval_version=command.retrieval_version,
        )
        now = self._now()
        if space is None:
            space = self._repository.add_catalog_vector_space(CatalogVectorSpace(
                id=uuid.uuid4(), embedding_model=command.embedding_model,
                embedding_dimension=command.embedding_dimension,
                adapter_version=command.adapter_version, retrieval_version=command.retrieval_version, created_at=now,
            ))
        manifest = [
            {"publication_id": str(name.publication_id), "name_id": str(name.id),
             "search_version_id": str(name.search_version_id), "name_kind": name.name_kind}
            for name in names
        ]
        snapshot_hash = hashlib.sha256(
            json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        build = self._repository.add_catalog_vector_space_build(CatalogVectorSpaceBuild(
            id=uuid.uuid4(), vector_space_id=space.id, requested_by=str(actor.id),
            reason=command.reason, command_key=normalized_key, retrieval_version=command.retrieval_version, snapshot_manifest=manifest,
            snapshot_hash=snapshot_hash, expected_name_count=len(names), requested_at=now,
        ))
        # A vector space is intentionally reusable for its exact model/adapter/
        # retrieval identity.  A later build may extend the immutable snapshot,
        # but it must reuse existing per-name work rather than violate the
        # business-key uniqueness or enqueue a second provider charge.
        existing_job_keys = {
            (job.publication_id, job.name_id)
            for job in self._repository.list_catalog_embedding_jobs_for_vector_space(
                space.id, name_ids=[name.id for name in names]
            )
        }
        self._repository.add_catalog_embedding_jobs([
            CatalogEmbeddingJob(
                id=uuid.uuid4(), publication_id=name.publication_id, name_id=name.id,
                vector_space_id=space.id, status="pending", attempt_count=0,
                max_attempts=5, not_before=now, lease_owner=None, leased_at=None,
                lease_expires_at=None, last_error_code=None, created_at=now, updated_at=now,
            ) for name in names
            if (name.publication_id, name.id) not in existing_job_keys
        ])
        # Reusing a completed vector-space job must still yield independent
        # completion evidence for this *new* immutable manifest.  This is local
        # PostgreSQL reconciliation only: no Provider call and no pointer change.
        self._repository.reconcile_catalog_vector_space_build_completion(build=build, now=now)
        self._repository.add_audit_event(AdminAuditEvent(
            id=uuid.uuid4(), actor_identifier=str(actor.id), occurred_at=now,
            action="catalog.vector_space_build.create", object_type="catalog_vector_space_build",
            object_id=str(build.id), reason=command.reason, before_diff={},
            after_diff={"vector_space_id": str(space.id), "expected_name_count": len(names),
                        "snapshot_hash": snapshot_hash, "retrieval_version": command.retrieval_version},
            related_version=command.retrieval_version, command_key=f"vector-space-build-audit:{normalized_key}",
        ))
        try:
            self._commit()
        except Exception:
            self._rollback()
            raise
        return self._vector_space_build_response(build)


    def _vector_space_build_response(self, build: CatalogVectorSpaceBuild) -> CatalogVectorSpaceBuildResponse:
        name_ids = [uuid.UUID(item["name_id"]) for item in build.snapshot_manifest]
        jobs = self._repository.list_catalog_embedding_jobs_for_vector_space(build.vector_space_id, name_ids=name_ids)
        counts = self._embedding_job_counts(jobs)
        status: Literal["empty", "pending", "processing", "partial_failure", "ready"]
        if build.expected_name_count == 0:
            status = "empty"
        elif counts["failed_count"]:
            status = "partial_failure"
        elif counts["completed_count"] == build.expected_name_count:
            status = "ready"
        elif counts["processing_count"]:
            status = "processing"
        else:
            status = "pending"
        actual = self._repository.get_catalog_vector_space_by_id(build.vector_space_id)
        if actual is None:  # pragma: no cover - FK integrity protects this in PostgreSQL
            raise CatalogVectorSpaceBuildConflict("vector space is missing")
        return CatalogVectorSpaceBuildResponse(
            id=build.id, vector_space_id=build.vector_space_id,
            embedding_model=actual.embedding_model,
            embedding_dimension=cast(Literal[1024], actual.embedding_dimension),
            adapter_version=actual.adapter_version, retrieval_version=build.retrieval_version,
            snapshot_hash=build.snapshot_hash, expected_name_count=build.expected_name_count,
            pending_count=counts["pending_count"],
            failed_count=counts["failed_count"], completed_count=counts["completed_count"], status=status,
        )


    def list_catalog_vector_space_builds(self, *, actor_user_id: uuid.UUID) -> CatalogVectorSpaceBuildPageResponse:
        """Return operational counts only; manifests and provider data stay server-side."""

        self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        active_ids = {space.id for space in self._repository.list_active_catalog_vector_spaces()}
        return CatalogVectorSpaceBuildPageResponse(items=[
            self._vector_space_build_status(build, is_active=build.vector_space_id in active_ids)
            for build in self._repository.list_catalog_vector_space_builds()
        ])


    def get_catalog_vector_space_build_status(
        self, *, actor_user_id: uuid.UUID, build_id: uuid.UUID
    ) -> CatalogVectorSpaceBuildStatusResponse:
        self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        build = self._repository.get_catalog_vector_space_build_for_activation(build_id)
        if build is None:
            raise KeyError("vector-space build not found")
        active_ids = {space.id for space in self._repository.list_active_catalog_vector_spaces()}
        return self._vector_space_build_status(build, is_active=build.vector_space_id in active_ids)


    def _vector_space_build_status(
        self, build: CatalogVectorSpaceBuild, *, is_active: bool
    ) -> CatalogVectorSpaceBuildStatusResponse:
        response = self._vector_space_build_response(build)
        activation_ready = False
        if response.status == "ready":
            try:
                space = self._repository.get_catalog_vector_space_by_id(build.vector_space_id)
                if space is not None and all(getattr(space, field) == value for field, value in _FOOD_SEARCH_RELEASE_SPACE.items()):
                    self._load_food_search_release(None)
                    self._validate_activation_build(build=build, vector_space_id=build.vector_space_id)
                    activation_ready = True
            except CatalogVectorSpaceActivationConflict:
                # Do not reveal evaluator internals through a read endpoint.
                activation_ready = False
        return CatalogVectorSpaceBuildStatusResponse(
            **response.model_dump(), requested_at=build.requested_at,
            is_active=is_active, activation_ready=activation_ready,
        )


    def retry_catalog_vector_space_build(
        self, *, actor_user_id: uuid.UUID, build_id: uuid.UUID,
        command: CatalogVectorSpaceBuildRetryCommand, command_key: str,
    ) -> CatalogVectorSpaceBuildRetryResponse:
        """Retry only failed, budget-remaining jobs in one frozen build snapshot."""

        key = command_key.strip()
        if not key:
            raise CatalogVectorSpaceBuildConflict("an idempotency key is required")
        actor = self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        self._repository.acquire_catalog_vector_space_build_lock()
        build = self._repository.get_catalog_vector_space_build_for_activation(build_id)
        if build is None:
            raise KeyError("vector-space build not found")
        audit_key = f"vector-space-build-retry:{key}"
        existing = self._repository.get_audit_event_by_command_key(audit_key)
        if existing is not None:
            if (existing.action != "catalog.vector_space_build.retry" or existing.object_id != str(build.id)
                    or existing.actor_identifier != str(actor.id) or existing.reason != command.reason):
                raise CatalogVectorSpaceBuildConflict("idempotency key was reused for a different vector-space retry")
            status = self._vector_space_build_status(build, is_active=False)
            return CatalogVectorSpaceBuildRetryResponse(
                **status.model_dump(), reset_count=_diff_int(existing.after_diff, "reset_count")
            )
        name_ids = [uuid.UUID(item["name_id"]) for item in build.snapshot_manifest]
        jobs = self._repository.list_catalog_embedding_jobs_for_vector_space(build.vector_space_id, name_ids=name_ids)
        before = self._embedding_job_counts(jobs)
        now = self._now()
        retryable = [job for job in jobs if job.status == "failed" and job.attempt_count < job.max_attempts]
        for job in retryable:
            job.status, job.not_before = "pending", now
            job.lease_owner = job.leased_at = job.lease_expires_at = None
            job.last_error_code, job.updated_at = None, now
        after = self._embedding_job_counts(jobs)
        self._repository.add_audit_event(AdminAuditEvent(
            id=uuid.uuid4(), actor_identifier=str(actor.id), occurred_at=now,
            action="catalog.vector_space_build.retry", object_type="catalog_vector_space_build",
            object_id=str(build.id), reason=command.reason, before_diff=before,
            after_diff={**after, "reset_count": len(retryable)}, related_version=build.retrieval_version,
            command_key=audit_key,
        ))
        self._commit_catalog_mutation()
        status = self._vector_space_build_status(build, is_active=False)
        return CatalogVectorSpaceBuildRetryResponse(**status.model_dump(), reset_count=len(retryable))


    def activate_vector_space(
        self,
        *,
        actor_user_id: uuid.UUID,
        vector_space_id: uuid.UUID,
        build_id: uuid.UUID,
        reason: str,
        command_key: str,
        release_path: Path | None = None,
    ) -> CatalogVectorSpaceActivationApproval:
        """Atomically advance the search pointer only from independently stored proof.

        The CLI supplies identifiers and a file path, never a trusted PASS claim.
        Every mutable fact is re-read under the activation transaction; the frozen
        report, manifest, worker completion and live rows must agree before the
        pointer can move.
        """

        normalized_reason, normalized_key = reason.strip(), command_key.strip()
        if not normalized_reason or len(normalized_reason) > 500:
            raise CatalogVectorSpaceActivationConflict("a bounded approval reason is required")
        if not normalized_key or len(normalized_key) > 160:
            raise CatalogVectorSpaceActivationConflict("a bounded idempotency key is required")
        actor = self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        self._repository.acquire_catalog_vector_space_activation_lock()

        existing = self._repository.get_catalog_vector_space_activation_approval(normalized_key)
        audit_key = f"vector-space-activation-audit:{normalized_key}"
        if existing is not None:
            audit = self._repository.get_audit_event_by_command_key(audit_key)
            if (
                audit is None
                or existing.approver_identifier != str(actor.id)
                or existing.build_id != build_id
                or audit.action != "catalog.vector_space.activate"
                or audit.object_id != str(vector_space_id)
                or audit.reason != normalized_reason
            ):
                raise CatalogVectorSpaceActivationConflict("idempotency key was reused for a different activation")
            return existing

        release = self._load_food_search_release(release_path)
        space = self._repository.get_catalog_vector_space_by_id(vector_space_id)
        if space is None:
            raise CatalogVectorSpaceActivationConflict("target vector space is missing")
        if any(getattr(space, field) != value for field, value in _FOOD_SEARCH_RELEASE_SPACE.items()):
            raise CatalogVectorSpaceActivationConflict("target vector space does not match frozen release identity")

        build = self._repository.get_catalog_vector_space_build_for_activation(build_id)
        if build is None or build.vector_space_id != vector_space_id:
            raise CatalogVectorSpaceActivationConflict("target build does not belong to target vector space")
        self._validate_activation_build(build=build, vector_space_id=vector_space_id)

        now = self._now()
        input_hashes = release.get("input_hashes")
        if not isinstance(input_hashes, dict):
            raise CatalogVectorSpaceActivationConflict("release evidence is malformed")
        approval = CatalogVectorSpaceActivationApproval(
            id=uuid.uuid4(), build_id=build.id,
            release_hash=release["evidence_hash"],
            dataset_hash=str(input_hashes["dataset_sha256"]),
            code_hash=str(input_hashes["evaluator_sha256"]),
            retrieval_hash=str(input_hashes["search_policy_sha256"]),
            embedding_hash=self._activation_embedding_hash(space),
            approver_identifier=str(actor.id), approved_at=now, command_key=normalized_key,
        )
        self._repository.activate_catalog_vector_space(
            approval=approval, vector_space_id=vector_space_id, now=now
        )
        completion = self._repository.get_catalog_vector_space_build_completion(build.id)
        if completion is None:
            raise CatalogVectorSpaceActivationConflict("build completion is missing")
        self._repository.add_audit_event(AdminAuditEvent(
            id=uuid.uuid4(), actor_identifier=str(actor.id), occurred_at=now,
            action="catalog.vector_space.activate", object_type="catalog_vector_space",
            object_id=str(vector_space_id), reason=normalized_reason, before_diff={},
            after_diff={
                "build_id": str(build.id), "snapshot_hash": build.snapshot_hash,
                "completion_hash": completion.completion_hash,
                "release_hash": approval.release_hash,
            },
            related_version=space.retrieval_version, command_key=audit_key,
        ))
        try:
            self._commit()
        except Exception:
            self._rollback()
            raise
        return approval


    @staticmethod
    def _activation_embedding_hash(space: CatalogVectorSpace) -> str:
        payload = {
            "embedding_model": space.embedding_model,
            "embedding_dimension": space.embedding_dimension,
            "adapter_version": space.adapter_version,
            "retrieval_version": space.retrieval_version,
        }
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()


    @staticmethod
    def _food_search_release_path() -> Path:
        return Path(__file__).resolve().parents[2] / "evals" / "food_search" / "release.json"


    def _load_food_search_release(self, path: Path | None) -> dict[str, object]:
        """Validate committed activation evidence through the evaluator's strict contract.

        ``verify_release`` owns the release schema/evaluator versions and the
        source-hash binding.  Duplicating those checks here made the admin path
        drift from the evaluator after a contract version upgrade.
        """

        from evals.food_search.evaluate import EvaluationContractError, verify_release

        try:
            release = verify_release(path or self._food_search_release_path())
            return release
        except (EvaluationContractError, KeyError, TypeError) as error:
            raise CatalogVectorSpaceActivationConflict("release evidence is not activation-valid") from error


    def _validate_activation_build(self, *, build: CatalogVectorSpaceBuild, vector_space_id: uuid.UUID) -> None:
        manifest = build.snapshot_manifest
        if build.expected_name_count == 0 or not manifest:
            raise CatalogVectorSpaceActivationConflict("empty vector-space builds cannot be activated")
        serialized = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if len(manifest) != build.expected_name_count or hashlib.sha256(serialized).hexdigest() != build.snapshot_hash:
            raise CatalogVectorSpaceActivationConflict("immutable build manifest does not match its hash")
        try:
            manifest_keys = {
                (uuid.UUID(item["publication_id"]), uuid.UUID(item["name_id"]), uuid.UUID(item["search_version_id"]))
                for item in manifest
            }
        except (KeyError, TypeError, ValueError) as error:
            raise CatalogVectorSpaceActivationConflict("immutable build manifest is invalid") from error
        if len(manifest_keys) != build.expected_name_count:
            raise CatalogVectorSpaceActivationConflict("immutable build manifest contains duplicate entries")
        name_ids = [name_id for _, name_id, _ in manifest_keys]
        completion = self._repository.get_catalog_vector_space_build_completion(build.id)
        from app.nutrition.index_worker import completion_hash
        if (
            completion is None
            or completion.completed_name_count != build.expected_name_count
            or completion.completion_hash != completion_hash(snapshot_hash=build.snapshot_hash, manifest=manifest)
        ):
            raise CatalogVectorSpaceActivationConflict("separate build completion evidence is missing or mismatched")
        jobs = self._repository.list_catalog_embedding_jobs_for_vector_space(vector_space_id, name_ids=name_ids)
        if len(jobs) != build.expected_name_count or any(job.status != "completed" for job in jobs):
            raise CatalogVectorSpaceActivationConflict("target build has pending or failed embedding jobs")
        job_keys = set()
        for job in jobs:
            name = self._repository.get_catalog_search_name(job.name_id)
            if name is None:
                raise CatalogVectorSpaceActivationConflict("target build name is missing")
            job_keys.add((job.publication_id, job.name_id, name.search_version_id))
        if job_keys != manifest_keys:
            raise CatalogVectorSpaceActivationConflict("completed jobs do not exactly cover immutable build manifest")
        embeddings = self._repository.list_catalog_search_embeddings_for_vector_space(vector_space_id, name_ids=name_ids)
        if len(embeddings) != build.expected_name_count or any(item.status != "ready" for item in embeddings):
            raise CatalogVectorSpaceActivationConflict("target build does not have one ready embedding per manifest item")
        if {(item.publication_id, item.name_id) for item in embeddings} != {(publication_id, name_id) for publication_id, name_id, _ in manifest_keys}:
            raise CatalogVectorSpaceActivationConflict("ready embeddings do not exactly cover immutable build manifest")


    def retry_catalog_embedding_jobs(
        self,
        *,
        actor_user_id: uuid.UUID,
        publication_id: uuid.UUID,
        command: CatalogEmbeddingRetryCommand,
    ) -> CatalogEmbeddingRetryResponse:
        """Reset only finite-budget failed jobs in one locked, replay-safe batch."""

        actor = self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        self._repository.acquire_catalog_embedding_retry_lock(publication_id)
        publication = self._repository.get_catalog_publication(publication_id)
        if publication is None:
            raise KeyError("catalog publication not found")

        request_hash = self._embedding_retry_request_hash(
            actor_id=actor.id,
            publication_id=publication_id,
            command=command,
        )
        audit_key = self._embedding_retry_audit_key(
            publication_id=publication_id, idempotency_key=command.idempotency_key
        )
        existing = self._repository.get_audit_event_by_command_key(audit_key)
        if existing is not None:
            if (
                existing.action != "catalog.embedding_retry"
                or existing.object_type != "catalog_publication"
                or existing.object_id != str(publication_id)
                or existing.actor_identifier != str(actor.id)
                or existing.reason != command.reason
                or existing.related_version != request_hash
            ):
                raise CatalogEmbeddingRetryConflict(
                    "idempotency key was reused for a different embedding retry command"
                )
            return self._catalog_embedding_retry_response(
                publication_id, reset_count=_diff_int(existing.after_diff, "reset_count")
            )

        jobs = self._repository.list_catalog_embedding_jobs(
            publication_id, for_update=True
        )
        before = self._embedding_job_counts(jobs)
        now = self._now()
        retryable = [
            job
            for job in jobs
            if job.status == "failed" and job.attempt_count < job.max_attempts
        ]
        for job in retryable:
            job.status = "pending"
            job.not_before = now
            job.lease_owner = None
            job.leased_at = None
            job.lease_expires_at = None
            job.last_error_code = None
            job.updated_at = now
        after = self._embedding_job_counts(jobs)
        reset_count = len(retryable)
        self._repository.add_audit_event(
            AdminAuditEvent(
                id=uuid.uuid4(),
                actor_identifier=str(actor.id),
                occurred_at=now,
                action="catalog.embedding_retry",
                object_type="catalog_publication",
                object_id=str(publication_id),
                reason=command.reason,
                before_diff=before,
                after_diff={**after, "reset_count": reset_count},
                related_version=request_hash,
                command_key=audit_key,
            )
        )
        self._commit_catalog_mutation()
        return self._catalog_embedding_retry_response(
            publication_id, reset_count=reset_count
        )


    def _catalog_embedding_status(
        self, publication_id: uuid.UUID
    ) -> CatalogEmbeddingStatusResponse:
        jobs = self._repository.list_catalog_embedding_jobs(publication_id)
        counts = self._embedding_job_counts(jobs)
        return CatalogEmbeddingStatusResponse(
            publication_id=publication_id,
            status=self._embedding_aggregate_status(jobs),
            pending_count=counts["pending_count"],
            processing_count=counts["processing_count"],
            failed_count=counts["failed_count"],
            completed_count=counts["completed_count"],
            jobs=[self._embedding_job_response(job) for job in jobs],
        )


    def _catalog_embedding_retry_response(
        self, publication_id: uuid.UUID, *, reset_count: int
    ) -> CatalogEmbeddingRetryResponse:
        status = self._catalog_embedding_status(publication_id)
        return CatalogEmbeddingRetryResponse(
            **status.model_dump(), reset_count=reset_count
        )


    @staticmethod
    def _embedding_job_response(job: CatalogEmbeddingJob) -> CatalogEmbeddingJobResponse:
        return CatalogEmbeddingJobResponse(
            id=job.id,
            vector_space_id=job.vector_space_id,
            status=cast(Literal["pending", "leased", "completed", "failed"], job.status),
            attempt_count=job.attempt_count,
            max_attempts=job.max_attempts,
            last_error_code=job.last_error_code,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )


    @staticmethod
    def _embedding_job_counts(jobs: list[CatalogEmbeddingJob]) -> dict[str, int]:
        return {
            "pending_count": sum(job.status == "pending" for job in jobs),
            "processing_count": sum(job.status == "leased" for job in jobs),
            "failed_count": sum(job.status == "failed" for job in jobs),
            "completed_count": sum(job.status == "completed" for job in jobs),
        }


    @staticmethod
    def _embedding_aggregate_status(
        jobs: list[CatalogEmbeddingJob],
    ) -> Literal["pending", "processing", "partial_failure", "failed", "ready"]:
        if not jobs or all(job.status == "completed" for job in jobs):
            return "ready"
        has_completed = any(job.status == "completed" for job in jobs)
        has_failed = any(job.status == "failed" for job in jobs)
        if has_failed and (has_completed or any(job.status == "pending" for job in jobs)):
            return "partial_failure"
        if any(job.status == "leased" for job in jobs):
            return "processing"
        if any(job.status == "pending" for job in jobs):
            return "pending"
        return "failed"


    @staticmethod
    def _embedding_retry_audit_key(
        *, publication_id: uuid.UUID, idempotency_key: str
    ) -> str:
        material = f"catalog-embedding-retry:{publication_id}:{idempotency_key}"
        return f"embedding-retry-{hashlib.sha256(material.encode('utf-8')).hexdigest()}"


    @staticmethod
    def _embedding_retry_request_hash(
        *, actor_id: uuid.UUID,
        publication_id: uuid.UUID,
        command: CatalogEmbeddingRetryCommand,
    ) -> str:
        material = json.dumps(
            {
                "actor_id": str(actor_id),
                "publication_id": str(publication_id),
                "reason": command.reason,
                "idempotency_key": command.idempotency_key,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(material.encode("utf-8")).hexdigest()
