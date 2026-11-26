# SEPP — Processed Data Architecture: Phase 4 Integration & Validation Review

**Document Status:** Phase 4 Design Review (No SQL Executed, No Infrastructure Modified)  
**Reviewed Artifacts:**
- Permanent Storage: `docs/storage/phase1-storage-architecture.md`, `docs/database/storage/storage-schema.sql`
- Processed Data: `phase1-requirements.md`, `phase2-json-schema.md`, `schemas/*.json`, `phase3-postgresql-design.md`, `processed-data-schema.sql`

---

## 1. Cross-Layer Consistency Review

### 1.1 JSON Schema ↔ PostgreSQL ↔ Permanent Storage Mapping

| JSON Field (`question.schema.json`) | PostgreSQL Representation (`exam_data.*`) | Consistency Status | Notes |
| :--- | :--- | :--- | :--- |
| `question_id` (UUID) | `questions.question_id` (`UUID PK`) | **Consistent** | 1:1 UUID identity across JSON and PostgreSQL. |
| `context_id` (UUID \| null) | `questions.context_id` (`FK -> shared_contexts`) | **Consistent** | Supports 1:N shared passages/case studies. |
| `exam_context.*` | `exam_categories`, `exams`, `exam_sessions`, `exam_papers`, `paper_sections`, `paper_questions` | **Consistent** | Fully normalized hierarchy; supports multi-shift, set codes, and `"OR"` choices. |
| `taxonomy.*` | `subjects`, `chapters`, `micro_concepts`, `question_micro_concepts` | **Consistent** | Supports 5-level taxonomy (`Category → Exam → Subject → Chapter → Micro-Concept`). |
| `question_type`, `language`, `content.stem`, `has_latex` | `questions.question_type`, `language_code`, `stem_markdown`, `has_latex` | **Consistent** | Enum values match 100% between JSON Schema and PostgreSQL DDL. |
| `format_data.*`, `content.sub_questions` | `questions.format_data` (`JSONB`) | **Consistent** | Intentionally kept in `JSONB` for polymorphic non-MCQ formats. |
| `options[]` | `question_options` table | **Consistent** | Normalized rows; supports per-option S3 images via `asset_file_id`. |
| `answer.*` | `question_options.is_correct` + `questions.answer_payload` (`JSONB`) + `answer_key_entries` | **Consistent** | Covers MCQs, numerical ranges, descriptive rubrics, and dropped questions. |
| `explanation.*` | `question_explanations` table | **Minor Gap Found** | JSON supports `explanation.assets[]`, but `exam_data.question_assets` currently has `question_id` and `context_id` FKs without `explanation_id`. **Fix:** Add nullable `explanation_id FK` to `question_assets` before migration. |
| `shared_context.translations[]` | `shared_contexts` table | **Minor Gap Found** | `shared-context.schema.json` supports `translations[]`, but `shared_contexts` lacks a `translations_json JSONB` column. **Fix:** Add `translations_json JSONB NOT NULL DEFAULT '[]'::jsonb` before migration. |
| `source_reference.*` | `questions.raw_file_id`, `extracted_json_file_id -> storage.stored_files(file_id)` | **Consistent** | S3 bucket/key/SHA-256 remain single-sourced in `storage.stored_files`. |
| `relationships[]` | `question_relationships` table | **Consistent** | Deterministic repeat/variant graph; no vector DB or embeddings. |
| `validation.*` | `questions.validation_status`, `confidence_score`, `validation_issues` | **Consistent** | Directly filterable on `questions`. |

### 1.2 Separation of Raw vs. Processed & Reprocessing Safety
- **Raw Isolation:** `exam_papers.raw_file_id`, `shared_contexts.source_file_id`, `questions.raw_file_id`, and `answer_keys.source_file_id` all reference immutable `raw` records in `storage.stored_files` with `ON DELETE RESTRICT`.
- **Reprocessing Safety:** When a paper is reprocessed by a newer pipeline (`pipeline_version = 'v2.0'`), a new JSON artifact is written to S3 `processed/`, registered in `storage.stored_files`, and linked via `questions.extracted_json_file_id`. The immutable `raw` PDF in S3 is never modified or overwritten.

---

## 2. Data Integrity Review

