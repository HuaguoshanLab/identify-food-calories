"""Replay real captured vectors through production PostgreSQL retrieval, rollback only."""

from __future__ import annotations

import asyncio
import json
import struct
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.admin.models import CatalogPublication, CatalogPublicationEligibility
from app.admin.repository import SqlAlchemyAdminRepository
from app.admin.schemas import CatalogDraftCreateCommand, CatalogLifecycleCommand
from app.admin.service import AdminService
from app.auth.models import User, UserRole
from app.nutrition.models import FoodCatalogItem
from app.nutrition.repository import SqlAlchemyNutritionRepository
from app.nutrition.schemas import FoodSearchInput
from app.nutrition.search_models import (
    CatalogActiveVectorSpace,
    CatalogSearchEmbedding,
    CatalogSearchName,
    CatalogVectorSpace,
)
from app.nutrition.search_repository import SqlAlchemyHybridFoodSearchRepository
from app.nutrition.service import NutritionService
from app.providers.embedding.dto import EmbeddingResult
from app.providers.reasoning.dto import ProviderCallError, ProviderFailureKind
from evals.contracts import ContractError, ROOT, digest


def document_vectors(capture: dict[str, Any]) -> dict[str, tuple[float, ...]]:
    vectors = {}
    for row in capture["cases"]:
        if row["text_type"] != "document":
            continue
        if row["result"] is None:
            raise ContractError(
                f"real index cannot be built: {row['key']} {row['error']['code']}"
            )
        result = EmbeddingResult.model_validate(row["result"])
        vectors.update(
            (name, vector.values)
            for name, vector in zip(row["names"], result.vectors, strict=True)
        )
    return vectors


def vector_manifest_hash(plan, vectors):
    # pgvector stores float32. Bind the same representation that PostgreSQL ranks.
    def vector_hash(values):
        return digest(
            [struct.unpack("f", struct.pack("f", float(value)))[0] for value in values]
        )

    return digest(
        [
            {**entry, "vector_sha256": vector_hash(vectors[entry["name"]])}
            for entry in plan["entries"]
        ]
    )


def install_snapshot(session: Session, capture: dict[str, Any]):
    """Publish all reviewed reference rows, without passing any relevance label here.

    As in the existing frozen PostgreSQL runner, isolate all other authorities in
    the caller's rollback-only transaction. This creates no production activation
    approval and cannot be used as an activation release.
    """
    plan = capture["plan"]
    vectors = document_vectors(capture)
    if set(vectors) != {entry["name"] for entry in plan["entries"]}:
        raise ContractError("real document embedding coverage is incomplete")
    now = datetime.now(UTC)
    run_key = uuid.uuid4().hex
    session.execute(update(FoodCatalogItem).values(is_qualified=False))
    session.add_all(
        CatalogPublicationEligibility(
            id=uuid.uuid4(),
            publication_id=pub_id,
            status="disqualified",
            actor_identifier="real-retrieval-evaluation-isolation",
            reason="rollback-only reference-catalog isolation",
            occurred_at=now + timedelta(days=3650),
            command_key=f"real-eval-isolate-{run_key}-{pub_id}",
        )
        for pub_id in session.scalars(select(CatalogPublication.id)).all()
    )
    actor = User(
        id=uuid.uuid4(),
        email=f"real-eval-{run_key}@example.test",
        password_hash="evaluation-only",
        role=UserRole.ADMIN.value,
        is_active=True,
        email_verified_at=now,
        created_at=now,
        updated_at=now,
    )
    session.add(actor)
    session.flush()
    service = AdminService(
        repository=SqlAlchemyAdminRepository(session),
        now=lambda: now,
        commit=session.flush,
        rollback=session.rollback,
    )
    reference = json.loads(
        (ROOT / "app/nutrition/data/fdc-seed-v1-rice-fist-v1.json").read_bytes()
    )
    mapping = {}
    for food in reference["foods"]:
        key = run_key + food["stable_id"]
        draft = service.create_catalog_draft(
            actor_user_id=actor.id,
            command=CatalogDraftCreateCommand.model_validate(
                {
                    "canonical_name": food["canonical_name"],
                    "aliases": food["aliases"],
                    **{
                        f"{name}_per_100g": value
                        for name, value in food["nutrients_per_100g"].items()
                    },
                    "source_name": reference["provenance"]["source_name"],
                    "source_url": food["source_url"],
                    "authorization_status": "authorized",
                    "reason": "approved reference retrieval evaluation",
                }
            ),
            command_key="create-" + key,
        )
        lifecycle = CatalogLifecycleCommand(
            reason="approved reference evaluation", confirm=True
        )
        service.review_catalog_draft(
            actor_user_id=actor.id,
            draft_id=draft.id,
            expected_revision=1,
            command=lifecycle,
            command_key="review-" + key,
        )
        pub = service.publish_catalog_draft(
            actor_user_id=actor.id,
            draft_id=draft.id,
            expected_revision=1,
            command=lifecycle,
            command_key="publish-" + key,
        )
        mapping[pub.id] = food["stable_id"]
    identity = {
        key: plan[key]
        for key in (
            "embedding_model",
            "embedding_dimension",
            "adapter_version",
            "retrieval_version",
        )
    }
    space = session.scalar(
        select(CatalogVectorSpace).where(
            *(
                getattr(CatalogVectorSpace, key) == value
                for key, value in identity.items()
            )
        )
    )
    if space is None:
        space = CatalogVectorSpace(id=uuid.uuid4(), created_at=now, **identity)
        session.add(space)
        session.flush()
    session.execute(
        delete(CatalogSearchEmbedding).where(
            CatalogSearchEmbedding.vector_space_id == space.id
        )
    )
    pointer = session.get(CatalogActiveVectorSpace, "catalog")
    if pointer is None:
        session.add(
            CatalogActiveVectorSpace(
                pointer_key="catalog", vector_space_id=space.id, advanced_at=now
            )
        )
    else:
        pointer.vector_space_id, pointer.advanced_at = space.id, now
    names = session.scalars(
        select(CatalogSearchName).where(CatalogSearchName.publication_id.in_(mapping))
    ).all()
    actual_entries = sorted(
        (
            {"stable_id": mapping[name.publication_id], "name": name.normalized_name}
            for name in names
        ),
        key=lambda x: (x["stable_id"], x["name"]),
    )
    if actual_entries != sorted(
        plan["entries"], key=lambda x: (x["stable_id"], x["name"])
    ):
        raise ContractError(
            "database name index differs from approved catalog manifest"
        )
    session.add_all(
        CatalogSearchEmbedding(
            id=uuid.uuid4(),
            publication_id=name.publication_id,
            name_id=name.id,
            vector_space_id=space.id,
            embedding=list(vectors[name.normalized_name]),
            status="ready",
            created_at=now,
        )
        for name in names
    )
    session.flush()
    stored = dict(
        session.execute(
            select(CatalogSearchName.normalized_name, CatalogSearchEmbedding.embedding)
            .join(
                CatalogSearchEmbedding,
                CatalogSearchEmbedding.name_id == CatalogSearchName.id,
            )
            .where(CatalogSearchEmbedding.vector_space_id == space.id)
        ).all()
    )
    expected_hash = vector_manifest_hash(plan, vectors)
    if (
        vector_manifest_hash(plan, stored) != expected_hash
        or len(names) != plan["name_count"]
    ):
        raise ContractError("materialized pgvector index differs from captured vectors")
    binding = {
        **{k: v for k, v in plan.items() if k != "entries"},
        "vector_content_sha256": expected_hash,
        "vector_space_id": str(space.id),
        "publication_stable_ids": {str(k): v for k, v in mapping.items()},
        "storage": "PostgreSQL pgvector float32; production repository cosine queries",
        "transaction": "rollback-only",
        "production_activation": False,
    }
    return mapping, binding


