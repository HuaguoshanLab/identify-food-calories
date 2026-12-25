"""Remove food administration. Restore a pre-upgrade backup for historical catalog data."""

from pathlib import Path

from alembic import op

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A single explicit statement handles mutual references. No CASCADE into user tables.
    op.execute("""
        DROP TABLE
            catalog_active_publications,
            catalog_active_vector_spaces,
            catalog_draft_change_sets,
            catalog_draft_reviews,
            catalog_draft_revisions,
            catalog_drafts,
            catalog_embedding_jobs,
            catalog_embedding_retry_commands,
            catalog_publication_eligibilities,
            catalog_publications,
            catalog_search_embeddings,
            catalog_search_names,
            catalog_search_relation_evidence,
            catalog_search_versions,
            catalog_vector_space_activation_approvals,
            catalog_vector_space_build_completions,
            catalog_vector_space_builds,
            catalog_vector_spaces,
            controlled_recipe_ingredients,
            controlled_recipes,
            embedding_provider_period_budgets,
            food_catalog_aliases,
            food_catalog_items,
            food_catalog_portions,
            managed_recipe_candidates,
            nutrition_catalog_versions,
            nutrition_catalogs,
            nutrition_knowledge_embeddings,
            nutrition_sources
    """)


def downgrade() -> None:
    # Restore structure for prior application versions. Old rows require a backup.
    ddl = Path(__file__).parents[1] / "0036_restore_empty_catalog.sql"
    op.get_bind().exec_driver_sql(ddl.read_text(encoding="utf-8"), execution_options={"no_parameters": True})
