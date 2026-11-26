# SEPP — Phase 1: Permanent Data Storage Architecture Design

**Document Status:** Architectural Design Proposal (Phase 1 — No Infrastructure Changes Applied)  
**Target Platform:** Student Exam Prep Platform (SEPP)  
**Cloud Provider & Region:** AWS (`ap-south-1` — Mumbai)  
**Primary Storage Resource:** `s3://exam-prep-datalake-c259b675`  
**RFP Reference:** Section 6 — Detailed Technical Specifications (*Centralized Data Lake: "Immutable raw storage for 10-year PDFs/images + curated Parquet tables for analytics."*)

---

## 1. Storage Architecture Overview

The SEPP Centralized Data Lake is designed to serve as the **permanent, tamper-evident system of record** for 10 years of historical examination materials (question papers, scanned documents, images, archives, and official answer keys) while providing a cleanly separated analytical foundation for downstream processing and curated Apache Parquet datasets.

### Design Principles
1. **Immutable Source of Truth:** Original examination files are stored byte-for-byte as received and are never modified or overwritten by downstream extraction or transformation jobs.
2. **Reprocessability:** Because AI models, OCR engines, and extraction schemas will evolve over 10 years, any raw file must remain retrievable with its original metadata so it can be reprocessed from scratch at any time.
3. **Strict Logical Separation:** Raw source files, intermediate processing outputs, and curated analytics tables live in distinct logical storage zones with independent IAM permissions, retention rules, and lifecycle policies.
4. **Compliance & Data Sovereignty:** All data resides in `ap-south-1` (Mumbai) with encryption at rest (`AES256`) and zero public access, aligning with India's Digital Personal Data Protection (DPDP) Act 2023.

### Currently Provisioned vs. Proposed Target Capabilities

| Capability | Currently Provisioned (As-Is) | Proposed Target Architecture (To-Be) |
| :--- | :--- | :--- |
| **S3 Bucket** | `exam-prep-datalake-c259b675` in `ap-south-1` | Same bucket (or optional split into dedicated raw/curated buckets in future) |
| **Encryption at Rest** | `SSE-S3` (`AES256`) enabled | `SSE-S3` (`AES256`) enforced via bucket policy (optional future upgrade to `SSE-KMS`) |
| **Public Access** | All 4 Block Public Access settings enabled | Unchanged (strictly private) |
| **S3 Versioning** | **Disabled** | **Enabled** (mandatory prerequisite for Object Lock and recovery) |
| **Immutability (WORM)** | **Not configured** | **S3 Object Lock** enabled; Governance Mode initially, Compliance Mode for finalized 10-year retention |
| **Storage Organization** | Flat/empty bucket | 3 logical zones: `raw/`, `processed/`, `curated/` |
| **Integrity & Dedup** | None | Native S3 `SHA-256` checksums + deterministic SHA-256 content-hash key/metadata tracking |
| **Lifecycle Management** | None | Tiered 10-year retention for `raw/`; noncurrent-version cleanup for `processed/` and `curated/` |
| **IAM & Access Control** | Single user `exam-lake-bot` with `s3:*` | Least-privilege prefix-scoped policies; explicit `Deny` on deletes/overwrites in `raw/` |
| **Audit Logging** | None | CloudTrail S3 Data Events / S3 Server Access Logging for `raw/` |

---

## 2. Raw vs. Processed Storage Separation

The data lake is logically divided into three zones within Amazon S3: **`raw/`** (immutable source of truth), **`processed/`** (mutable/versioned extraction artifacts), and **`curated/`** (analytics-ready Parquet tables).

### A. Raw / Immutable Layer (`raw/`)
The `raw/` zone is an append-only archive preserving original source files exactly as acquired.

- **Supported Source Formats:**
  - Native PDFs (`.pdf`)
  - Scanned PDFs (`.pdf`)
  - Original images (`.jpg`, `.jpeg`, `.png`, `.webp`, `.tiff`)
  - Original ZIP archives (`.zip`)
  - Other examination documents (official answer keys, syllabi, errata notices, `.docx`, `.html`)
