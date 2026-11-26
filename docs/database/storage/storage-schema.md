# SEPP — Phase 2: Permanent Storage Database Schema

**Document Status:** Architectural Design Proposal (Phase 2 — No SQL Executed Against Supabase)  
**Database Engine:** PostgreSQL (Supabase)  
**PostgreSQL Schema:** `storage`  
**Paired Object Store:** AWS S3 (`s3://exam-prep-datalake-c259b675`, region `ap-south-1`)

---

## 1. Overview

The `storage` PostgreSQL schema serves as the **metadata registry, lineage graph, and deduplication catalog** for all examination sources and files permanently archived in AWS S3.

- **AWS S3** is the system of record for file bytes, versioning, lifecycle tiering, and cryptographic WORM immutability (Object Lock).
- **Supabase PostgreSQL** is the system of record for source attribution, URL-only registrations, SHA-256 deduplication lookups, parent-child archive/derivation relationships, and mirrored retention/verification telemetry.

---

## 2. Custom PostgreSQL Enums

| Enum Type | Allowed Values | Purpose |
| :--- | :--- | :--- |
| `storage.source_type` | `pdf`, `image`, `url`, `zip`, `document`, `other` | Classifies the original source format or URL-only entry. |
| `storage.storage_layer` | `raw`, `processed`, `curated` | Maps directly to the 3 Phase 1 S3 logical zones (`raw/`, `processed/`, `curated/`). |
| `storage.file_status` | `pending_upload`, `active`, `superseded`, `archived`, `quarantined`, `deleted_marker` | Tracks lifecycle state of the registered S3 object. |
| `storage.relationship_type` | `extracted_from_zip`, `derived_image`, `extracted_json`, `curated_parquet`, `processing_log`, `reprocessed_version`, `companion_asset` | Defines parent-child archive and derivation lineage. |
| `storage.object_lock_mode` | `NONE`, `GOVERNANCE`, `COMPLIANCE` | Mirrors S3 Object Lock retention mode. |
| `storage.checksum_status` | `unverified`, `verified`, `mismatch`, `missing_in_s3` | Tracks integrity verification outcome. |
| `storage.s3_storage_class` | `STANDARD`, `STANDARD_IA`, `INTELLIGENT_TIERING`, `GLACIER_IR`, `GLACIER`, `DEEP_ARCHIVE` | Mirrors the current S3 storage tier. |

---

## 3. Table Definitions

### 3.1 `storage.sources` — Source Registry
**Purpose:** Registers every original examination source (URL-only or file-backed) with attribution and exam context. Supports registering URL-only sources before or without archiving a file.

| Column | Data Type | Nullable | Default / Constraint | Description |
| :--- | :--- | :--- | :--- | :--- |
| `source_id` | `UUID` | NOT NULL | `PRIMARY KEY DEFAULT gen_random_uuid()` | Unique source identifier. |
| `source_name` | `TEXT` | NOT NULL | `CHECK (length(trim(source_name)) > 0)` | Human-readable title of the source. |
| `source_type` | `storage.source_type` | NOT NULL | — | Type of original source (`pdf`, `image`, `url`, `zip`, `document`, `other`). |
| `original_filename` | `TEXT` | NULL | — | Original filename as acquired (NULL for URL-only sources). |
| `original_url` | `TEXT` | NULL | — | Original acquisition URL where available. |
| `source_domain` | `TEXT` | NULL | — | Hostname/domain of `original_url` (e.g., `jeemain.nta.ac.in`). |
| `source_attribution` | `TEXT` | NULL | — | Issuing authority or publisher (e.g., `NTA`, `UPSC`, `CBSE`). |
| `exam_category` | `TEXT` | NULL | — | Top-level exam category (e.g., `engineering`, `medical`). |
| `exam_name` | `TEXT` | NULL | — | Standardized exam name (e.g., `jee-main`, `neet-ug`). |
| `exam_year` | `SMALLINT` | NULL | `CHECK (exam_year BETWEEN 1950 AND 2100)` | 4-digit examination year where known. |
| `subject` | `TEXT` | NULL | — | Subject or combined stream (e.g., `pcm`, `physics`). |
| `paper_or_shift` | `TEXT` | NULL | — | Paper code, set, or shift (e.g., `jan-27-shift-1`, `code-f1`). |
| `description` | `TEXT` | NULL | — | Free-text description or acquisition notes. |
| `metadata` | `JSONB` | NOT NULL | `DEFAULT '{}'::jsonb` | Sparse, exam-specific attributes (justified: avoids wide nullable columns for rare source fields). |
| `registered_at` | `TIMESTAMPTZ` | NOT NULL | `DEFAULT now()` | Timestamp when source was registered. |
| `updated_at` | `TIMESTAMPTZ` | NOT NULL | `DEFAULT now()` | Last metadata update timestamp. |

