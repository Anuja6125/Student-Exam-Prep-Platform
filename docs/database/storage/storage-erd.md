# SEPP — Phase 2: Permanent Storage Entity Relationship Diagram (ERD)

This ERD illustrates the normalized `storage` schema in Supabase PostgreSQL that tracks registered examination sources, permanently archived AWS S3 objects, deduplication links, parent-child archive/derivation lineage, S3 retention metadata, and integrity verification history.

```mermaid
erDiagram
    SOURCES {
        uuid source_id PK
        text source_name
        source_type source_type
        text original_filename
        text original_url
        text source_domain
        text source_attribution
        text exam_category
        text exam_name
        smallint exam_year
        text subject
        text paper_or_shift
        text description
        jsonb metadata
        timestamptz registered_at
        timestamptz updated_at
    }

    STORED_FILES {
        uuid file_id PK
        uuid primary_source_id FK
        text s3_bucket
        text s3_key
        text s3_version_id
        storage_layer storage_layer
        text original_filename
        text mime_type
        text file_extension
        bigint file_size_bytes
        char64 sha256_checksum
        text pipeline_version
        file_status file_status
        timestamptz uploaded_at
        timestamptz updated_at
    }

    SOURCE_FILE_LINKS {
        uuid link_id PK
        uuid source_id FK
        uuid file_id FK
        boolean is_primary_source
        boolean is_deduplicated_reference
        timestamptz linked_at
    }

    FILE_RELATIONSHIPS {
        uuid relationship_id PK
        uuid parent_file_id FK
        uuid child_file_id FK
        relationship_type relationship_type
        text archive_internal_path
        integer page_number
        integer sequence_order
        jsonb metadata
        timestamptz created_at
    }

    FILE_RETENTION_STATE {
        uuid file_id PK, FK
        boolean is_immutable
        object_lock_mode object_lock_mode
        timestamptz retain_until_date
        boolean legal_hold_active
        s3_storage_class storage_class
        timestamptz last_s3_sync_at
        timestamptz last_verified_at
        checksum_status checksum_verification_status
        timestamptz updated_at
    }

    INTEGRITY_VERIFICATIONS {
        uuid verification_id PK
        uuid file_id FK
        char64 expected_sha256
        char64 observed_sha256
        text s3_version_id_checked
        checksum_status verification_status
        text verification_method
        text error_details
        timestamptz verified_at
    }

    SOURCES ||--o{ STORED_FILES : "primary_source_of (0..N, allows URL-only)"
    SOURCES ||--o{ SOURCE_FILE_LINKS : "has_links"
    STORED_FILES ||--o{ SOURCE_FILE_LINKS : "referenced_by_sources (dedup)"
    STORED_FILES ||--o{ FILE_RELATIONSHIPS : "parent_file (ZIP, raw PDF)"
    STORED_FILES ||--o{ FILE_RELATIONSHIPS : "child_file (extracted, derived)"
    STORED_FILES ||--|| FILE_RETENTION_STATE : "tracks_s3_retention_1to1"
    STORED_FILES ||--o{ INTEGRITY_VERIFICATIONS : "audited_by"
```

## Key Relationship Patterns Supported
1. **URL-Only Sources:** A `SOURCES` row can exist with zero `STORED_FILES` or `SOURCE_FILE_LINKS` rows.
2. **Content Deduplication Without Losing Provenance:** Two distinct `SOURCES` rows (e.g., different URLs) can link to the same `STORED_FILES` row via `SOURCE_FILE_LINKS`.
3. **ZIP Archive Unpacking:** One parent `STORED_FILES` row (`zip` in `raw`) links to many child `STORED_FILES` rows via `FILE_RELATIONSHIPS` (`relationship_type = 'extracted_from_zip'`, with `archive_internal_path`).
4. **Derived & Processed Artifacts:** One raw `STORED_FILES` row links to many `processed` (`derived_image`, `extracted_json`, `processing_log`) and `curated` (`curated_parquet`) child `STORED_FILES` rows.
5. **S3 Retention & Integrity Tracking:** Every `STORED_FILES` row has a 1:1 `FILE_RETENTION_STATE` record and an append-only `INTEGRITY_VERIFICATIONS` history.