- **Preservation Guarantees:**
  - Original file bytes are never altered, compressed, or overwritten.
  - Original filename, source URL, and attribution are preserved via **S3 user-defined object metadata (`x-amz-meta-*`)** and a companion immutable JSON manifest (`_manifest.json`) stored alongside or indexed externally.
  - Every upload must include an **S3 native `SHA-256` checksum** (`ChecksumAlgorithm=SHA256`) so S3 validates payload integrity on write and stores the digest natively.
- **Required Object Metadata (`x-amz-meta-*`):**
  - `x-amz-meta-sha256`: Full 64-character hex SHA-256 hash of the original file bytes.
  - `x-amz-meta-original-filename`: URL-encoded original filename as downloaded/uploaded.
  - `x-amz-meta-source-url`: Original acquisition URL (when available).
  - `x-amz-meta-source-attribution`: Issuing body or source (e.g., `nta`, `upsc`, `cbse`, `official-portal`).
  - `x-amz-meta-exam-category`: Top-level category (e.g., `engineering`, `medical`, `civil-services`).
  - `x-amz-meta-exam-name`: Standardized exam identifier (e.g., `jee-main`, `neet-ug`).
  - `x-amz-meta-exam-year`: 4-digit exam year (e.g., `2024`).
  - `x-amz-meta-paper-shift`: Paper/shift identifier (e.g., `shift-1`, `paper-2`, `set-a`).
  - `x-amz-meta-ingested-at`: UTC ISO-8601 timestamp.

### B. Processed Storage Layer (`processed/`)
The `processed/` zone stores all intermediate and derived outputs generated from raw files.

- **Stored Artifacts:**
  - Extracted raw JSON (OCR output, layout analysis, structured question extraction).
  - Processing logs, quality/confidence reports, and run metadata.
  - Extracted supporting assets (cropped diagrams, figures, mathematical equations, tables as `.png`/`.svg`).
- **Mutability:** Processed artifacts may be regenerated, versioned by pipeline run, or cleaned up without ever touching `raw/`.

### C. Curated Analytics Layer (`curated/`)
The `curated/` zone fulfills the RFP requirement for **"curated Parquet tables for analytics."**

- **Stored Artifacts:**
  - Columnar **Apache Parquet** datasets (Snappy or Zstd compressed) optimized for analytical engines (Amazon Athena, AWS Glue, DuckDB, Spark).
  - Structured by logical domain table (e.g., `questions/`, `exam_metadata/`, `topic_distributions/`).

### Lineage: Associating Processed & Curated Artifacts with Original Sources
Processed and curated files **never replace** raw files. Every derived artifact maintains an explicit, immutable back-reference to its source:
1. **Path-level linkage (in `processed/`):** The object key embeds the `source_sha256` prefix (first 12 hex characters) of the parent raw file.
2. **Metadata/Payload-level linkage:** Every extracted JSON document and every Parquet row carries:
   - `source_s3_uri`: Exact `s3://exam-prep-datalake-c259b675/raw/...` URI.
   - `source_version_id`: S3 `VersionId` of the exact raw object version.
   - `source_sha256`: Full 64-character SHA-256 checksum of the raw file.
   - `pipeline_version` & `processing_run_id`: Identifies which extraction logic produced the artifact.

---

## 3. Proposed S3 Object-Key Structure

> **Important S3 Concept:** Amazon S3 is a flat key-value object store. Forward slashes (`/`) in object keys are **logical prefixes**, not physical filesystem directories. Designing clean, deterministic prefixes enables prefix-scoped IAM policies, S3 Lifecycle rules, and Hive-style partition pruning for analytics.

### Naming Conventions
- All path segments use **lowercase alphanumeric characters and hyphens** (`kebab-case`), with no spaces or special characters.
- Use `general` or `all` when a paper spans multiple subjects (e.g., a combined PCM paper).
- Use `default` when an exam has no distinct shift or paper code.
- Embed a **12-character SHA-256 content hash prefix** in raw object keys to guarantee uniqueness and prevent accidental key collisions.

### Key Patterns by Layer