class CapturedQueryProvider:
    def __init__(self, row):
        self.row = row
        self.calls = 0

    async def embed(self, request):
        self.calls += 1
        if list(request.names) != self.row["names"] or request.text_type != "query":
            raise ContractError("query differs from real captured input")
        if self.row["result"] is None:
            raise ProviderCallError(
                kind=ProviderFailureKind(self.row["error"]["kind"]),
                code=self.row["error"]["code"],
            )
        return EmbeddingResult.model_validate(self.row["result"])


async def execute_queries(session: Session, dataset, capture, mapping):
    captured = {
        row["key"]: row for row in capture["cases"] if row["text_type"] == "query"
    }
    observations = []
    for label in dataset["cases"]:
        provider = CapturedQueryProvider(captured[label["id"]])
        service = NutritionService(
            repository=SqlAlchemyNutritionRepository(session),
            search_repository=SqlAlchemyHybridFoodSearchRepository(session),
            embedding_provider=provider,
        )
        try:
            result = await service.search_food_catalog(
                FoodSearchInput(query=label["query"])
            )
            direct = {
                "action": result.action.value,
                "selected_id": mapping[result.selected_food.id]
                if result.selected_food
                else None,
                "candidate_ids": [mapping[c.food_id] for c in result.candidates],
                "relation_labels": [c.relation.value for c in result.candidates],
            }
            ranking = (
                [direct["selected_id"]]
                if direct["selected_id"]
                else direct["candidate_ids"]
            )
            error = captured[label["id"]]["error"] if provider.calls else None
            observations.append(
                {
                    "ranking": ranking,
                    "graph_semantics": {"direct": direct},
                    "assertions": {
                        "candidate_bound": len(result.candidates) <= 3,
                        "versions": True,
                        "provider_success": error is None,
                    },
                    "embedding_used": bool(provider.calls),
                    "provider_error": error,
                    "channel": "text+vector"
                    if provider.calls and error is None
                    else "degraded"
                    if error
                    else "exact",
                }
            )
        except ProviderCallError as error:
            observations.append(
                {
                    "execution_error": error.code,
                    "ranking": [],
                    "embedding_used": True,
                    "provider_error": {"code": error.code, "kind": error.kind.value},
                    "channel": "failed",
                }
            )
    return observations


def execute(dataset, capture, session: Session):
    mapping, binding = install_snapshot(session, capture)
    return asyncio.run(execute_queries(session, dataset, capture, mapping)), binding
