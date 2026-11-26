-- =============================================================================
-- SEPP — Phase 2: Permanent Storage Database Schema (PostgreSQL / Supabase)
-- Status: DESIGN ARTIFACT ONLY — DO NOT EXECUTE WITHOUT EXPLICIT APPROVAL
-- Paired AWS S3 Bucket: exam-prep-datalake-c259b675 (ap-south-1)
-- =============================================================================

CREATE SCHEMA IF NOT EXISTS storage;

-- -----------------------------------------------------------------------------
-- 1. Custom Enum Types
-- -----------------------------------------------------------------------------

CREATE TYPE storage.source_type AS ENUM (
    'pdf',
    'image',
    'url',
    'zip',
    'document',
    'other'
);

CREATE TYPE storage.storage_layer AS ENUM (
    'raw',
    'processed',
    'curated'
);

CREATE TYPE storage.file_status AS ENUM (
    'pending_upload',
    'active',
    'superseded',
    'archived',
    'quarantined',
    'deleted_marker'
);

CREATE TYPE storage.relationship_type AS ENUM (
    'extracted_from_zip',
    'derived_image',
    'extracted_json',
    'curated_parquet',
    'processing_log',
    'reprocessed_version',
    'companion_asset'
);

CREATE TYPE storage.object_lock_mode AS ENUM (
    'NONE',
    'GOVERNANCE',
    'COMPLIANCE'
);

CREATE TYPE storage.checksum_status AS ENUM (
    'unverified',
    'verified',
    'mismatch',
    'missing_in_s3'
);

CREATE TYPE storage.s3_storage_class AS ENUM (
    'STANDARD',
    'STANDARD_IA',
    'INTELLIGENT_TIERING',
    'GLACIER_IR',
    'GLACIER',
    'DEEP_ARCHIVE'
);

-- -----------------------------------------------------------------------------
-- 2. Table: storage.sources (Source Registry)
-- Supports URL-only sources even when no file has been archived yet.
-- -----------------------------------------------------------------------------

CREATE TABLE storage.sources (
    source_id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_name         TEXT NOT NULL,
    source_type         storage.source_type NOT NULL,
    original_filename   TEXT NULL,
    original_url        TEXT NULL,
    source_domain       TEXT NULL,
    source_attribution  TEXT NULL,
    exam_category       TEXT NULL,
    exam_name           TEXT NULL,
    exam_year           SMALLINT NULL,
    subject             TEXT NULL,
    paper_or_shift      TEXT NULL,
    description         TEXT NULL,
    metadata            JSONB NOT NULL DEFAULT '{}'::jsonb,
    registered_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_sources_name_nonempty
        CHECK (length(trim(source_name)) > 0),
    CONSTRAINT chk_sources_locator
        CHECK (original_url IS NOT NULL OR original_filename IS NOT NULL),
    CONSTRAINT chk_sources_exam_year
        CHECK (exam_year IS NULL OR exam_year BETWEEN 1950 AND 2100)
);

CREATE INDEX idx_sources_exam_lookup
    ON storage.sources (exam_category, exam_name, exam_year);

CREATE INDEX idx_sources_domain
    ON storage.sources (source_domain)
    WHERE source_domain IS NOT NULL;

CREATE INDEX idx_sources_original_url
    ON storage.sources (original_url)
    WHERE original_url IS NOT NULL;

-- -----------------------------------------------------------------------------
-- 3. Table: storage.stored_files (Stored File Registry)
-- Tracks every physical object stored in AWS S3 (raw, processed, curated).
-- -----------------------------------------------------------------------------

CREATE TABLE storage.stored_files (
    file_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    primary_source_id   UUID NOT NULL
                            REFERENCES storage.sources (source_id)
                            ON DELETE RESTRICT,
    s3_bucket           TEXT NOT NULL,
    s3_key              TEXT NOT NULL,
    s3_version_id       TEXT NULL,
    storage_layer       storage.storage_layer NOT NULL,
    original_filename   TEXT NOT NULL,
    mime_type           TEXT NOT NULL,
    file_extension      TEXT NOT NULL,
    file_size_bytes     BIGINT NOT NULL,
    sha256_checksum     CHAR(64) NOT NULL,
    pipeline_version    TEXT NULL,
    file_status         storage.file_status NOT NULL DEFAULT 'active',
    uploaded_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_stored_files_size_nonneg
        CHECK (file_size_bytes >= 0),
    CONSTRAINT chk_stored_files_sha256_hex
        CHECK (sha256_checksum ~ '^[a-f0-9]{64}$'),
    CONSTRAINT chk_stored_files_bucket_nonempty
        CHECK (length(trim(s3_bucket)) > 0),
    CONSTRAINT chk_stored_files_key_nonempty
        CHECK (length(trim(s3_key)) > 0)
);

-- Prevent duplicate registration of the exact same S3 object version
CREATE UNIQUE INDEX uq_stored_files_s3_object_version
    ON storage.stored_files (s3_bucket, s3_key, COALESCE(s3_version_id, ''));

CREATE INDEX idx_stored_files_sha256
    ON storage.stored_files (sha256_checksum);

CREATE INDEX idx_stored_files_layer_sha256
    ON storage.stored_files (storage_layer, sha256_checksum);

CREATE INDEX idx_stored_files_primary_source
    ON storage.stored_files (primary_source_id);

