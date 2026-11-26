-- =============================================================================
-- SEPP — Processed Data Architecture: Phase 3 Proposed PostgreSQL DDL
-- Status: PROPOSED MIGRATION SCRIPT ONLY — DO NOT EXECUTE WITHOUT APPROVAL
-- Prerequisite: storage.stored_files (from docs/database/storage/storage-schema.sql)
-- =============================================================================

CREATE SCHEMA IF NOT EXISTS exam_data;

-- -----------------------------------------------------------------------------
-- 1. Custom Enum Types
-- -----------------------------------------------------------------------------

CREATE TYPE exam_data.question_type AS ENUM (
    'mcq_single',
    'mcq_multiple',
    'numerical',
    'assertion_reason',
    'match_following',
    'multi_statement',
    'case_study',
    'fill_in_blank',
    'descriptive_short',
    'descriptive_long',
    'essay'
);

CREATE TYPE exam_data.context_type AS ENUM (
    'reading_passage',
    'case_study',
    'data_interpretation',
    'shared_diagram',
    'legal_passage'
);

CREATE TYPE exam_data.difficulty_level AS ENUM (
    'easy',
    'medium',
    'hard'
);

CREATE TYPE exam_data.blooms_level AS ENUM (
    'remember',
    'understand',
    'apply',
    'analyze',
    'evaluate',
    'create'
);

CREATE TYPE exam_data.validation_status AS ENUM (
    'unverified',
    'auto_validated',
    'human_reviewed',
    'verified',
    'rejected'
);

CREATE TYPE exam_data.answer_key_type AS ENUM (
    'official_provisional',
    'official_final',
    'coaching_verified',
    'expert_reviewed'
);

CREATE TYPE exam_data.explanation_provenance AS ENUM (
    'official',
    'subject_expert',
    'ai_generated_verified',
    'ai_generated_unverified'
);

CREATE TYPE exam_data.asset_role AS ENUM (
    'stem_diagram',
    'option_image',
    'solution_figure',
    'passage_chart'
);

CREATE TYPE exam_data.question_relationship_type AS ENUM (
    'exact_repeat',
    'paraphrased_repeat',
    'numerical_variation',
    'conceptual_variant',
    'translation_pair'
);

-- -----------------------------------------------------------------------------
-- 2. Exam Hierarchy
-- -----------------------------------------------------------------------------