#### 1. Raw Layer (`raw/`)
```text
raw/<exam_category>/<exam_name>/<year>/<subject>/<paper_or_shift>/<sha256_12>_<sanitized_original_filename>
```
**Examples:**
```text
raw/engineering/jee-main/2024/pcm/jan-27-shift-1/a3f9c2e18b4d_jee-main-2024-27jan-s1.pdf
raw/medical/neet-ug/2023/pcb/code-f1/9d4e71b20c8a_neet-2023-code-f1-scan.pdf
raw/civil-services/upsc-cse/2022/gs-paper-1/set-a/4b8c1f09e2a1_upsc-prelims-2022-gs1.zip
raw/engineering/jee-main/2024/pcm/jan-27-shift-1/7c2a91e4f0b3_official-answer-key.pdf
```

#### 2. Processed Layer (`processed/`)
```text
processed/<exam_category>/<exam_name>/<year>/<subject>/<paper_or_shift>/<source_sha256_12>/<pipeline_version>/<artifact_type>/<filename>
```
**Examples:**
```text
processed/engineering/jee-main/2024/pcm/jan-27-shift-1/a3f9c2e18b4d/v1.0/extracted/raw-extraction.json
processed/engineering/jee-main/2024/pcm/jan-27-shift-1/a3f9c2e18b4d/v1.0/assets/q14-circuit-diagram.png
processed/engineering/jee-main/2024/pcm/jan-27-shift-1/a3f9c2e18b4d/v1.0/logs/processing-report.json
```

#### 3. Curated Analytics Layer (`curated/`) — Hive-Style Partitioning
```text
curated/<dataset_name>/exam_category=<category>/exam_name=<exam>/year=<year>/<part-file>.parquet
```
**Examples:**
```text
curated/questions/exam_category=engineering/exam_name=jee-main/year=2024/part-00000.parquet
curated/exam_documents/exam_category=medical/exam_name=neet-ug/year=2023/part-00000.parquet
```

### Duplicate File Handling Strategy
1. **Exact Byte-Level Duplicates (Same `SHA-256`):**
   - Before uploading to `raw/`, the ingestion workflow computes the local `SHA-256` digest.
   - If an object with the same `SHA-256` already exists for that exam/paper (verified via metadata index or S3 prefix check), the upload is **skipped** (idempotent) rather than creating a duplicate copy.
   - If the same file is somehow uploaded twice to the exact same key, S3 Versioning preserves both versions, and Object Lock prevents the original from being deleted.
2. **Logical Duplicates / Better Scans / Revised Keys (Different `SHA-256`, Same Exam/Shift):**
   - Because the 12-character `sha256` prefix is part of the object key, a higher-resolution scan or a revised official answer key produces a **distinct object key** and coexists peacefully alongside the earlier file without overwriting it.
   - Downstream metadata tracks which `sha256` is the primary/canonical version for processing while preserving all historical uploads.

---

## 4. Immutability Strategy

### Accidental Overwrite Protection vs. True WORM Immutability
It is critical to distinguish between operational safety nets and cryptographic/regulatory immutability:

| Mechanism | Protection Level | What It Protects Against | Limitation |
| :--- | :--- | :--- | :--- |
| **S3 Versioning** | Accidental Overwrite & Soft-Delete Protection | Overwriting a key with `PutObject` or issuing a standard `DeleteObject` (creates a Delete Marker instead of erasing data). | A user with `s3:DeleteObjectVersion` (including root or compromised admin credentials) can permanently erase old versions. |
| **IAM Explicit Deny** | Access-Control Guardrail | Prevents `exam-lake-bot` and application roles from calling `DeleteObject` or overwriting `raw/*`. | An AWS account administrator can modify or remove the IAM/Bucket policy. |
| **S3 Object Lock (Governance Mode)** | Protected WORM (with Break-Glass) | Prevents any user—even admins without `s3:BypassGovernanceRetention`—from deleting or shortening retention on locked versions. | Users with explicit `s3:BypassGovernanceRetention` permission can override it if necessary. |
| **S3 Object Lock (Compliance Mode)** | True Cryptographic WORM | **No one—not even the AWS account root user—can delete or overwrite the object version or shorten its retention period** until the retention timer expires. | Irreversible; mistakes (e.g., uploading wrong/corrupt data) still incur storage costs until expiry. |

### Recommended Immutability Configuration
1. **Enable S3 Versioning (Mandatory Prerequisite):**
   - Must be enabled on `exam-prep-datalake-c259b675` before Object Lock can be activated.