| Integrity Dimension | Current Protection | Identified Gap / Pre-Migration Polish |
| :--- | :--- | :--- |
| **Duplicate Question Handling** | `questions.content_hash` (indexed `CHAR(64)`) detects exact text repeats; `question_relationships` tracks `exact_repeat`, `paraphrased_repeat`, and `numerical_variation`. | None — solid deterministic design. |
| **Question Versioning** | `pipeline_version` and `updated_at` track extraction version. | Full edit-history audit table is intentionally deferred for MVP; `updated_at` + `validation_status` is sufficient for Phase 1 launch. |
| **Multiple Answer Keys** | `answer_keys` + `answer_key_entries` support provisional, final, and dropped-question revisions. | **Add partial unique index:** `CREATE UNIQUE INDEX uq_answer_keys_canonical ON exam_data.answer_keys (paper_id) WHERE is_canonical = true;` to guarantee at most one canonical key per paper. |
| **Missing Answers / Explanations** | `answer_payload` defaults to `'{}'`, `question_explanations` is 0..N, and `validation_status` flags `unverified` items. | **Add partial unique index:** `CREATE UNIQUE INDEX uq_explanations_primary ON exam_data.question_explanations (question_id) WHERE is_primary = true;`. |
| **Invalid Question Options** | `UNIQUE (question_id, option_label)` prevents duplicate option labels; `ON DELETE CASCADE` cleans orphaned options. | Application/JSON Schema validator enforces min 2 options for MCQ types before DB insert. |
| **Broken S3 References** | Every S3 reference is a Foreign Key to `storage.stored_files(file_id)` with `ON DELETE RESTRICT`. | Guaranteed at DB level; physical S3 existence is audited via `storage.integrity_verifications`. |
| **Missing Taxonomy Mappings** | `questions.subject_id` is `NOT NULL`; `question_micro_concepts` enforces valid `micro_concept_id` FKs. | Application validation ensures at least one `micro_concept` tag before setting `validation_status = 'verified'`. |
| **Language Consistency** | `language_code` on `questions` and `UNIQUE (question_id, language_code)` on `question_translations`. | Add `CHECK (language_code ~ '^[a-z]{2}(-[A-Z]{2})?$')` on `questions` and `question_translations` to match JSON Schema regex. |
| **Referential Integrity** | All 19 tables use strict UUID primary keys and explicit `ON DELETE RESTRICT` / `CASCADE` / `SET NULL` rules. | Verified clean — no circular cascades or orphaned child records possible. |

---

## 3. MVP Complexity & Scalability Evaluation

### Essential MVP Tables (15 Tables)
Required immediately to ingest papers, store all 4 exam verticals, and power Module 2 trend intelligence:
- **Hierarchy:** `exam_categories`, `exams`, `exam_sessions`, `exam_papers`, `paper_sections`
- **Taxonomy:** `subjects`, `chapters`, `micro_concepts`, `question_micro_concepts`
- **Core Content:** `shared_contexts`, `questions`, `paper_questions`, `question_options`, `question_explanations`, `question_assets`

### Deferrable Post-MVP Tables (4 Tables)
Can be created in the initial migration (low cost) or populated in a later sprint:
- `answer_keys` & `answer_key_entries` (can start with `question_options.is_correct` + `answer_payload` and activate full multi-key revision tracking when provisional/final key diffs are ingested).
- `question_translations` (needed immediately for bilingual UPSC/SSC/MPSC; deferrable only if MVP starts English-only).
- `question_relationships` (deferrable until sufficient 10-year volume is ingested to run cross-year repeat detection).

### Scalability & Performance Notes
- **PostgreSQL Operational Scale:** 10 years across 4 verticals (~500k–2M questions) is well within standard Supabase PostgreSQL capacity with the designed B-tree indexes.
- **Avoid Premature `JSONB` GIN Indexes:** Do not add GIN indexes on `format_data` or `answer_payload` unless queries filter inside those JSONB keys; keep analytical filters on typed relational columns (`subject_id`, `micro_concept_id`, `blooms_level`, `difficulty`, `question_type`).
- **Heavy 10-Year Trend Analytics:** Offload bulk multi-year aggregations to S3 `curated/` Parquet tables as designed in Phase 1.

---

## 4. Final Recommendation

**Verdict: READY FOR IMPLEMENTATION (Conditional Go)**

The processed data database design is **architecturally sound, normalized, and aligned** with both the permanent storage layer (`storage.*`) and the RFP's Module 1 & Module 2 requirements.

Before executing `processed-data-schema.sql` against Supabase in the implementation phase, apply these **4 minor DDL refinements** identified in this review:
1. Add `UNIQUE (paper_id) WHERE is_canonical = true` on `exam_data.answer_keys`.
2. Add `UNIQUE (question_id) WHERE is_primary = true` on `exam_data.question_explanations`.
3. Add nullable `explanation_id UUID REFERENCES exam_data.question_explanations(explanation_id) ON DELETE CASCADE` to `exam_data.question_assets`.
4. Add `translations_json JSONB NOT NULL DEFAULT '[]'::jsonb` to `exam_data.shared_contexts` and ISO 639-1 `CHECK` constraints on `language_code`.