- **Constraints:** `chk_sources_locator` ensures `original_url IS NOT NULL OR original_filename IS NOT NULL`.
- **Indexes:**
  - `idx_sources_exam_lookup` on `(exam_category, exam_name, exam_year)`
  - `idx_sources_domain` on `(source_domain)`
  - `idx_sources_original_url` on `(original_url)` WHERE `original_url IS NOT NULL`

---

### 3.2 `storage.stored_files` — Stored File Registry
**Purpose:** Tracks every physical object archived in AWS S3 across `raw`, `processed`, and `curated` layers, including its SHA-256 checksum and S3 version ID.

| Column | Data Type | Nullable | Default / Constraint | Description |
| :--- | :--- | :--- | :--- | :--- |
| `file_id` | `UUID` | NOT NULL | `PRIMARY KEY DEFAULT gen_random_uuid()` | Unique stored file identifier. |
| `primary_source_id` | `UUID` | NOT NULL | `FK -> storage.sources(source_id) ON DELETE RESTRICT` | Original source that first produced/archived this file. |
| `s3_bucket` | `TEXT` | NOT NULL | — | AWS S3 bucket name (e.g., `exam-prep-datalake-c259b675`). |
| `s3_key` | `TEXT` | NOT NULL | — | Full logical S3 object key. |
| `s3_version_id` | `TEXT` | NULL | — | AWS S3 `VersionId` (NULL until S3 Versioning is enabled). |
| `storage_layer` | `storage.storage_layer` | NOT NULL | — | `raw`, `processed`, or `curated`. |
| `original_filename` | `TEXT` | NOT NULL | — | Original filename (or artifact filename for processed/curated). |
| `mime_type` | `TEXT` | NOT NULL | — | IANA MIME type (e.g., `application/pdf`, `image/png`, `application/vnd.apache.parquet`). |
| `file_extension` | `TEXT` | NOT NULL | — | Lowercase extension without dot (e.g., `pdf`, `jpg`, `zip`, `json`, `parquet`). |
| `file_size_bytes` | `BIGINT` | NOT NULL | `CHECK (file_size_bytes >= 0)` | Exact file size in bytes. |
| `sha256_checksum` | `CHAR(64)` | NOT NULL | `CHECK (sha256_checksum ~ '^[a-f0-9]{64}$')` | Lowercase hex SHA-256 digest of file bytes. |
| `pipeline_version` | `TEXT` | NULL | — | Extraction/transformation pipeline version (NULL for `raw`). |
| `file_status` | `storage.file_status` | NOT NULL | `DEFAULT 'active'` | Current registry status of the S3 object. |
| `uploaded_at` | `TIMESTAMPTZ` | NOT NULL | `DEFAULT now()` | Timestamp when object was uploaded to S3. |
| `updated_at` | `TIMESTAMPTZ` | NOT NULL | `DEFAULT now()` | Last registry update timestamp. |

- **Unique Index:** `uq_stored_files_s3_object_version` on `(s3_bucket, s3_key, COALESCE(s3_version_id, ''))` — prevents duplicate registration of the exact same S3 object version.
- **Indexes:**
  - `idx_stored_files_sha256` on `(sha256_checksum)` — fast global duplicate detection.
  - `idx_stored_files_layer_sha256` on `(storage_layer, sha256_checksum)` — fast `raw` dedup checks.
  - `idx_stored_files_primary_source` on `(primary_source_id)` — fast lookup of files by source.
  - `idx_stored_files_status` on `(file_status)`.