2. **Enable S3 Object Lock:**
   - AWS supports enabling S3 Object Lock on **existing versioned buckets** (no need to recreate the bucket, provided Versioning is enabled first).
   - **Per-Object Retention vs. Bucket Default Retention:**
     - Because `exam-prep-datalake-c259b675` will hold both immutable `raw/` files and mutable `processed/` + `curated/` files, **do not** set a 10-year bucket-wide default retention if all three prefixes share one bucket (otherwise `processed/` and `curated/` files would also be locked for 10 years).
     - Instead, apply **per-object retention headers** (`ObjectLockMode` + `ObjectLockRetainUntilDate`) on every `PutObject` into `raw/`, and enforce this via an S3 Bucket Policy that denies `PutObject` to `raw/*` unless Object Lock retention is present (or, alternatively, split `raw/` into a dedicated Object-Lock-only bucket with a 10-year bucket-level default retention).
3. **Governance Mode vs. Compliance Mode Rollout:**
   - **Initial Rollout (Phase 2–3):** Use **Governance Mode** with a 10-year retention period (`3,650 days`). This protects against accidental or malicious deletion by scripts/users while allowing a tightly restricted break-glass admin role to clean up test uploads during early development.
   - **Production Maturity:** Transition `raw/` writes to **Compliance Mode** (10-year retention) once ingestion validation is proven stable, achieving strict WORM compliance.
4. **Legal Holds (`s3:PutObjectLegalHold`):**
   - Apply Legal Holds selectively on specific `raw/` objects when an examination document is subject to a copyright/attribution inquiry, exam-board dispute, or DPDP Act 2023 compliance audit. Legal Holds prevent deletion indefinitely regardless of retention expiry until explicitly lifted.
5. **Accidental Deletion Protection & Recovery:**
   - With Versioning enabled, a standard `DeleteObject` call on `raw/*` only inserts a **Delete Marker**; the original bytes remain intact as a noncurrent version.
   - **Recovery Procedure:** List object versions (`ListObjectVersions`), identify the Delete Marker's `VersionId`, and remove the Delete Marker (or copy the preserved `VersionId` to restore it as the current version).
   - With Object Lock active, even `DeleteObjectVersion` is rejected by AWS S3 until the retention period expires.

---

## 5. Retention and Lifecycle Strategy

To meet the **10-year raw storage requirement** cost-effectively while keeping files retrievable for future reprocessing, apply prefix-scoped S3 Lifecycle rules:

| Prefix / Zone | Storage Class Transitions | Retention / Expiration | Rationale |
| :--- | :--- | :--- | :--- |
| **`raw/`** | Day 0–90: `S3 Standard`<br>Day 90–365: `S3 Standard-IA`<br>Day 365–3650: `S3 Glacier Instant Retrieval` | **Retain for 10 years (3,650 days)** via Object Lock. Do **not** auto-expire. | `Glacier Instant Retrieval` reduces storage cost by ~68% vs. Standard while preserving **millisecond retrieval** for on-demand reprocessing (avoiding multi-hour restore delays). |
| **`processed/`** | Day 0–90: `S3 Standard`<br>Day 90+: `S3 Standard-IA` | Expire **noncurrent versions** after 90 days. | Intermediate JSON and extracted assets can be regenerated from `raw/`; cleaning old versions controls costs. |
| **`curated/`** | Day 0+: `S3 Standard` (or `S3 Intelligent-Tiering`) | Expire **noncurrent versions** after 30 days. | Analytics queries (Athena/Parquet) require low-latency, high-throughput access to active partitions. |
| **Bucket-wide** | N/A | **Abort incomplete multipart uploads** after 7 days. | Prevents orphaned storage charges from interrupted large PDF/ZIP uploads. |

---

## 6. Security and Access Control Recommendations

### Current Risk
The existing IAM user `exam-lake-bot` has an inline policy granting `s3:*` on `exam-prep-datalake-c259b675` and `exam-prep-datalake-c259b675/*`. This violates least privilege because the ingestion bot can currently delete objects, delete versions, or alter bucket configurations.

