"""Stable public errors shared by admin use cases."""

from __future__ import annotations














from app.agent.service import AgentRuntimeAdmissionDenied









class AdminPermissionDenied(PermissionError):
    """Authenticated users without the current database role cannot continue."""


class AdminRoleChangeDenied(ValueError):
    """A role mutation did not meet the explicit CLI-only safety policy."""


class AdminAuditCursorInvalid(ValueError):
    """A client-supplied cursor failed its integrity or shape validation."""


class CatalogDraftConflict(ValueError):
    """A stale revision or incompatible idempotency replay cannot overwrite a draft."""


CatalogEmbeddingRetryConflict = CatalogDraftConflict


CatalogVectorSpaceBuildConflict = CatalogDraftConflict


CatalogVectorSpaceActivationConflict = CatalogDraftConflict


CatalogRelationEvidenceConflict = CatalogDraftConflict


RecipeCandidateConflict = CatalogDraftConflict


class RuntimeConfigConflict(ValueError):
    """A configuration idempotency key was reused for a different command."""


class AdminRunCursorInvalid(ValueError):
    """A supplied run cursor did not pass integrity or shape validation."""


RuntimeAdmissionDenied = AgentRuntimeAdmissionDenied