---

### 3.3 `storage.source_file_links` — Source-to-File Deduplication Mapping
**Purpose:** Many-to-many bridge between `storage.sources` and `storage.stored_files`. Allows multiple distinct source records (e.g., different URLs or mirrors hosting identical PDF bytes) to reference a single archived S3 file **without** discarding source provenance or duplicating S3 storage.

| Column | Data Type | Nullable | Default / Constraint | Description |
| :--- | :--- | :--- | :--- | :--- |
| `link_id` | `UUID` | NOT NULL | `PRIMARY KEY DEFAULT gen_random_uuid()` | Unique link identifier. |
| `source_id` | `UUID` | NOT NULL | `FK -> storage.sources(source_id) ON DELETE RESTRICT` | Registered source. |
| `file_id` | `UUID` | NOT NULL | `FK -> storage.stored_files(file_id) ON DELETE RESTRICT` | Archived S3 file. |
| `is_primary_source` | `BOOLEAN` | NOT NULL | `DEFAULT false` | `true` for the source that originally uploaded the file. |
| `is_deduplicated_reference` | `BOOLEAN` | NOT NULL | `DEFAULT false` | `true` when this source matched an existing SHA-256 and avoided re-uploading. |
| `linked_at` | `TIMESTAMPTZ` | NOT NULL | `DEFAULT now()` | Timestamp when the association was recorded. |

- **Unique Constraint:** `uq_source_file_links_pair` on `(source_id, file_id)`.
- **Indexes:** `idx_source_file_links_file_id` on `(file_id)`.

---

### 3.4 `storage.file_relationships` — Archive & Derivation Lineage
**Purpose:** Directed acyclic graph (DAG) of parent-child relationships between stored files: ZIP archives → extracted child files, original PDFs → cropped diagrams/images, raw files → extracted JSON, and raw/processed files → curated Parquet tables.

| Column | Data Type | Nullable | Default / Constraint | Description |
| :--- | :--- | :--- | :--- | :--- |
| `relationship_id` | `UUID` | NOT NULL | `PRIMARY KEY DEFAULT gen_random_uuid()` | Unique relationship identifier. |
| `parent_file_id` | `UUID` | NOT NULL | `FK -> storage.stored_files(file_id) ON DELETE RESTRICT` | Upstream source/archive file (e.g., ZIP or raw PDF). |
| `child_file_id` | `UUID` | NOT NULL | `FK -> storage.stored_files(file_id) ON DELETE RESTRICT` | Downstream extracted/derived file (e.g., extracted PDF, image, JSON, Parquet). |
| `relationship_type` | `storage.relationship_type` | NOT NULL | — | Nature of the parent-child relationship. |
| `archive_internal_path` | `TEXT` | NULL | — | Relative path inside a ZIP archive (when `extracted_from_zip`). |
| `page_number` | `INTEGER` | NULL | `CHECK (page_number IS NULL OR page_number > 0)` | Source page number (when derived from a multi-page PDF). |
| `sequence_order` | `INTEGER` | NULL | `CHECK (sequence_order IS NULL OR sequence_order >= 0)` | Ordering index for multi-file extractions. |
| `metadata` | `JSONB` | NOT NULL | `DEFAULT '{}'::jsonb` | Optional extraction context (e.g., bounding box, pipeline run ID). |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | `DEFAULT now()` | Timestamp when relationship was recorded. |

- **Constraints:**
  - `chk_file_relationships_no_self_ref`: `CHECK (parent_file_id <> child_file_id)`.
  - `uq_file_relationships_edge`: `UNIQUE (parent_file_id, child_file_id, relationship_type)`.
- **Indexes:**
  - `idx_file_relationships_parent` on `(parent_file_id, relationship_type)`
  - `idx_file_relationships_child` on `(child_file_id, relationship_type)`

---

### 3.5 `storage.file_retention_state` — S3 Retention, Object Lock & Lifecycle Metadata
**Purpose:** 1:1 companion table to `storage.stored_files` that mirrors S3 Object Lock, Legal Hold, storage class, and latest checksum verification status. **Note:** PostgreSQL only records and audits this state; AWS S3 enforces actual immutability.