### Recommended Least-Privilege Model
1. **Ingestion Writer Identity (`exam-lake-bot` — scoped down):**
   - **Allow:** `s3:PutObject`, `s3:PutObjectRetention`, `s3:GetObject`, `s3:HeadObject`, `s3:ListBucket` scoped to `raw/*`.
   - **Explicit Deny:** `s3:DeleteObject`, `s3:DeleteObjectVersion`, `s3:BypassGovernanceRetention`, `s3:PutBucketPolicy`, `s3:PutBucketVersioning`.
2. **Processing / Analytics Identity (future separate IAM role/user):**
   - **Allow:** Read-only (`s3:GetObject`, `s3:ListBucket`) on `raw/*`.
   - **Allow:** Read/Write/Delete on `processed/*` and `curated/*`.
3. **S3 Bucket Policy Guardrails:**
   - **Enforce TLS in Transit:** Explicitly `Deny` all requests where `aws:SecureTransport` is `false`.
   - **Enforce Encryption at Rest:** Explicitly `Deny` `s3:PutObject` if `s3:x-amz-server-side-encryption` is not `AES256`.
   - **Protect Raw Layer:** Explicitly `Deny` `s3:DeleteObject` and `s3:DeleteObjectVersion` on `arn:aws:s3:::exam-prep-datalake-c259b675/raw/*` for all non-break-glass principals.
4. **Auditability & Monitoring:**
   - Enable **AWS CloudTrail S3 Data Events** (or S3 Server Access Logging to a separate logging prefix/bucket) to record every `PutObject`, `GetObject`, and denied `DeleteObject` attempt on `raw/`.

---

## 7. Existing Infrastructure Gaps

Comparing the currently provisioned Terraform state (`terraform/main.tf` and `terraform.tfstate`) against the Phase 1 storage requirements reveals the following gaps:

| # | Gap | Current State | Impact |
| :--- | :--- | :--- | :--- |
| 1 | **S3 Versioning Disabled** | `versioning.enabled = false` | Overwrites immediately destroy original bytes; Object Lock cannot be enabled. |
| 2 | **No S3 Object Lock** | `object_lock_enabled = false` | Fails RFP requirement for **immutable** 10-year raw storage (no WORM guarantee). |
| 3 | **No Lifecycle Policies** | `lifecycle_rule = []` | 10-year raw files stay in expensive `S3 Standard`; incomplete multipart uploads never clean up. |
| 4 | **Overly Permissive IAM** | `exam-lake-bot` has `s3:*` | Ingestion scripts can accidentally or maliciously delete raw data or modify bucket settings. |
| 5 | **No Bucket Policy** | `policy = ""` | No enforcement of TLS (`aws:SecureTransport`) or encryption headers on upload. |
| 6 | **No Audit Logging** | `logging = []` | No forensic trail of who accessed or attempted to modify/delete raw exam files. |
| 7 | **Local Terraform State** | `terraform/terraform.tfstate` stored locally | Risk of state loss or secret exposure; should move to encrypted remote S3 backend in future. |

---

## 8. Required Future Infrastructure Changes

> **Note:** Per Phase 1 restrictions, **none** of the following changes have been applied. They form the exact implementation checklist for Phase 2 (Infrastructure Hardening) once this architecture is approved.

1. **Enable S3 Versioning** on `exam-prep-datalake-c259b675` (`aws_s3_bucket_versioning`).
2. **Enable S3 Object Lock** on `exam-prep-datalake-c259b675` (`aws_s3_bucket_object_lock_configuration`) — *prerequisite: Step 1 must be applied first*.
   - *(Decision point before Phase 2: confirm whether to use per-object retention on `raw/` in the single bucket, or provision a dedicated `raw` bucket with a 10-year bucket-level default retention.)*
3. **Configure S3 Lifecycle Rules** (`aws_s3_bucket_lifecycle_configuration`) for `raw/`, `processed/`, `curated/`, and 7-day incomplete multipart upload abort.
4. **Tighten IAM Policy** for `exam-lake-bot` to least-privilege prefix-scoped permissions with explicit `Deny` on destructive actions.
5. **Attach S3 Bucket Policy** (`aws_s3_bucket_policy`) enforcing TLS (`aws:SecureTransport`), `AES256` encryption, and delete protection on `raw/*`.
6. **Enable Audit Logging** (CloudTrail S3 Data Events or S3 Server Access Logging).