CREATE TABLE exam_data.exam_categories (
    category_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code            TEXT NOT NULL UNIQUE,
    display_name    TEXT NOT NULL,
    description     TEXT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE exam_data.exams (
    exam_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    category_id         UUID NOT NULL REFERENCES exam_data.exam_categories (category_id) ON DELETE RESTRICT,
    code                TEXT NOT NULL UNIQUE,
    name                TEXT NOT NULL,
    conducting_body     TEXT NULL,
    default_language    TEXT NOT NULL DEFAULT 'en',
    is_active           BOOLEAN NOT NULL DEFAULT true,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_exams_category ON exam_data.exams (category_id);

CREATE TABLE exam_data.exam_sessions (
    session_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    exam_id         UUID NOT NULL REFERENCES exam_data.exams (exam_id) ON DELETE RESTRICT,
    exam_year       SMALLINT NOT NULL CHECK (exam_year BETWEEN 1950 AND 2100),
    exam_stage      TEXT NULL,
    shift_name      TEXT NULL,
    exam_date       DATE NULL,
    set_code        TEXT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX uq_exam_sessions_identity
    ON exam_data.exam_sessions (
        exam_id,
        exam_year,
        COALESCE(exam_stage, ''),
        COALESCE(shift_name, ''),
        COALESCE(set_code, '')
    );

-- -----------------------------------------------------------------------------
-- 3. Academic & Syllabus Taxonomy
-- -----------------------------------------------------------------------------

CREATE TABLE exam_data.subjects (
    subject_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code            TEXT NOT NULL UNIQUE,
    name            TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE exam_data.chapters (
    chapter_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subject_id      UUID NOT NULL REFERENCES exam_data.subjects (subject_id) ON DELETE RESTRICT,
    name            TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_chapters_subject_name UNIQUE (subject_id, name)
);

CREATE TABLE exam_data.micro_concepts (
    micro_concept_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    chapter_id          UUID NOT NULL REFERENCES exam_data.chapters (chapter_id) ON DELETE RESTRICT,
    name                TEXT NOT NULL,
    description         TEXT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_micro_concepts_chapter_name UNIQUE (chapter_id, name)
);

-- -----------------------------------------------------------------------------
-- 4. Papers & Sections
-- -----------------------------------------------------------------------------

CREATE TABLE exam_data.exam_papers (
    paper_id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id          UUID NOT NULL REFERENCES exam_data.exam_sessions (session_id) ON DELETE RESTRICT,
    paper_code          TEXT NULL,
    title               TEXT NOT NULL,
    primary_language    TEXT NOT NULL DEFAULT 'en',
    total_marks         NUMERIC(7,2) NULL CHECK (total_marks IS NULL OR total_marks >= 0),
    duration_minutes    INTEGER NULL CHECK (duration_minutes IS NULL OR duration_minutes > 0),
    raw_file_id         UUID NOT NULL REFERENCES storage.stored_files (file_id) ON DELETE RESTRICT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_exam_papers_session ON exam_data.exam_papers (session_id);
CREATE INDEX idx_exam_papers_raw_file ON exam_data.exam_papers (raw_file_id);

CREATE TABLE exam_data.paper_sections (
    section_id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    paper_id                UUID NOT NULL REFERENCES exam_data.exam_papers (paper_id) ON DELETE CASCADE,
    section_name            TEXT NOT NULL,
    section_order           SMALLINT NOT NULL CHECK (section_order > 0),
    subject_id              UUID NULL REFERENCES exam_data.subjects (subject_id) ON DELETE SET NULL,
    positive_marks          NUMERIC(6,2) NOT NULL DEFAULT 1 CHECK (positive_marks >= 0),
    negative_marks          NUMERIC(6,2) NOT NULL DEFAULT 0 CHECK (negative_marks >= 0),
    unattempted_marks       NUMERIC(6,2) NOT NULL DEFAULT 0,
    partial_marking         BOOLEAN NOT NULL DEFAULT false,
    partial_marking_rule    TEXT NULL,
    attempt_limit           SMALLINT NULL CHECK (attempt_limit IS NULL OR attempt_limit > 0),

    CONSTRAINT uq_paper_sections_order UNIQUE (paper_id, section_order)
);

-- -----------------------------------------------------------------------------
-- 5. Shared Contexts, Questions & Paper Placements
-- -----------------------------------------------------------------------------

CREATE TABLE exam_data.shared_contexts (
    context_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    context_type        exam_data.context_type NOT NULL,
    title               TEXT NULL,
    language_code       TEXT NOT NULL DEFAULT 'en',
    body_markdown       TEXT NOT NULL,
    has_latex           BOOLEAN NOT NULL DEFAULT false,
    tables_json         JSONB NOT NULL DEFAULT '[]'::jsonb,
    source_file_id      UUID NOT NULL REFERENCES storage.stored_files (file_id) ON DELETE RESTRICT,
    source_page_number  INTEGER NULL CHECK (source_page_number IS NULL OR source_page_number > 0),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE exam_data.questions (
    question_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    context_id              UUID NULL REFERENCES exam_data.shared_contexts (context_id) ON DELETE SET NULL,
    subject_id              UUID NOT NULL REFERENCES exam_data.subjects (subject_id) ON DELETE RESTRICT,
    chapter_id              UUID NULL REFERENCES exam_data.chapters (chapter_id) ON DELETE SET NULL,
    question_type           exam_data.question_type NOT NULL,
    language_code           TEXT NOT NULL DEFAULT 'en',
    stem_markdown           TEXT NOT NULL,
    has_latex               BOOLEAN NOT NULL DEFAULT false,
    format_data             JSONB NOT NULL DEFAULT '{}'::jsonb,
    answer_payload          JSONB NOT NULL DEFAULT '{}'::jsonb,
    difficulty              exam_data.difficulty_level NOT NULL DEFAULT 'medium',
    blooms_level            exam_data.blooms_level NOT NULL DEFAULT 'understand',
    estimated_time_seconds  INTEGER NULL CHECK (estimated_time_seconds IS NULL OR estimated_time_seconds > 0),
    content_hash            CHAR(64) NOT NULL CHECK (content_hash ~ '^[a-f0-9]{64}$'),
    raw_file_id             UUID NOT NULL REFERENCES storage.stored_files (file_id) ON DELETE RESTRICT,
    extracted_json_file_id  UUID NULL REFERENCES storage.stored_files (file_id) ON DELETE SET NULL,
    source_page_number      INTEGER NULL CHECK (source_page_number IS NULL OR source_page_number > 0),
    pipeline_version        TEXT NULL,
    validation_status       exam_data.validation_status NOT NULL DEFAULT 'unverified',
    confidence_score        NUMERIC(4,3) NULL CHECK (confidence_score IS NULL OR (confidence_score >= 0 AND confidence_score <= 1)),
    validation_issues       JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_questions_subject_chapter ON exam_data.questions (subject_id, chapter_id);
CREATE INDEX idx_questions_type ON exam_data.questions (question_type);
CREATE INDEX idx_questions_blooms_difficulty ON exam_data.questions (blooms_level, difficulty);
CREATE INDEX idx_questions_content_hash ON exam_data.questions (content_hash);
CREATE INDEX idx_questions_validation_status ON exam_data.questions (validation_status);
CREATE INDEX idx_questions_context ON exam_data.questions (context_id) WHERE context_id IS NOT NULL;

CREATE TABLE exam_data.paper_questions (
    paper_question_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    paper_id                UUID NOT NULL REFERENCES exam_data.exam_papers (paper_id) ON DELETE CASCADE,
    section_id              UUID NULL REFERENCES exam_data.paper_sections (section_id) ON DELETE SET NULL,
    question_id             UUID NOT NULL REFERENCES exam_data.questions (question_id) ON DELETE RESTRICT,
    question_number         TEXT NOT NULL,
    display_order           SMALLINT NOT NULL CHECK (display_order > 0),
    internal_choice_group   TEXT NULL,
    positive_marks_override NUMERIC(6,2) NULL CHECK (positive_marks_override IS NULL OR positive_marks_override >= 0),
    negative_marks_override NUMERIC(6,2) NULL CHECK (negative_marks_override IS NULL OR negative_marks_override >= 0),

    CONSTRAINT uq_paper_questions_number UNIQUE (paper_id, question_number)
);

CREATE INDEX idx_paper_questions_question ON exam_data.paper_questions (question_id);

-- -----------------------------------------------------------------------------
-- 6. Options, Explanations & Answer Keys
-- -----------------------------------------------------------------------------

CREATE TABLE exam_data.question_options (
    option_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    question_id     UUID NOT NULL REFERENCES exam_data.questions (question_id) ON DELETE CASCADE,
    option_label    TEXT NOT NULL,
    option_text     TEXT NOT NULL DEFAULT '',
    is_correct      BOOLEAN NOT NULL DEFAULT false,
    asset_file_id   UUID NULL REFERENCES storage.stored_files (file_id) ON DELETE RESTRICT,
    display_order   SMALLINT NOT NULL CHECK (display_order > 0),

    CONSTRAINT uq_question_options_label UNIQUE (question_id, option_label)
);

CREATE TABLE exam_data.question_explanations (
    explanation_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    question_id         UUID NOT NULL REFERENCES exam_data.questions (question_id) ON DELETE CASCADE,
    solution_markdown   TEXT NOT NULL,
    shortcut_method     TEXT NULL,
    provenance          exam_data.explanation_provenance NOT NULL,
    is_primary          BOOLEAN NOT NULL DEFAULT false,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_question_explanations_question ON exam_data.question_explanations (question_id);

CREATE TABLE exam_data.answer_keys (
    answer_key_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    paper_id        UUID NOT NULL REFERENCES exam_data.exam_papers (paper_id) ON DELETE CASCADE,
    key_type        exam_data.answer_key_type NOT NULL,
    is_canonical    BOOLEAN NOT NULL DEFAULT false,
    published_date  DATE NULL,
    source_file_id  UUID NOT NULL REFERENCES storage.stored_files (file_id) ON DELETE RESTRICT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_answer_keys_paper ON exam_data.answer_keys (paper_id);

CREATE TABLE exam_data.answer_key_entries (
    entry_id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    answer_key_id           UUID NOT NULL REFERENCES exam_data.answer_keys (answer_key_id) ON DELETE CASCADE,
    question_id             UUID NOT NULL REFERENCES exam_data.questions (question_id) ON DELETE RESTRICT,
    is_dropped              BOOLEAN NOT NULL DEFAULT false,
    correct_option_labels   TEXT[] NULL,
    numerical_answer        JSONB NULL,
    remarks                 TEXT NULL,

    CONSTRAINT uq_answer_key_entries_pair UNIQUE (answer_key_id, question_id)
);

-- -----------------------------------------------------------------------------
-- 7. Taxonomy Mappings, Assets, Translations & Variant Relationships
-- -----------------------------------------------------------------------------

CREATE TABLE exam_data.question_micro_concepts (
    question_id         UUID NOT NULL REFERENCES exam_data.questions (question_id) ON DELETE CASCADE,
    micro_concept_id    UUID NOT NULL REFERENCES exam_data.micro_concepts (micro_concept_id) ON DELETE RESTRICT,
    is_primary          BOOLEAN NOT NULL DEFAULT false,

    PRIMARY KEY (question_id, micro_concept_id)
);

CREATE INDEX idx_qmc_concept ON exam_data.question_micro_concepts (micro_concept_id);

CREATE TABLE exam_data.question_assets (
    asset_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    question_id     UUID NULL REFERENCES exam_data.questions (question_id) ON DELETE CASCADE,
    context_id      UUID NULL REFERENCES exam_data.shared_contexts (context_id) ON DELETE CASCADE,
    asset_file_id   UUID NOT NULL REFERENCES storage.stored_files (file_id) ON DELETE RESTRICT,
    asset_role      exam_data.asset_role NOT NULL,
    alt_text        TEXT NULL,
    display_order   SMALLINT NOT NULL DEFAULT 1,

    CONSTRAINT chk_question_assets_owner
        CHECK (question_id IS NOT NULL OR context_id IS NOT NULL)
);

CREATE INDEX idx_question_assets_question ON exam_data.question_assets (question_id) WHERE question_id IS NOT NULL;
CREATE INDEX idx_question_assets_context ON exam_data.question_assets (context_id) WHERE context_id IS NOT NULL;

CREATE TABLE exam_data.question_translations (
    translation_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    question_id             UUID NOT NULL REFERENCES exam_data.questions (question_id) ON DELETE CASCADE,
    language_code           TEXT NOT NULL,
    stem_markdown           TEXT NOT NULL,
    options_json            JSONB NULL,
    explanation_markdown    TEXT NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_question_translations_lang UNIQUE (question_id, language_code)
);

CREATE TABLE exam_data.question_relationships (
    relationship_id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_question_id      UUID NOT NULL REFERENCES exam_data.questions (question_id) ON DELETE CASCADE,
    related_question_id     UUID NOT NULL REFERENCES exam_data.questions (question_id) ON DELETE CASCADE,
    relationship_type       exam_data.question_relationship_type NOT NULL,
    notes                   TEXT NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_question_rel_no_self CHECK (source_question_id <> related_question_id),
    CONSTRAINT uq_question_rel_edge UNIQUE (source_question_id, related_question_id, relationship_type)
);

CREATE INDEX idx_question_rel_related ON exam_data.question_relationships (related_question_id);