CREATE INDEX idx_stored_files_status
    ON storage.stored_files (file_status);

-- -----------------------------------------------------------------------------
-- 4. Table: storage.source_file_links (Deduplication & Provenance Mapping)
-- Allows multiple distinct sources to reference one archived S3 file without
-- discarding source provenance or duplicating S3 storage.
-- -----------------------------------------------------------------------------

CREATE TABLE storage.source_file_links (
    link_id                     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id                   UUID NOT NULL
                                    REFERENCES storage.sources (source_id)
                                    ON DELETE RESTRICT,
    file_id                     UUID NOT NULL
                                    REFERENCES storage.stored_files (file_id)
                                    ON DELETE RESTRICT,
    is_primary_source           BOOLEAN NOT NULL DEFAULT false,
    is_deduplicated_reference   BOOLEAN NOT NULL DEFAULT false,
    linked_at                   TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_source_file_links_pair
        UNIQUE (source_id, file_id)
);

CREATE INDEX idx_source_file_links_file_id
    ON storage.source_file_links (file_id);

-- -----------------------------------------------------------------------------
-- 5. Table: storage.file_relationships (Archive & Derivation Lineage)
-- Supports ZIP contents, PDF -> images, raw -> JSON, and raw/processed -> Parquet.
-- -----------------------------------------------------------------------------

CREATE TABLE storage.file_relationships (
    relationship_id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    parent_file_id          UUID NOT NULL
                                REFERENCES storage.stored_files (file_id)
                                ON DELETE RESTRICT,
    child_file_id           UUID NOT NULL
                                REFERENCES storage.stored_files (file_id)
                                ON DELETE RESTRICT,
    relationship_type       storage.relationship_type NOT NULL,
    archive_internal_path   TEXT NULL,
    page_number             INTEGER NULL,
    sequence_order          INTEGER NULL,
    metadata                JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_file_relationships_no_self_ref
        CHECK (parent_file_id <> child_file_id),
    CONSTRAINT chk_file_relationships_page_positive
        CHECK (page_number IS NULL OR page_number > 0),
    CONSTRAINT chk_file_relationships_seq_nonneg
        CHECK (sequence_order IS NULL OR sequence_order >= 0),
    CONSTRAINT uq_file_relationships_edge
        UNIQUE (parent_file_id, child_file_id, relationship_type)
);

CREATE INDEX idx_file_relationships_parent
    ON storage.file_relationships (parent_file_id, relationship_type);

CREATE INDEX idx_file_relationships_child
    ON storage.file_relationships (child_file_id, relationship_type);

-- -----------------------------------------------------------------------------
-- 6. Table: storage.file_retention_state (S3 Retention & Object Lock Metadata)
-- Mirrors AWS S3 retention/WORM state; AWS S3 enforces actual immutability.
-- -----------------------------------------------------------------------------

CREATE TABLE storage.file_retention_state (
    file_id                         UUID PRIMARY KEY
                                        REFERENCES storage.stored_files (file_id)
                                        ON DELETE CASCADE,
    is_immutable                    BOOLEAN NOT NULL DEFAULT false,
    object_lock_mode                storage.object_lock_mode NOT NULL DEFAULT 'NONE',
    retain_until_date               TIMESTAMPTZ NULL,
    legal_hold_active               BOOLEAN NOT NULL DEFAULT false,
    storage_class                   storage.s3_storage_class NOT NULL DEFAULT 'STANDARD',
    last_s3_sync_at                 TIMESTAMPTZ NULL,
    last_verified_at                TIMESTAMPTZ NULL,
    checksum_verification_status    storage.checksum_status NOT NULL DEFAULT 'unverified',
    updated_at                      TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_retention_date_when_locked
        CHECK (object_lock_mode = 'NONE' OR retain_until_date IS NOT NULL)
);

CREATE INDEX idx_retention_expiry
    ON storage.file_retention_state (retain_until_date)
    WHERE retain_until_date IS NOT NULL;

CREATE INDEX idx_retention_verification_status
    ON storage.file_retention_state (checksum_verification_status, last_verified_at);

-- -----------------------------------------------------------------------------
-- 7. Table: storage.integrity_verifications (Append-Only Checksum Audit Log)
-- Records periodic/on-demand checksum verifications against AWS S3.
-- -----------------------------------------------------------------------------

CREATE TABLE storage.integrity_verifications (
    verification_id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    file_id                 UUID NOT NULL
                                REFERENCES storage.stored_files (file_id)
                                ON DELETE CASCADE,
    expected_sha256         CHAR(64) NOT NULL,
    observed_sha256         CHAR(64) NULL,
    s3_version_id_checked   TEXT NULL,
    verification_status     storage.checksum_status NOT NULL,
    verification_method     TEXT NOT NULL,
    error_details           TEXT NULL,
    verified_at             TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_integrity_expected_sha256
        CHECK (expected_sha256 ~ '^[a-f0-9]{64}$'),
    CONSTRAINT chk_integrity_observed_sha256
        CHECK (observed_sha256 IS NULL OR observed_sha256 ~ '^[a-f0-9]{64}$')
);

CREATE INDEX idx_integrity_verifications_file_time
    ON storage.integrity_verifications (file_id, verified_at DESC);

CREATE INDEX idx_integrity_verifications_failures
    ON storage.integrity_verifications (verification_status)
    WHERE verification_status <> 'verified';
