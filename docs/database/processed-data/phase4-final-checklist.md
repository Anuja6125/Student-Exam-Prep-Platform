# SEPP — Processed Data Architecture: Phase 4 Final Readiness Checklist

**Overall Verdict:** **READY FOR IMPLEMENTATION (Conditional Go — apply 4 minor DDL refinements listed below before executing against Supabase)**

---

## 1. Architecture & Consistency Checklist

- [x] **All 4 Exam Verticals Supported:** School Boards, College Entrances, Central Govt, and State Govt exams unified under one `exam_data` schema.
- [x] **Non-MCQ Formats Supported:** Single/Multi-MCQ, Numerical, Assertion-Reason, Match-the-Following, Multi-Statement, Case-Study/Passage, Fill-in-the-Blank, and Descriptive/Essay.
- [x] **Zero Duplication of Permanent Storage:** All S3 references point to `storage.stored_files(file_id)` via `ON DELETE RESTRICT` foreign keys.
- [x] **Raw vs. Processed Isolation:** Raw immutable PDFs/images are never overwritten; reprocessing writes new `processed/` JSON artifacts and updates `extracted_json_file_id` + `pipeline_version`.
- [x] **No Binary Blobs in JSON or PostgreSQL:** All diagrams/figures live in S3 `processed/` and are linked via `question_assets.asset_file_id`.
- [x] **No Vector Databases or Embeddings:** Deduplication and variant tracking are 100% deterministic (`content_hash` + `question_relationships`).
- [x] **RFP Module 1 & Module 2 Alignment:** 10-year raw storage + curated Parquet analytics + Bloom's Taxonomy + Micro-Concept tagging + Difficulty & Marking Schemes all accounted for.

---

## 2. Pre-Implementation DDL Refinements (Action Items Before Running SQL)

Apply these 4 small polish edits to `processed-data-schema.sql` right before executing the migration:

1. **Canonical Answer Key Uniqueness:** Add `CREATE UNIQUE INDEX uq_answer_keys_canonical ON exam_data.answer_keys (paper_id) WHERE is_canonical = true;`
2. **Primary Explanation Uniqueness:** Add `CREATE UNIQUE INDEX uq_explanations_primary ON exam_data.question_explanations (question_id) WHERE is_primary = true;`
3. **Explanation Diagram Support:** Add nullable `explanation_id UUID REFERENCES exam_data.question_explanations(explanation_id) ON DELETE CASCADE` to `exam_data.question_assets` (and update `chk_question_assets_owner`).
4. **Shared Context Translations & Language Regex:** Add `translations_json JSONB NOT NULL DEFAULT '[]'::jsonb` to `exam_data.shared_contexts`, and add `CHECK (language_code ~ '^[a-z]{2}(-[A-Z]{2})?$')` on `questions` and `question_translations`.

---

## 3. Execution Order When Approved

1. **AWS Infrastructure Hardening (Terraform):** Enable S3 Versioning, S3 Object Lock, Lifecycle Rules, Bucket Policy, and least-privilege IAM on `exam-prep-datalake-c259b675`.
2. **Supabase Permanent Storage Migration:** Execute `docs/database/storage/storage-schema.sql` (`storage` schema).
3. **Supabase Processed Data Migration:** Apply the 4 refinements above and execute `docs/database/processed-data/processed-data-schema.sql` (`exam_data` schema).
4. **Seed Reference Data:** Seed `exam_data.exam_categories` (4 verticals) and initial `exams` / `subjects`.
