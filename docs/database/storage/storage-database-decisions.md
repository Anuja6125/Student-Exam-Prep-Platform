# SEPP — Phase 2: Permanent Storage Database Design Decisions

This document explains the architectural rationale behind the `storage` PostgreSQL schema designed for Supabase.

---

## 1. S3 vs. PostgreSQL Responsibility Separation

A strict boundary is maintained between **AWS S3** (object storage) and **Supabase PostgreSQL** (metadata registry):

| Responsibility | AWS S3 (`exam-prep-datalake-c259b675`) | Supabase PostgreSQL (`storage` schema) |
| :--- | :--- | :--- |
| **File Bytes** | Stores immutable raw PDFs, images, ZIPs, processed JSON, and curated Parquet. | **Never** stores binary file payloads (`BYTEA`). Stores only S3 references (`s3_bucket`, `s3_key`, `s3_version_id`). |
| **Immutability Enforcement** | **Enforces** WORM immutability via S3 Versioning, Object Lock (Governance/Compliance), Legal Holds, and IAM/Bucket Policies. | **Mirrors and audits** retention state (`file_retention_state`) for queryability and compliance reporting. PostgreSQL cannot enforce S3 immutability. |
| **Source Provenance & Lineage** | Stores basic `x-amz-meta-*` headers on individual objects. | Authoritative relational catalog for URL-only sources, multi-source deduplication links, and parent-child archive/derivation graphs. |
| **Integrity Verification** | Computes and validates native `SHA-256` checksum on `PutObject`. | Stores expected `sha256_checksum` and maintains an append-only `integrity_verifications` audit trail. |

---

## 2. Deduplication Approach (Preserving Source Provenance)

**Requirement:** Avoid unnecessary duplicate S3 storage while **never silently discarding** different source records that refer to identical file content.

- **Design:** `storage.sources` is separated from `storage.stored_files` and connected via the `storage.source_file_links` bridge table.
- **How it works:**
  1. When a new source (e.g., an exam paper mirrored on a second portal) is registered, a new row is always inserted into `storage.sources` with its own `original_url`, `source_domain`, and `registered_at`.
  2. Before uploading to S3, the `sha256_checksum` is checked against `storage.stored_files` (using `idx_stored_files_layer_sha256` where `storage_layer = 'raw'`).
  3. If an active `raw` file with the exact same `sha256_checksum` already exists, **no duplicate S3 upload occurs**. Instead, a row is inserted into `storage.source_file_links` connecting the new `source_id` to the existing `file_id` with `is_deduplicated_reference = true`.
  4. Result: Zero wasted S3 storage, full auditability of every URL/mirror where the paper was found.

---

## 3. Retention Metadata Approach

- **Dedicated 1:1 Table (`storage.file_retention_state`):** Rather than mixing mutable S3 lifecycle/verification telemetry into `storage.stored_files` (whose core identity—bucket, key, version, SHA-256—is immutable once written), retention and verification status live in `storage.file_retention_state`.
- **Append-Only Audit Log (`storage.integrity_verifications`):** Every periodic checksum verification appends a row here and updates `last_verified_at` and `checksum_verification_status` on `storage.file_retention_state`, providing both fast current-state queries and full forensic history.

---

## 4. Key Schema Engineering Decisions

1. **Dedicated `storage` Schema:** Isolates permanent data-lake registry tables from future application/question-bank tables in `public`, enabling clean Supabase RLS and role permissions later.
2. **UUID Primary Keys (`gen_random_uuid()`):** Globally unique, safe for distributed ingestion workers, and avoids exposing sequential row counts.
3. **`ON DELETE RESTRICT` on Core Registry Foreign Keys:** Prevents accidental cascading deletion of source records or parent archive references in PostgreSQL.
4. **Expression-Based Unique Index on S3 Object Version:**
   `UNIQUE (s3_bucket, s3_key, COALESCE(s3_version_id, ''))`
   Because `s3_version_id` is `NULL` while S3 Versioning is currently disabled, a standard `UNIQUE (s3_bucket, s3_key, s3_version_id)` constraint in PostgreSQL would treat `NULL <> NULL` and allow duplicate registrations. Using `COALESCE(s3_version_id, '')` prevents duplicates both before and after S3 Versioning is enabled.
5. **Minimal, Justified `JSONB` Usage:** Core fields (exam, year, MIME type, SHA-256, S3 URI, retention mode) are strictly typed relational columns with `CHECK` constraints and enums. `JSONB` is used only in `sources.metadata` and `file_relationships.metadata` for sparse, unstructured attributes (e.g., bounding boxes or rare exam-specific tags).