---

## 9. Architecture Diagram

```mermaid
flowchart TD
    subgraph Sources["Original Examination Sources"]
        S1["Native & Scanned PDFs"]
        S2["Original Images (JPG/PNG)"]
        S3["ZIP Archives & Answer Keys"]
    end

    subgraph IAM["Least-Privilege Access Control (Proposed)"]
        Bot["exam-lake-bot (Write-Only raw/, Explicit Deny Delete)"]
        ProcRole["Processing & Analytics Role (Read raw/, R/W processed & curated)"]
    end

    subgraph S3["AWS S3 Bucket: exam-prep-datalake-c259b675 (ap-south-1 | AES256 | Private)"]
        subgraph RawZone["raw/ — Immutable WORM Layer (Versioning + Object Lock)"]
            R1["raw/{category}/{exam}/{year}/{subject}/{shift}/{sha256_12}_{filename}"]
            R2["S3 Native SHA-256 Checksum + x-amz-meta-* Attribution"]
            R3["Lifecycle: Standard (90d) -> Standard-IA (1y) -> Glacier Instant Retrieval (10y)"]
        end

        subgraph ProcZone["processed/ — Derived Artifacts Layer"]
            P1["processed/.../{source_sha256_12}/{pipeline_ver}/extracted/*.json"]
            P2["processed/.../{source_sha256_12}/{pipeline_ver}/assets/*.png"]
            P3["Lifecycle: Standard -> Standard-IA (90d) | Expire Noncurrent (90d)"]
        end

        subgraph CuratedZone["curated/ — Analytics Layer (Hive-Partitioned Parquet)"]
            C1["curated/{dataset}/exam_category=.../exam_name=.../year=.../*.parquet"]
            C2["Lineage Columns: source_s3_uri, source_version_id, source_sha256"]
            C3["Storage: S3 Standard / Intelligent-Tiering | Expire Noncurrent (30d)"]
        end
    end

    Sources --> Bot
    Bot -->|"PutObject + SHA256 + Object Lock"| RawZone
    RawZone -.->|"Read-Only (Reprocessable)"| ProcRole
    ProcRole -->|"Write Extracted JSON & Assets"| ProcZone
    ProcRole -->|"Write Curated Parquet"| CuratedZone
    ProcZone -.->|"Linked via source_sha256"| RawZone
    CuratedZone -.->|"Linked via source_s3_uri & version_id"| RawZone
```

---

## 10. Design Decisions and Justifications

| Decision | Choice | Justification |
| :--- | :--- | :--- |
| **Bucket Topology** | Single bucket (`exam-prep-datalake-c259b675`) with 3 logical prefixes (`raw/`, `processed/`, `curated/`) | Reuses existing provisioned infrastructure with zero disruption. Logical prefixes support independent IAM policies and Lifecycle rules. *(Note: If strict bucket-level default WORM retention is later preferred over per-object retention, `raw/` can be isolated into a dedicated bucket.)* |
| **Object Lock Mode** | **Governance Mode** initially -> **Compliance Mode** in production | Governance Mode prevents accidental/script deletion immediately while allowing break-glass cleanup during early ingestion testing. Compliance Mode provides true regulatory WORM once ingestion pipelines are validated. |
| **Integrity & Deduplication** | Native S3 `SHA-256` checksum + 12-char `sha256` prefix in `raw/` keys | Guarantees end-to-end byte integrity on upload, prevents key collisions for revised scans/keys of the same exam, and enables deterministic lineage from `processed/` and `curated/` back to `raw/`. |
| **10-Year Archive Tier** | `S3 Glacier Instant Retrieval` (instead of `Glacier Deep Archive`) | Deep Archive requires 12–48 hour restore jobs before files can be read. `Glacier Instant Retrieval` delivers major cost savings while keeping millisecond access for on-demand AI/OCR reprocessing. |
| **Curated Format & Layout** | Apache Parquet with Hive-style partitioning (`exam_category=.../exam_name=.../year=.../`) | Directly satisfies RFP Section 6 ("curated Parquet tables for analytics") and enables zero-ETL partition pruning in Amazon Athena, AWS Glue, and DuckDB. |
