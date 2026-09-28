"""Bounded, single-scan catalog reuse with a fresh eligibility check before return."""

import uuid
from typing import Protocol

from app.nutrition.ports import NutritionRepository
from app.nutrition.schemas import QualifiedFood

FoodIdentity = tuple[uuid.UUID, str]


class BatchNutritionRepository(NutritionRepository, Protocol):
    def get_qualified_foods(self, identities: tuple[FoodIdentity, ...]) -> dict[FoodIdentity, QualifiedFood]: ...


class NutritionScanSnapshot:
    def __init__(self, repository: BatchNutritionRepository) -> None:
        self._repository = repository
        self._foods: dict[FoodIdentity, QualifiedFood | None] = {}
        self._used: set[FoodIdentity] = set()

    def clear(self) -> None:
        self._foods.clear()
        self._used.clear()

    def prefetch(self, identities: tuple[FoodIdentity, ...]) -> None:
        missing = tuple(dict.fromkeys(identity for identity in identities if identity not in self._foods))
        for start in range(0, len(missing), 128):
            batch = missing[start:start + 128]
            found = self._repository.get_qualified_foods(batch)
            self._foods.update((identity, found.get(identity)) for identity in batch)

    def get_qualified_food(self, *, food_id: uuid.UUID, catalog_version: str) -> QualifiedFood | None:
        identity = (food_id, catalog_version)
        self.prefetch((identity,))
        self._used.add(identity)
        return self._foods[identity]

    def search_qualified_foods(self, *, normalized_query: str, limit: int) -> list[QualifiedFood]:
        return self._repository.search_qualified_foods(normalized_query=normalized_query, limit=limit)

    def is_current(self) -> bool:
        identities = tuple(self._used)
        for start in range(0, len(identities), 128):
            batch = identities[start:start + 128]
            fresh = self._repository.get_qualified_foods(batch)
            if any(fresh.get(identity) != self._foods[identity] for identity in batch):
                return False
        return True
