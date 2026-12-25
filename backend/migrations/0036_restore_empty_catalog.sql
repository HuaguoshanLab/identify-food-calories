-- Schema only, generated from migration 0035 on an empty database.
CREATE TABLE public.catalog_active_publications (
    draft_id uuid NOT NULL,
    publication_id uuid NOT NULL,
    advanced_at timestamp with time zone NOT NULL
);
CREATE TABLE public.catalog_active_vector_spaces (
    pointer_key character varying(32) NOT NULL,
    vector_space_id uuid NOT NULL,
    advanced_at timestamp with time zone NOT NULL,
    CONSTRAINT ck_catalog_active_vector_spaces_singleton CHECK (((pointer_key)::text = 'catalog'::text))
);
CREATE TABLE public.catalog_draft_change_sets (
    id uuid NOT NULL,
    draft_id uuid NOT NULL,
    actor_identifier character varying(320) NOT NULL,
    occurred_at timestamp with time zone NOT NULL,
    reason character varying(500) NOT NULL,
    command_key character varying(160) NOT NULL,
    request_hash character varying(64) NOT NULL,
    revision_before integer NOT NULL,
    revision_after integer NOT NULL,
    before_diff json NOT NULL,
    after_diff json NOT NULL,
    CONSTRAINT ck_catalog_draft_changes_actor CHECK ((((actor_identifier)::text = btrim((actor_identifier)::text)) AND ((actor_identifier)::text <> ''::text))),
    CONSTRAINT ck_catalog_draft_changes_command CHECK ((((command_key)::text = btrim((command_key)::text)) AND ((command_key)::text <> ''::text))),
    CONSTRAINT ck_catalog_draft_changes_reason CHECK ((((reason)::text = btrim((reason)::text)) AND ((reason)::text <> ''::text))),
    CONSTRAINT ck_catalog_draft_changes_revision CHECK (((revision_before >= 0) AND (revision_after > revision_before)))
);
CREATE TABLE public.catalog_draft_reviews (
    id uuid NOT NULL,
    draft_id uuid NOT NULL,
    draft_revision integer NOT NULL,
    snapshot json NOT NULL,
    content_hash character varying(64) NOT NULL,
    actor_identifier character varying(320) NOT NULL,
    reason character varying(500) NOT NULL,
    command_key character varying(160) NOT NULL,
    reviewed_at timestamp with time zone NOT NULL,
    CONSTRAINT ck_catalog_draft_reviews_revision_positive CHECK ((draft_revision > 0))
);
CREATE TABLE public.catalog_draft_revisions (
    id uuid NOT NULL,
    draft_id uuid NOT NULL,
    change_set_id uuid NOT NULL,
    revision integer NOT NULL,
    snapshot json NOT NULL,
    created_at timestamp with time zone NOT NULL,
    CONSTRAINT ck_catalog_draft_revisions_positive CHECK ((revision > 0))
);
CREATE TABLE public.catalog_drafts (
    id uuid NOT NULL,
    canonical_name character varying(200) NOT NULL,
    aliases json NOT NULL,
    energy_kcal_per_100g numeric(14,6) NOT NULL,
    protein_g_per_100g numeric(14,6) NOT NULL,
    fat_g_per_100g numeric(14,6) NOT NULL,
    carbohydrate_g_per_100g numeric(14,6) NOT NULL,
    source_name character varying(120) NOT NULL,
    source_url character varying(500) NOT NULL,
    authorization_status character varying(16) NOT NULL,
    revision integer NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    CONSTRAINT ck_catalog_drafts_authorization CHECK (((authorization_status)::text = ANY ((ARRAY['authorized'::character varying, 'pending'::character varying, 'revoked'::character varying])::text[]))),
    CONSTRAINT ck_catalog_drafts_name CHECK ((((canonical_name)::text = btrim((canonical_name)::text)) AND ((canonical_name)::text <> ''::text))),
    CONSTRAINT ck_catalog_drafts_nutrients_nonnegative CHECK (((energy_kcal_per_100g >= (0)::numeric) AND (protein_g_per_100g >= (0)::numeric) AND (fat_g_per_100g >= (0)::numeric) AND (carbohydrate_g_per_100g >= (0)::numeric))),
    CONSTRAINT ck_catalog_drafts_revision_positive CHECK ((revision > 0)),
    CONSTRAINT ck_catalog_drafts_source_name CHECK ((((source_name)::text = btrim((source_name)::text)) AND ((source_name)::text <> ''::text))),
    CONSTRAINT ck_catalog_drafts_source_url_https CHECK (((source_url)::text ~~ 'https://%'::text))
);
CREATE TABLE public.catalog_embedding_jobs (
    id uuid NOT NULL,
    publication_id uuid NOT NULL,
    name_id uuid NOT NULL,
    vector_space_id uuid NOT NULL,
    status character varying(16) NOT NULL,
    attempt_count integer NOT NULL,
    max_attempts integer NOT NULL,
    not_before timestamp with time zone NOT NULL,
    lease_owner character varying(160),
    leased_at timestamp with time zone,
    lease_expires_at timestamp with time zone,
    last_error_code character varying(80),
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    CONSTRAINT ck_catalog_embedding_jobs_attempt_nonnegative CHECK ((attempt_count >= 0)),
    CONSTRAINT ck_catalog_embedding_jobs_finite_attempts CHECK (((max_attempts > 0) AND (attempt_count <= max_attempts))),
    CONSTRAINT ck_catalog_embedding_jobs_status CHECK (((status)::text = ANY ((ARRAY['pending'::character varying, 'leased'::character varying, 'completed'::character varying, 'failed'::character varying])::text[])))
);
CREATE TABLE public.catalog_embedding_retry_commands (
    id uuid NOT NULL,
    publication_id uuid NOT NULL,
    name_id uuid NOT NULL,
    vector_space_id uuid NOT NULL,
    actor_identifier character varying(320) NOT NULL,
    reason character varying(500) NOT NULL,
    command_key character varying(160) NOT NULL,
    requested_at timestamp with time zone NOT NULL
);
CREATE TABLE public.catalog_publication_eligibilities (
    id uuid NOT NULL,
    publication_id uuid NOT NULL,
    status character varying(16) NOT NULL,
    actor_identifier character varying(320) NOT NULL,
    reason character varying(500) NOT NULL,
    command_key character varying(160) NOT NULL,
    occurred_at timestamp with time zone NOT NULL,
    CONSTRAINT ck_catalog_publication_eligibilities_reason CHECK ((((reason)::text = btrim((reason)::text)) AND ((reason)::text <> ''::text))),
    CONSTRAINT ck_catalog_publication_eligibilities_status CHECK (((status)::text = ANY ((ARRAY['eligible'::character varying, 'disqualified'::character varying])::text[])))
);
CREATE TABLE public.catalog_publications (
    id uuid NOT NULL,
    draft_id uuid NOT NULL,
    review_id uuid NOT NULL,
    draft_revision integer NOT NULL,
    snapshot json NOT NULL,
    content_hash character varying(64) NOT NULL,
    actor_identifier character varying(320) NOT NULL,
    reason character varying(500) NOT NULL,
    command_key character varying(160) NOT NULL,
    published_at timestamp with time zone NOT NULL,
    CONSTRAINT ck_catalog_publications_revision_positive CHECK ((draft_revision > 0))
);
CREATE TABLE public.catalog_search_embeddings (
    id uuid NOT NULL,
    publication_id uuid NOT NULL,
    name_id uuid NOT NULL,
    vector_space_id uuid NOT NULL,
    embedding public.vector(1024) NOT NULL,
    status character varying(16) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    CONSTRAINT ck_catalog_search_embeddings_status CHECK (((status)::text = 'ready'::text))
);
CREATE TABLE public.catalog_search_names (
    id uuid NOT NULL,
    publication_id uuid NOT NULL,
    search_version_id uuid NOT NULL,
    display_name character varying(200) NOT NULL,
    normalized_name character varying(200) NOT NULL,
    name_kind character varying(24) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    CONSTRAINT ck_catalog_search_names_display CHECK ((((display_name)::text = btrim((display_name)::text)) AND ((display_name)::text <> ''::text))),
    CONSTRAINT ck_catalog_search_names_kind CHECK (((name_kind)::text = ANY ((ARRAY['canonical'::character varying, 'controlled_alias'::character varying])::text[]))),
    CONSTRAINT ck_catalog_search_names_normalized CHECK ((((normalized_name)::text = btrim((normalized_name)::text)) AND ((normalized_name)::text <> ''::text)))
);
CREATE TABLE public.catalog_search_relation_evidence (
    id uuid NOT NULL,
    source_name_id uuid NOT NULL,
    target_name_id uuid NOT NULL,
    relation character varying(40) NOT NULL,
    status character varying(16) NOT NULL,
    actor_identifier character varying(320) NOT NULL,
    reason character varying(500) NOT NULL,
    command_key character varying(160) NOT NULL,
    occurred_at timestamp with time zone NOT NULL,
    CONSTRAINT ck_catalog_search_relation_evidence_distinct_names CHECK ((source_name_id <> target_name_id)),
    CONSTRAINT ck_catalog_search_relation_evidence_relation CHECK (((relation)::text = ANY ((ARRAY['name_variant'::character varying, 'regional_preparation_variant'::character varying, 'same_category_food'::character varying])::text[]))),
    CONSTRAINT ck_catalog_search_relation_evidence_status CHECK (((status)::text = ANY ((ARRAY['active'::character varying, 'revoked'::character varying])::text[])))
);
CREATE TABLE public.catalog_search_versions (
    id uuid NOT NULL,
    publication_id uuid NOT NULL,
    content_hash character varying(64) NOT NULL,
    created_at timestamp with time zone NOT NULL
);
CREATE TABLE public.catalog_vector_space_activation_approvals (
    id uuid NOT NULL,
    build_id uuid NOT NULL,
    release_hash character varying(64) NOT NULL,
    dataset_hash character varying(64) NOT NULL,
    code_hash character varying(64) NOT NULL,
    retrieval_hash character varying(64) NOT NULL,
    embedding_hash character varying(64) NOT NULL,
    approver_identifier character varying(320) NOT NULL,
    approved_at timestamp with time zone NOT NULL,
    command_key character varying(160) NOT NULL
);
CREATE TABLE public.catalog_vector_space_build_completions (
    id uuid NOT NULL,
    build_id uuid NOT NULL,
    completed_name_count integer NOT NULL,
    completion_hash character varying(64) NOT NULL,
    completed_at timestamp with time zone NOT NULL,
    CONSTRAINT ck_catalog_vector_space_build_completions_count CHECK ((completed_name_count >= 0))
);
CREATE TABLE public.catalog_vector_space_builds (
    id uuid NOT NULL,
    vector_space_id uuid NOT NULL,
    requested_by character varying(320) NOT NULL,
    reason character varying(500) NOT NULL,
    command_key character varying(160) NOT NULL,
    snapshot_manifest json NOT NULL,
    snapshot_hash character varying(64) NOT NULL,
    expected_name_count integer NOT NULL,
    requested_at timestamp with time zone NOT NULL,
    retrieval_version character varying(80) NOT NULL,
    CONSTRAINT ck_catalog_vector_space_builds_expected_count CHECK ((expected_name_count >= 0)),
    CONSTRAINT ck_catalog_vector_space_builds_retrieval CHECK ((((retrieval_version)::text = btrim((retrieval_version)::text)) AND ((retrieval_version)::text <> ''::text)))
);
CREATE TABLE public.catalog_vector_spaces (
    id uuid NOT NULL,
    embedding_model character varying(120) NOT NULL,
    embedding_dimension integer NOT NULL,
    adapter_version character varying(80) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    retrieval_version character varying(80) NOT NULL,
    CONSTRAINT ck_catalog_vector_spaces_adapter CHECK ((((adapter_version)::text = btrim((adapter_version)::text)) AND ((adapter_version)::text <> ''::text))),
    CONSTRAINT ck_catalog_vector_spaces_dimension CHECK ((embedding_dimension = 1024)),
    CONSTRAINT ck_catalog_vector_spaces_model CHECK ((((embedding_model)::text = btrim((embedding_model)::text)) AND ((embedding_model)::text <> ''::text))),
    CONSTRAINT ck_catalog_vector_spaces_retrieval CHECK ((((retrieval_version)::text = btrim((retrieval_version)::text)) AND ((retrieval_version)::text <> ''::text)))
);
CREATE TABLE public.controlled_recipe_ingredients (
    id uuid NOT NULL,
    recipe_id uuid NOT NULL,
    food_catalog_item_id uuid NOT NULL,
    catalog_version character varying(80) NOT NULL,
    "position" integer NOT NULL,
    grams numeric(14,6) NOT NULL,
    portion_description character varying(120) NOT NULL,
    CONSTRAINT ck_controlled_recipe_ingredients_catalog_version CHECK ((((catalog_version)::text = btrim((catalog_version)::text)) AND ((catalog_version)::text <> ''::text))),
    CONSTRAINT ck_controlled_recipe_ingredients_grams_positive CHECK ((grams > (0)::numeric)),
    CONSTRAINT ck_controlled_recipe_ingredients_portion_description CHECK ((((portion_description)::text = btrim((portion_description)::text)) AND ((portion_description)::text <> ''::text))),
    CONSTRAINT ck_controlled_recipe_ingredients_position CHECK (("position" >= 0))
);
CREATE TABLE public.controlled_recipes (
    id uuid NOT NULL,
    stable_id character varying(120) NOT NULL,
    display_name character varying(200) NOT NULL,
    recipe_version character varying(80) NOT NULL,
    catalog_version_id uuid NOT NULL,
    catalog_version character varying(80) NOT NULL,
    meal_slot character varying(16) NOT NULL,
    portion_description character varying(120) NOT NULL,
    portion_grams numeric(14,6) NOT NULL,
    method_tags text NOT NULL,
    flavour_tags text NOT NULL,
    source_kind character varying(32) NOT NULL,
    source_reference text NOT NULL,
    license_name character varying(80) NOT NULL,
    audit_status character varying(24) NOT NULL,
    audited_at timestamp with time zone NOT NULL,
    audited_by_role character varying(48) NOT NULL,
    audit_version character varying(80) NOT NULL,
    is_active boolean NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    CONSTRAINT ck_controlled_recipes_audit_status CHECK (((audit_status)::text = 'approved'::text)),
    CONSTRAINT ck_controlled_recipes_audit_version CHECK ((((audit_version)::text = btrim((audit_version)::text)) AND ((audit_version)::text <> ''::text))),
    CONSTRAINT ck_controlled_recipes_auditor_role CHECK (((audited_by_role)::text = 'nutrition_catalog_reviewer'::text)),
    CONSTRAINT ck_controlled_recipes_catalog_version CHECK ((((catalog_version)::text = btrim((catalog_version)::text)) AND ((catalog_version)::text <> ''::text))),
    CONSTRAINT ck_controlled_recipes_display_name CHECK ((((display_name)::text = btrim((display_name)::text)) AND ((display_name)::text <> ''::text))),
    CONSTRAINT ck_controlled_recipes_flavour_tags CHECK (((flavour_tags = btrim(flavour_tags)) AND (flavour_tags <> ''::text))),
    CONSTRAINT ck_controlled_recipes_license CHECK (((license_name)::text = 'LicenseRef-Project-Authored-v1'::text)),
    CONSTRAINT ck_controlled_recipes_meal_slot CHECK (((meal_slot)::text = ANY ((ARRAY['breakfast'::character varying, 'lunch'::character varying, 'dinner'::character varying])::text[]))),
    CONSTRAINT ck_controlled_recipes_method_tags CHECK (((method_tags = btrim(method_tags)) AND (method_tags <> ''::text))),
    CONSTRAINT ck_controlled_recipes_portion_description CHECK ((((portion_description)::text = btrim((portion_description)::text)) AND ((portion_description)::text <> ''::text))),
    CONSTRAINT ck_controlled_recipes_portion_grams_positive CHECK ((portion_grams > (0)::numeric)),
    CONSTRAINT ck_controlled_recipes_project_authored CHECK (((source_kind)::text = 'project_authored'::text)),
    CONSTRAINT ck_controlled_recipes_recipe_version CHECK ((((recipe_version)::text = btrim((recipe_version)::text)) AND ((recipe_version)::text <> ''::text))),
    CONSTRAINT ck_controlled_recipes_source_reference CHECK (((source_reference = btrim(source_reference)) AND (source_reference <> ''::text))),
    CONSTRAINT ck_controlled_recipes_stable_id CHECK ((((stable_id)::text = btrim((stable_id)::text)) AND ((stable_id)::text <> ''::text)))
);
CREATE TABLE public.embedding_provider_period_budgets (
    period_key character varying(7) NOT NULL,
    reserved_cny numeric(18,8) NOT NULL,
    spent_cny numeric(18,8) NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    CONSTRAINT ck_embedding_provider_period_budgets_key CHECK (((period_key)::text ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'::text)),
    CONSTRAINT ck_embedding_provider_period_budgets_reserved CHECK ((reserved_cny >= (0)::numeric)),
    CONSTRAINT ck_embedding_provider_period_budgets_spent CHECK ((spent_cny >= (0)::numeric))
);
CREATE TABLE public.food_catalog_aliases (
    id uuid NOT NULL,
    food_id uuid NOT NULL,
    alias character varying(200) NOT NULL,
    normalized_alias character varying(200) NOT NULL,
    is_controlled boolean NOT NULL,
    CONSTRAINT ck_food_catalog_aliases_alias CHECK ((((alias)::text = btrim((alias)::text)) AND ((alias)::text <> ''::text))),
    CONSTRAINT ck_food_catalog_aliases_normalized_alias CHECK ((((normalized_alias)::text = btrim((normalized_alias)::text)) AND ((normalized_alias)::text <> ''::text)))
);
CREATE TABLE public.food_catalog_items (
    id uuid NOT NULL,
    catalog_version_id uuid NOT NULL,
    source_id uuid NOT NULL,
    stable_id character varying(120) NOT NULL,
    canonical_name character varying(200) NOT NULL,
    prepared_state character varying(120) NOT NULL,
    is_qualified boolean NOT NULL,
    energy_kcal_per_100g numeric(14,6),
    protein_g_per_100g numeric(14,6),
    fat_g_per_100g numeric(14,6),
    carbohydrate_g_per_100g numeric(14,6),
    CONSTRAINT ck_food_catalog_items_canonical_name CHECK ((((canonical_name)::text = btrim((canonical_name)::text)) AND ((canonical_name)::text <> ''::text))),
    CONSTRAINT ck_food_catalog_items_prepared_state CHECK ((((prepared_state)::text = btrim((prepared_state)::text)) AND ((prepared_state)::text <> ''::text))),
    CONSTRAINT ck_food_catalog_items_qualified_nutrients CHECK (((NOT is_qualified) OR ((energy_kcal_per_100g IS NOT NULL) AND (protein_g_per_100g IS NOT NULL) AND (fat_g_per_100g IS NOT NULL) AND (carbohydrate_g_per_100g IS NOT NULL)))),
    CONSTRAINT ck_food_catalog_items_stable_id CHECK ((((stable_id)::text = btrim((stable_id)::text)) AND ((stable_id)::text <> ''::text)))
);
CREATE TABLE public.food_catalog_portions (
    id uuid NOT NULL,
    food_id uuid NOT NULL,
    description character varying(120) NOT NULL,
    grams numeric(14,6) NOT NULL,
    source_reference text NOT NULL,
    version character varying(80) NOT NULL,
    audited boolean NOT NULL,
    CONSTRAINT ck_food_catalog_portions_description CHECK ((((description)::text = btrim((description)::text)) AND ((description)::text <> ''::text))),
    CONSTRAINT ck_food_catalog_portions_grams_positive CHECK ((grams > (0)::numeric)),
    CONSTRAINT ck_food_catalog_portions_source_reference CHECK (((source_reference = btrim(source_reference)) AND (source_reference <> ''::text))),
    CONSTRAINT ck_food_catalog_portions_version CHECK ((((version)::text = btrim((version)::text)) AND ((version)::text <> ''::text)))
);
CREATE TABLE public.managed_recipe_candidates (
    id uuid NOT NULL,
    food_catalog_item_id uuid,
    portion_grams numeric(14,6) NOT NULL,
    portion_description character varying(120) NOT NULL,
    method_tags text NOT NULL,
    flavour_tags text NOT NULL,
    status character varying(16) DEFAULT 'pending'::character varying NOT NULL,
    revision integer DEFAULT 1 NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    deleted_at timestamp with time zone,
    catalog_publication_id uuid,
    catalog_food_name character varying(200) NOT NULL,
    nutrition_catalog_version character varying(80) NOT NULL,
    classification jsonb,
    meal_slots character varying(16)[] NOT NULL,
    CONSTRAINT ck_managed_recipe_candidates_flavour_tags CHECK (((flavour_tags = btrim(flavour_tags)) AND (flavour_tags <> ''::text))),
    CONSTRAINT ck_managed_recipe_candidates_meal_slots CHECK ((((cardinality(meal_slots) >= 1) AND (cardinality(meal_slots) <= 4)) AND (meal_slots <@ ARRAY['breakfast'::character varying, 'lunch'::character varying, 'dinner'::character varying, 'snack'::character varying]) AND (array_position(meal_slots, NULL::character varying) IS NULL))),
    CONSTRAINT ck_managed_recipe_candidates_method_tags CHECK (((method_tags = btrim(method_tags)) AND (method_tags <> ''::text))),
    CONSTRAINT ck_managed_recipe_candidates_one_catalog_reference CHECK ((((food_catalog_item_id IS NOT NULL) AND (catalog_publication_id IS NULL)) OR ((food_catalog_item_id IS NULL) AND (catalog_publication_id IS NOT NULL)))),
    CONSTRAINT ck_managed_recipe_candidates_portion_description CHECK ((((portion_description)::text = btrim((portion_description)::text)) AND ((portion_description)::text <> ''::text))),
    CONSTRAINT ck_managed_recipe_candidates_portion_grams_positive CHECK ((portion_grams > (0)::numeric)),
    CONSTRAINT ck_managed_recipe_candidates_revision CHECK ((revision >= 1)),
    CONSTRAINT ck_managed_recipe_candidates_status CHECK (((status)::text = ANY ((ARRAY['pending'::character varying, 'enabled'::character varying, 'disabled'::character varying])::text[]))),
    CONSTRAINT ck_recipe_classification_object CHECK (((classification IS NULL) OR (jsonb_typeof(classification) = 'object'::text)))
);
CREATE TABLE public.nutrition_catalog_versions (
    id uuid NOT NULL,
    catalog_id uuid NOT NULL,
    version character varying(80) NOT NULL,
    released_at timestamp with time zone NOT NULL,
    content_hash character varying(64) NOT NULL,
    CONSTRAINT ck_nutrition_catalog_versions_version CHECK ((((version)::text = btrim((version)::text)) AND ((version)::text <> ''::text)))
);
CREATE TABLE public.nutrition_catalogs (
    id uuid NOT NULL,
    catalog_key character varying(80) NOT NULL,
    display_name character varying(160) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    CONSTRAINT ck_nutrition_catalogs_key CHECK ((((catalog_key)::text = btrim((catalog_key)::text)) AND ((catalog_key)::text <> ''::text)))
);
CREATE TABLE public.nutrition_knowledge_embeddings (
    id uuid NOT NULL,
    food_id uuid NOT NULL,
    catalog_version character varying(80) NOT NULL,
    source_type character varying(32) NOT NULL,
    embedding_model character varying(120) NOT NULL,
    embedding_version character varying(80) NOT NULL,
    embedding public.vector(3) NOT NULL,
    safe_summary character varying(500) NOT NULL,
    is_eligible boolean NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    deleted_at timestamp with time zone,
    CONSTRAINT ck_nutrition_knowledge_embeddings_model CHECK ((((embedding_model)::text = btrim((embedding_model)::text)) AND ((embedding_model)::text <> ''::text))),
    CONSTRAINT ck_nutrition_knowledge_embeddings_source_type CHECK (((source_type)::text = 'nutrition_knowledge'::text)),
    CONSTRAINT ck_nutrition_knowledge_embeddings_version CHECK ((((embedding_version)::text = btrim((embedding_version)::text)) AND ((embedding_version)::text <> ''::text)))
);
CREATE TABLE public.nutrition_sources (
    id uuid NOT NULL,
    catalog_version_id uuid NOT NULL,
    source_name character varying(120) NOT NULL,
    source_url character varying(500) NOT NULL,
    license_name character varying(120) NOT NULL,
    CONSTRAINT ck_nutrition_sources_license CHECK ((((license_name)::text = btrim((license_name)::text)) AND ((license_name)::text <> ''::text))),
    CONSTRAINT ck_nutrition_sources_name CHECK ((((source_name)::text = btrim((source_name)::text)) AND ((source_name)::text <> ''::text))),
    CONSTRAINT ck_nutrition_sources_url CHECK ((((source_url)::text = btrim((source_url)::text)) AND ((source_url)::text <> ''::text)))
);
ALTER TABLE ONLY public.managed_recipe_candidates
    ADD CONSTRAINT managed_recipe_candidates_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.catalog_active_publications
    ADD CONSTRAINT pk_catalog_active_publications PRIMARY KEY (draft_id);
ALTER TABLE ONLY public.catalog_active_vector_spaces
    ADD CONSTRAINT pk_catalog_active_vector_spaces PRIMARY KEY (pointer_key);
ALTER TABLE ONLY public.catalog_draft_change_sets
    ADD CONSTRAINT pk_catalog_draft_change_sets PRIMARY KEY (id);
ALTER TABLE ONLY public.catalog_draft_reviews
    ADD CONSTRAINT pk_catalog_draft_reviews PRIMARY KEY (id);
ALTER TABLE ONLY public.catalog_draft_revisions
    ADD CONSTRAINT pk_catalog_draft_revisions PRIMARY KEY (id);
ALTER TABLE ONLY public.catalog_drafts
    ADD CONSTRAINT pk_catalog_drafts PRIMARY KEY (id);
ALTER TABLE ONLY public.catalog_embedding_jobs
    ADD CONSTRAINT pk_catalog_embedding_jobs PRIMARY KEY (id);
ALTER TABLE ONLY public.catalog_embedding_retry_commands
    ADD CONSTRAINT pk_catalog_embedding_retry_commands PRIMARY KEY (id);
ALTER TABLE ONLY public.catalog_publication_eligibilities
    ADD CONSTRAINT pk_catalog_publication_eligibilities PRIMARY KEY (id);
ALTER TABLE ONLY public.catalog_publications
    ADD CONSTRAINT pk_catalog_publications PRIMARY KEY (id);
ALTER TABLE ONLY public.catalog_search_embeddings
    ADD CONSTRAINT pk_catalog_search_embeddings PRIMARY KEY (id);
ALTER TABLE ONLY public.catalog_search_names
    ADD CONSTRAINT pk_catalog_search_names PRIMARY KEY (id);
ALTER TABLE ONLY public.catalog_search_relation_evidence
    ADD CONSTRAINT pk_catalog_search_relation_evidence PRIMARY KEY (id);
ALTER TABLE ONLY public.catalog_search_versions
    ADD CONSTRAINT pk_catalog_search_versions PRIMARY KEY (id);
ALTER TABLE ONLY public.catalog_vector_space_activation_approvals
    ADD CONSTRAINT pk_catalog_vector_space_activation_approvals PRIMARY KEY (id);
ALTER TABLE ONLY public.catalog_vector_space_build_completions
    ADD CONSTRAINT pk_catalog_vector_space_build_completions PRIMARY KEY (id);
ALTER TABLE ONLY public.catalog_vector_space_builds
    ADD CONSTRAINT pk_catalog_vector_space_builds PRIMARY KEY (id);
ALTER TABLE ONLY public.catalog_vector_spaces
    ADD CONSTRAINT pk_catalog_vector_spaces PRIMARY KEY (id);
ALTER TABLE ONLY public.controlled_recipe_ingredients
    ADD CONSTRAINT pk_controlled_recipe_ingredients PRIMARY KEY (id);
ALTER TABLE ONLY public.controlled_recipes
    ADD CONSTRAINT pk_controlled_recipes PRIMARY KEY (id);
ALTER TABLE ONLY public.embedding_provider_period_budgets
    ADD CONSTRAINT pk_embedding_provider_period_budgets PRIMARY KEY (period_key);
ALTER TABLE ONLY public.food_catalog_aliases
    ADD CONSTRAINT pk_food_catalog_aliases PRIMARY KEY (id);
ALTER TABLE ONLY public.food_catalog_items
    ADD CONSTRAINT pk_food_catalog_items PRIMARY KEY (id);
ALTER TABLE ONLY public.food_catalog_portions
    ADD CONSTRAINT pk_food_catalog_portions PRIMARY KEY (id);
ALTER TABLE ONLY public.nutrition_catalog_versions
    ADD CONSTRAINT pk_nutrition_catalog_versions PRIMARY KEY (id);
ALTER TABLE ONLY public.nutrition_catalogs
    ADD CONSTRAINT pk_nutrition_catalogs PRIMARY KEY (id);
ALTER TABLE ONLY public.nutrition_knowledge_embeddings
    ADD CONSTRAINT pk_nutrition_knowledge_embeddings PRIMARY KEY (id);
ALTER TABLE ONLY public.nutrition_sources
    ADD CONSTRAINT pk_nutrition_sources PRIMARY KEY (id);
ALTER TABLE ONLY public.catalog_active_publications
    ADD CONSTRAINT uq_catalog_active_publications_publication UNIQUE (publication_id);
ALTER TABLE ONLY public.catalog_active_vector_spaces
    ADD CONSTRAINT uq_catalog_active_vector_spaces_vector_space UNIQUE (vector_space_id);
ALTER TABLE ONLY public.catalog_draft_change_sets
    ADD CONSTRAINT uq_catalog_draft_change_sets_command_key UNIQUE (command_key);
ALTER TABLE ONLY public.catalog_draft_reviews
    ADD CONSTRAINT uq_catalog_draft_reviews_command_key UNIQUE (command_key);
ALTER TABLE ONLY public.catalog_draft_reviews
    ADD CONSTRAINT uq_catalog_draft_reviews_revision UNIQUE (draft_id, draft_revision);
ALTER TABLE ONLY public.catalog_draft_revisions
    ADD CONSTRAINT uq_catalog_draft_revisions_draft_revision UNIQUE (draft_id, revision);
ALTER TABLE ONLY public.catalog_embedding_jobs
    ADD CONSTRAINT uq_catalog_embedding_jobs_business_key UNIQUE (publication_id, name_id, vector_space_id);
ALTER TABLE ONLY public.catalog_embedding_retry_commands
    ADD CONSTRAINT uq_catalog_embedding_retry_commands_command_key UNIQUE (command_key);
ALTER TABLE ONLY public.catalog_publication_eligibilities
    ADD CONSTRAINT uq_catalog_publication_eligibilities_command_key UNIQUE (command_key);
ALTER TABLE ONLY public.catalog_publications
    ADD CONSTRAINT uq_catalog_publications_command_key UNIQUE (command_key);
ALTER TABLE ONLY public.catalog_publications
    ADD CONSTRAINT uq_catalog_publications_revision UNIQUE (draft_id, draft_revision);
ALTER TABLE ONLY public.catalog_search_embeddings
    ADD CONSTRAINT uq_catalog_search_embeddings_business_key UNIQUE (publication_id, name_id, vector_space_id);
ALTER TABLE ONLY public.catalog_search_names
    ADD CONSTRAINT uq_catalog_search_names_publication_normalized UNIQUE (publication_id, normalized_name);
ALTER TABLE ONLY public.catalog_search_relation_evidence
    ADD CONSTRAINT uq_catalog_search_relation_evidence_command_key UNIQUE (command_key);
ALTER TABLE ONLY public.catalog_search_versions
    ADD CONSTRAINT uq_catalog_search_versions_publication_content UNIQUE (publication_id, content_hash);
ALTER TABLE ONLY public.catalog_vector_space_activation_approvals
    ADD CONSTRAINT uq_catalog_vector_space_activation_approvals_command_key UNIQUE (command_key);
ALTER TABLE ONLY public.catalog_vector_space_build_completions
    ADD CONSTRAINT uq_catalog_vector_space_build_completions_build UNIQUE (build_id);
ALTER TABLE ONLY public.catalog_vector_space_builds
    ADD CONSTRAINT uq_catalog_vector_space_builds_command_key UNIQUE (command_key);
ALTER TABLE ONLY public.catalog_vector_spaces
    ADD CONSTRAINT uq_catalog_vector_spaces_identity UNIQUE (embedding_model, embedding_dimension, adapter_version, retrieval_version);
ALTER TABLE ONLY public.controlled_recipe_ingredients
    ADD CONSTRAINT uq_controlled_recipe_ingredients_position UNIQUE (recipe_id, "position");
ALTER TABLE ONLY public.controlled_recipes
    ADD CONSTRAINT uq_controlled_recipes_stable_version UNIQUE (stable_id, recipe_version);
ALTER TABLE ONLY public.food_catalog_aliases
    ADD CONSTRAINT uq_food_alias_per_food UNIQUE (food_id, normalized_alias);
ALTER TABLE ONLY public.food_catalog_portions
    ADD CONSTRAINT uq_food_catalog_portions_food_description UNIQUE (food_id, description);
ALTER TABLE ONLY public.food_catalog_items
    ADD CONSTRAINT uq_food_catalog_version_stable_id UNIQUE (catalog_version_id, stable_id);
ALTER TABLE ONLY public.nutrition_catalog_versions
    ADD CONSTRAINT uq_nutrition_catalog_versions_catalog_version UNIQUE (catalog_id, version);
ALTER TABLE ONLY public.nutrition_catalog_versions
    ADD CONSTRAINT uq_nutrition_catalog_versions_content_hash UNIQUE (content_hash);
ALTER TABLE ONLY public.nutrition_catalogs
    ADD CONSTRAINT uq_nutrition_catalogs_key UNIQUE (catalog_key);
ALTER TABLE ONLY public.nutrition_sources
    ADD CONSTRAINT uq_nutrition_sources_version_url UNIQUE (catalog_version_id, source_url);
CREATE INDEX ix_catalog_draft_change_sets_draft_revision ON public.catalog_draft_change_sets USING btree (draft_id, revision_after);
CREATE INDEX ix_catalog_embedding_jobs_due ON public.catalog_embedding_jobs USING btree (not_before, id) WHERE ((status)::text = ANY ((ARRAY['pending'::character varying, 'leased'::character varying])::text[]));
CREATE INDEX ix_catalog_publication_eligibilities_latest ON public.catalog_publication_eligibilities USING btree (publication_id, occurred_at, id);
CREATE INDEX ix_catalog_search_embeddings_ready_cosine ON public.catalog_search_embeddings USING hnsw (embedding public.vector_cosine_ops) WHERE ((status)::text = 'ready'::text);
CREATE INDEX ix_catalog_search_names_normalized_trgm ON public.catalog_search_names USING gist (normalized_name public.gist_trgm_ops);
CREATE INDEX ix_catalog_search_relation_evidence_current ON public.catalog_search_relation_evidence USING btree (source_name_id, target_name_id, occurred_at, id);
CREATE INDEX ix_controlled_recipe_ingredients_recipe ON public.controlled_recipe_ingredients USING btree (recipe_id, "position");
CREATE INDEX ix_controlled_recipes_active_catalog_slot ON public.controlled_recipes USING btree (catalog_version_id, meal_slot) WHERE is_active;
CREATE INDEX ix_food_catalog_aliases_normalized_alias ON public.food_catalog_aliases USING btree (normalized_alias);
CREATE INDEX ix_food_catalog_items_version_name ON public.food_catalog_items USING btree (catalog_version_id, canonical_name);
CREATE INDEX ix_managed_recipe_candidates_planning_eligibility ON public.managed_recipe_candidates USING btree (food_catalog_item_id, catalog_publication_id) WHERE (((status)::text = 'enabled'::text) AND (deleted_at IS NULL));
CREATE INDEX ix_nutrition_catalog_versions_catalog_released ON public.nutrition_catalog_versions USING btree (catalog_id, released_at);
CREATE INDEX ix_nutrition_knowledge_embeddings_eligible ON public.nutrition_knowledge_embeddings USING btree (catalog_version, created_at) WHERE (is_eligible AND (deleted_at IS NULL));
ALTER TABLE ONLY public.catalog_active_publications
    ADD CONSTRAINT catalog_active_publications_draft_id_fkey FOREIGN KEY (draft_id) REFERENCES public.catalog_drafts(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_active_publications
    ADD CONSTRAINT catalog_active_publications_publication_id_fkey FOREIGN KEY (publication_id) REFERENCES public.catalog_publications(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_active_vector_spaces
    ADD CONSTRAINT catalog_active_vector_spaces_vector_space_id_fkey FOREIGN KEY (vector_space_id) REFERENCES public.catalog_vector_spaces(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_draft_change_sets
    ADD CONSTRAINT catalog_draft_change_sets_draft_id_fkey FOREIGN KEY (draft_id) REFERENCES public.catalog_drafts(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_draft_reviews
    ADD CONSTRAINT catalog_draft_reviews_draft_id_fkey FOREIGN KEY (draft_id) REFERENCES public.catalog_drafts(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_draft_revisions
    ADD CONSTRAINT catalog_draft_revisions_change_set_id_fkey FOREIGN KEY (change_set_id) REFERENCES public.catalog_draft_change_sets(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_draft_revisions
    ADD CONSTRAINT catalog_draft_revisions_draft_id_fkey FOREIGN KEY (draft_id) REFERENCES public.catalog_drafts(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_embedding_jobs
    ADD CONSTRAINT catalog_embedding_jobs_name_id_fkey FOREIGN KEY (name_id) REFERENCES public.catalog_search_names(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_embedding_jobs
    ADD CONSTRAINT catalog_embedding_jobs_publication_id_fkey FOREIGN KEY (publication_id) REFERENCES public.catalog_publications(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_embedding_jobs
    ADD CONSTRAINT catalog_embedding_jobs_vector_space_id_fkey FOREIGN KEY (vector_space_id) REFERENCES public.catalog_vector_spaces(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_embedding_retry_commands
    ADD CONSTRAINT catalog_embedding_retry_commands_name_id_fkey FOREIGN KEY (name_id) REFERENCES public.catalog_search_names(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_embedding_retry_commands
    ADD CONSTRAINT catalog_embedding_retry_commands_publication_id_fkey FOREIGN KEY (publication_id) REFERENCES public.catalog_publications(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_embedding_retry_commands
    ADD CONSTRAINT catalog_embedding_retry_commands_vector_space_id_fkey FOREIGN KEY (vector_space_id) REFERENCES public.catalog_vector_spaces(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_publication_eligibilities
    ADD CONSTRAINT catalog_publication_eligibilities_publication_id_fkey FOREIGN KEY (publication_id) REFERENCES public.catalog_publications(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_publications
    ADD CONSTRAINT catalog_publications_draft_id_fkey FOREIGN KEY (draft_id) REFERENCES public.catalog_drafts(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_publications
    ADD CONSTRAINT catalog_publications_review_id_fkey FOREIGN KEY (review_id) REFERENCES public.catalog_draft_reviews(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_search_embeddings
    ADD CONSTRAINT catalog_search_embeddings_name_id_fkey FOREIGN KEY (name_id) REFERENCES public.catalog_search_names(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_search_embeddings
    ADD CONSTRAINT catalog_search_embeddings_publication_id_fkey FOREIGN KEY (publication_id) REFERENCES public.catalog_publications(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_search_embeddings
    ADD CONSTRAINT catalog_search_embeddings_vector_space_id_fkey FOREIGN KEY (vector_space_id) REFERENCES public.catalog_vector_spaces(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_search_names
    ADD CONSTRAINT catalog_search_names_publication_id_fkey FOREIGN KEY (publication_id) REFERENCES public.catalog_publications(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_search_names
    ADD CONSTRAINT catalog_search_names_search_version_id_fkey FOREIGN KEY (search_version_id) REFERENCES public.catalog_search_versions(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_search_relation_evidence
    ADD CONSTRAINT catalog_search_relation_evidence_source_name_id_fkey FOREIGN KEY (source_name_id) REFERENCES public.catalog_search_names(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_search_relation_evidence
    ADD CONSTRAINT catalog_search_relation_evidence_target_name_id_fkey FOREIGN KEY (target_name_id) REFERENCES public.catalog_search_names(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_search_versions
    ADD CONSTRAINT catalog_search_versions_publication_id_fkey FOREIGN KEY (publication_id) REFERENCES public.catalog_publications(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_vector_space_activation_approvals
    ADD CONSTRAINT catalog_vector_space_activation_approvals_build_id_fkey FOREIGN KEY (build_id) REFERENCES public.catalog_vector_space_builds(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_vector_space_build_completions
    ADD CONSTRAINT catalog_vector_space_build_completions_build_id_fkey FOREIGN KEY (build_id) REFERENCES public.catalog_vector_space_builds(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.catalog_vector_space_builds
    ADD CONSTRAINT catalog_vector_space_builds_vector_space_id_fkey FOREIGN KEY (vector_space_id) REFERENCES public.catalog_vector_spaces(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.controlled_recipe_ingredients
    ADD CONSTRAINT fk_controlled_recipe_ingredients_food FOREIGN KEY (food_catalog_item_id) REFERENCES public.food_catalog_items(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.controlled_recipe_ingredients
    ADD CONSTRAINT fk_controlled_recipe_ingredients_recipe FOREIGN KEY (recipe_id) REFERENCES public.controlled_recipes(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.controlled_recipes
    ADD CONSTRAINT fk_controlled_recipes_catalog_version FOREIGN KEY (catalog_version_id) REFERENCES public.nutrition_catalog_versions(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.food_catalog_aliases
    ADD CONSTRAINT fk_food_catalog_aliases_food_id FOREIGN KEY (food_id) REFERENCES public.food_catalog_items(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.food_catalog_items
    ADD CONSTRAINT fk_food_catalog_items_catalog_version_id FOREIGN KEY (catalog_version_id) REFERENCES public.nutrition_catalog_versions(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.food_catalog_items
    ADD CONSTRAINT fk_food_catalog_items_source_id FOREIGN KEY (source_id) REFERENCES public.nutrition_sources(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.food_catalog_portions
    ADD CONSTRAINT fk_food_catalog_portions_food_id FOREIGN KEY (food_id) REFERENCES public.food_catalog_items(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.managed_recipe_candidates
    ADD CONSTRAINT fk_managed_recipe_candidates_catalog_publication FOREIGN KEY (catalog_publication_id) REFERENCES public.catalog_publications(id) ON DELETE RESTRICT;
ALTER TABLE ONLY public.nutrition_catalog_versions
    ADD CONSTRAINT fk_nutrition_catalog_versions_catalog_id FOREIGN KEY (catalog_id) REFERENCES public.nutrition_catalogs(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.nutrition_knowledge_embeddings
    ADD CONSTRAINT fk_nutrition_knowledge_embeddings_food_id FOREIGN KEY (food_id) REFERENCES public.food_catalog_items(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.nutrition_sources
    ADD CONSTRAINT fk_nutrition_sources_catalog_version_id FOREIGN KEY (catalog_version_id) REFERENCES public.nutrition_catalog_versions(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.managed_recipe_candidates
    ADD CONSTRAINT managed_recipe_candidates_food_catalog_item_id_fkey FOREIGN KEY (food_catalog_item_id) REFERENCES public.food_catalog_items(id) ON DELETE RESTRICT;