| Column | Data Type | Nullable | Default / Constraint | Description |
| :--- | :--- | :--- | :--- | :--- |
| `file_id` | `UUID` | NOT NULL | `PRIMARY KEY, FK -> storage.stored_files(file_id) ON DELETE CASCADE` | 1:1 reference to `storage.stored_files`. |
| `is_immutable` | `BOOLEAN` | NOT NULL | `DEFAULT false` | `true` when S3 Object Lock retention or Legal Hold is confirmed active. |
| `object_lock_mode` | `storage.object_lock_mode` | NOT NULL | `DEFAULT 'NONE'` | `NONE`, `GOVERNANCE`, or `COMPLIANCE`. |
| `retain_until_date` | `TIMESTAMPTZ` | NULL | — | S3 Object Lock retention expiry timestamp (e.g., +10 years). |
| `legal_hold_active` | `BOOLEAN` | NOT NULL | `DEFAULT false` | Mirrors S3 Object Lock Legal Hold (`ON`/`OFF`). |
| `storage_class` | `storage.s3_storage_class` | NOT NULL | `DEFAULT 'STANDARD'` | Current S3 storage tier (`STANDARD`, `STANDARD_IA`, `GLACIER_IR`, etc.). |
| `last_s3_sync_at` | `TIMESTAMPTZ` | NULL | — | Last time retention/lifecycle metadata was synced from AWS S3. |
| `last_verified_at` | `TIMESTAMPTZ` | NULL | — | Last time a checksum integrity verification completed. |
| `checksum_verification_status` | `storage.checksum_status` | NOT NULL | `DEFAULT 'unverified'` | Latest integrity status (`unverified`, `verified`, `mismatch`, `missing_in_s3`). |
| `updated_at` | `TIMESTAMPTZ` | NOT NULL | `DEFAULT now()` | Last update timestamp. |

- **Constraints:** `chk_retention_date_when_locked` ensures `object_lock_mode = 'NONE' OR retain_until_date IS NOT NULL`.
- **Indexes:**
  - `idx_retention_expiry` on `(retain_until_date)` WHERE `retain_until_date IS NOT NULL`
  - `idx_retention_verification_status` on `(checksum_verification_status, last_verified_at)`

---

### 3.6 `storage.integrity_verifications` — Checksum Verification Audit Log
**Purpose:** Append-only audit log recording periodic or on-demand checksum checks verifying that S3 objects still match their original SHA-256 digests.

| Column | Data Type | Nullable | Default / Constraint | Description |
| :--- | :--- | :--- | :--- | :--- |
| `verification_id` | `UUID` | NOT NULL | `PRIMARY KEY DEFAULT gen_random_uuid()` | Unique verification run record ID. |
| `file_id` | `UUID` | NOT NULL | `FK -> storage.stored_files(file_id) ON DELETE CASCADE` | Verified S3 file. |
| `expected_sha256` | `CHAR(64)` | NOT NULL | `CHECK (expected_sha256 ~ '^[a-f0-9]{64}$')` | Original SHA-256 recorded at upload. |
| `observed_sha256` | `CHAR(64)` | NULL | `CHECK (observed_sha256 IS NULL OR observed_sha256 ~ '^[a-f0-9]{64}$')` | SHA-256 observed from S3 (NULL if object missing). |
| `s3_version_id_checked` | `TEXT` | NULL | — | Exact S3 `VersionId` checked. |
| `verification_status` | `storage.checksum_status` | NOT NULL | — | Outcome (`verified`, `mismatch`, `missing_in_s3`). |
| `verification_method` | `TEXT` | NOT NULL | — | Method used (e.g., `s3_head_checksum`, `full_stream_rehash`). |
| `error_details` | `TEXT` | NULL | — | Diagnostic details on mismatch or S3 error. |
| `verified_at` | `TIMESTAMPTZ` | NOT NULL | `DEFAULT now()` | Timestamp of verification check. |

- **Indexes:**
  - `idx_integrity_verifications_file_time` on `(file_id, verified_at DESC)`
  - `idx_integrity_verifications_failures` on `(verification_status)` WHERE `verification_status <> 'verified'`
