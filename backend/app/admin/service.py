"""Backward-compatible admin facade assembled from domain-specific use cases.

All capabilities share one repository and unit-of-work base. They do not override
one another, so RBAC, audit and transaction behavior remain identical for callers.
"""

from app.admin.service_access import AdminAccessService
from app.admin.service_runtime import AdminRuntimeService
from app.admin.service_recipes import AdminRecipeService
from app.admin.service_reporting import AdminReportingService
from app.admin.service_vectors import AdminVectorService
from app.admin.service_catalog import AdminCatalogService

from app.admin.errors import (
    AdminPermissionDenied as AdminPermissionDenied,
    AdminRoleChangeDenied as AdminRoleChangeDenied,
    AdminAuditCursorInvalid as AdminAuditCursorInvalid,
    CatalogDraftConflict as CatalogDraftConflict,
    CatalogEmbeddingRetryConflict as CatalogEmbeddingRetryConflict,
    CatalogVectorSpaceBuildConflict as CatalogVectorSpaceBuildConflict,
    CatalogVectorSpaceActivationConflict as CatalogVectorSpaceActivationConflict,
    CatalogRelationEvidenceConflict as CatalogRelationEvidenceConflict,
    RecipeCandidateConflict as RecipeCandidateConflict,
    RuntimeConfigConflict as RuntimeConfigConflict,
    AdminRunCursorInvalid as AdminRunCursorInvalid,
    RuntimeAdmissionDenied as RuntimeAdmissionDenied,
)


class AdminService(
    AdminAccessService,
    AdminRuntimeService,
    AdminRecipeService,
    AdminReportingService,
    AdminVectorService,
    AdminCatalogService,
):
    """Public entry point preserving existing API, CLI and tool contracts."""
