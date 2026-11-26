# SEPP — Processed Data Architecture: Phase 3 PostgreSQL Relational Design

**Document Status:** Phase 3 Design Proposal (Migration Script Only — **Not Executed**)  
**Database Engine:** PostgreSQL (Supabase)  
**PostgreSQL Schema:** `exam_data` (references existing `storage` schema via Foreign Keys)  
**Explicit Exclusions:** No SQL executed, no Supabase/AWS modifications, no vector databases or embeddings, no duplication of `storage.*` tables.

---

## 1. Architectural Decisions: Table vs. JSONB vs. Relationship

Rather than blindly creating a table for every concept, each entity was evaluated for query frequency, relational integrity, and structural variability:

| Entity | Modeling Choice | Justification |
| :--- | :--- | :--- |
| **Exam Categories, Exams, Sessions, Papers, Sections** | **Independent Tables** | Core analytical dimensions for 10-year Module 2 trend queries across all 4 exam verticals. |
| **Exam Stages (Prelims/Mains/Tier-1)** | **Column on `exam_sessions`** | Avoids an extra lookup table for MVP while cleanly supporting multi-stage exams (UPSC, SSC, GATE). |
| **Marking Schemes** | **Columns on `paper_sections` + optional overrides on `paper_questions`** | Most papers define marking rules per section; keeping them on `paper_sections` eliminates unnecessary joins while supporting per-question overrides. |
| **Shared Passages / Case Studies / DI Sets** | **Independent Table (`shared_contexts`) + 1:N FK on `questions`** | In exam papers, a question belongs to at most one shared passage/case study; a nullable `questions.context_id` FK avoids a redundant join table. |
| **Non-MCQ Format Structures & Answers** (Match columns, statements, numerical ranges, descriptive rubrics, sub-questions) | **`JSONB` columns (`format_data`, `answer_payload`) on `questions`** | Avoids 6+ sparse format-specific tables while keeping answers queryable and flexible for future question types. |
| **MCQ Options** | **Independent Table (`question_options`)** | High-volume, uniform structure needed for option-level analytics, per-option images, and answer-key validation. |
| **Validation & Processing Status** | **Columns on `questions`** | Keeps extraction confidence, validation state, and `pipeline_version` directly filterable without extra joins. |
| **S3 Files & Checksums** | **Foreign Keys to `storage.stored_files(file_id)`** | Zero duplication of permanent storage metadata (`s3_bucket`, `s3_key`, `sha256_checksum` remain single-sourced in `storage.*`). |

---

## 2. Table Definitions (`exam_data` Schema)

### 2.1 Exam Hierarchy
1. **`exam_data.exam_categories`**
   - **Purpose:** Stores the 4 top-level exam verticals (`school_board`, `college_entrance`, `central_govt`, `state_govt`) and allows future categories without DDL changes.
   - **Columns:** `category_id` (`UUID PK`), `code` (`TEXT UNIQUE NOT NULL`), `display_name` (`TEXT NOT NULL`), `description` (`TEXT NULL`), `created_at` (`TIMESTAMPTZ NOT NULL`).
2. **`exam_data.exams`**
   - **Purpose:** Specific exams (e.g., `cbse-class-12`, `jee-main`, `upsc-cse`, `mpsc-rajyaseva`).
   - **Columns:** `exam_id` (`UUID PK`), `category_id` (`UUID NOT NULL FK -> exam_categories`), `code` (`TEXT UNIQUE NOT NULL`), `name` (`TEXT NOT NULL`), `conducting_body` (`TEXT NULL`), `default_language` (`TEXT NOT NULL DEFAULT 'en'`), `is_active` (`BOOLEAN NOT NULL DEFAULT true`), `created_at` (`TIMESTAMPTZ`).
   - **Indexes:** `idx_exams_category` on `(category_id)`.
3. **`exam_data.exam_sessions`**
   - **Purpose:** Specific exam sittings (year, stage/tier, shift/slot, date, set code).
   - **Columns:** `session_id` (`UUID PK`), `exam_id` (`UUID NOT NULL FK -> exams`), `exam_year` (`SMALLINT NOT NULL CHECK 1950..2100`), `exam_stage` (`TEXT NULL`), `shift_name` (`TEXT NULL`), `exam_date` (`DATE NULL`), `set_code` (`TEXT NULL`), `created_at` (`TIMESTAMPTZ`).
   - **Unique Index:** `uq_exam_sessions_identity` on `(exam_id, exam_year, COALESCE(exam_stage, ''), COALESCE(shift_name, ''), COALESCE(set_code, ''))`.

### 2.2 Academic & Syllabus Taxonomy
4. **`exam_data.subjects`**
   - **Purpose:** Reusable academic subjects across all 4 verticals.
   - **Columns:** `subject_id` (`UUID PK`), `code` (`TEXT UNIQUE NOT NULL`), `name` (`TEXT NOT NULL`), `created_at` (`TIMESTAMPTZ`).
5. **`exam_data.chapters`**
   - **Purpose:** Syllabus chapters/units within a subject.
   - **Columns:** `chapter_id` (`UUID PK`), `subject_id` (`UUID NOT NULL FK -> subjects`), `name` (`TEXT NOT NULL`), `created_at` (`TIMESTAMPTZ`).
   - **Unique Constraint:** `(subject_id, name)`.
6. **`exam_data.micro_concepts`**
   - **Purpose:** Granular testable concepts driving Module 2 10-year trend & weightage intelligence.
   - **Columns:** `micro_concept_id` (`UUID PK`), `chapter_id` (`UUID NOT NULL FK -> chapters`), `name` (`TEXT NOT NULL`), `description` (`TEXT NULL`), `created_at` (`TIMESTAMPTZ`).
   - **Unique Constraint:** `(chapter_id, name)`.

### 2.3 Papers & Sections
7. **`exam_data.exam_papers`**
   - **Purpose:** Concrete question paper for a session, linked to its archived raw file in `storage.stored_files`.
   - **Columns:** `paper_id` (`UUID PK`), `session_id` (`UUID NOT NULL FK -> exam_sessions`), `paper_code` (`TEXT NULL`), `title` (`TEXT NOT NULL`), `primary_language` (`TEXT NOT NULL DEFAULT 'en'`), `total_marks` (`NUMERIC(7,2) NULL`), `duration_minutes` (`INTEGER NULL`), `raw_file_id` (`UUID NOT NULL FK -> storage.stored_files(file_id) ON DELETE RESTRICT`), `created_at` (`TIMESTAMPTZ`).
   - **Indexes:** `idx_exam_papers_session` on `(session_id)`, `idx_exam_papers_raw_file` on `(raw_file_id)`.
8. **`exam_data.paper_sections`**
   - **Purpose:** Sections inside a paper with default marking scheme and optional-attempt rules.
   - **Columns:** `section_id` (`UUID PK`), `paper_id` (`UUID NOT NULL FK -> exam_papers ON DELETE CASCADE`), `section_name` (`TEXT NOT NULL`), `section_order` (`SMALLINT NOT NULL`), `subject_id` (`UUID NULL FK -> subjects`), `positive_marks` (`NUMERIC(6,2) NOT NULL DEFAULT 1`), `negative_marks` (`NUMERIC(6,2) NOT NULL DEFAULT 0`), `unattempted_marks` (`NUMERIC(6,2) NOT NULL DEFAULT 0`), `partial_marking` (`BOOLEAN NOT NULL DEFAULT false`), `partial_marking_rule` (`TEXT NULL`), `attempt_limit` (`SMALLINT NULL`).
   - **Unique Constraint:** `(paper_id, section_order)`.

### 2.4 Shared Contexts, Questions & Placements
9. **`exam_data.shared_contexts`**
   - **Purpose:** Reading passages, case studies, and DI stimuli shared by multiple questions.
   - **Columns:** `context_id` (`UUID PK`), `context_type` (`exam_data.context_type NOT NULL`), `title` (`TEXT NULL`), `language_code` (`TEXT NOT NULL DEFAULT 'en'`), `body_markdown` (`TEXT NOT NULL`), `has_latex` (`BOOLEAN NOT NULL DEFAULT false`), `tables_json` (`JSONB NOT NULL DEFAULT '[]'::jsonb`), `source_file_id` (`UUID NOT NULL FK -> storage.stored_files(file_id)`), `source_page_number` (`INTEGER NULL`), `created_at` (`TIMESTAMPTZ`).
10. **`exam_data.questions`**
    - **Purpose:** Core processed question record across all 11 supported question formats.
    - **Columns:** `question_id` (`UUID PK`), `context_id` (`UUID NULL FK -> shared_contexts`), `subject_id` (`UUID NOT NULL FK -> subjects`), `chapter_id` (`UUID NULL FK -> chapters`), `question_type` (`exam_data.question_type NOT NULL`), `language_code` (`TEXT NOT NULL DEFAULT 'en'`), `stem_markdown` (`TEXT NOT NULL`), `has_latex` (`BOOLEAN NOT NULL DEFAULT false`), `format_data` (`JSONB NOT NULL DEFAULT '{}'::jsonb`), `answer_payload` (`JSONB NOT NULL DEFAULT '{}'::jsonb`), `difficulty` (`exam_data.difficulty_level NOT NULL DEFAULT 'medium'`), `blooms_level` (`exam_data.blooms_level NOT NULL DEFAULT 'understand'`), `estimated_time_seconds` (`INTEGER NULL`), `content_hash` (`CHAR(64) NOT NULL`), `raw_file_id` (`UUID NOT NULL FK -> storage.stored_files(file_id)`), `extracted_json_file_id` (`UUID NULL FK -> storage.stored_files(file_id)`), `source_page_number` (`INTEGER NULL`), `pipeline_version` (`TEXT NULL`), `validation_status` (`exam_data.validation_status NOT NULL DEFAULT 'unverified'`), `confidence_score` (`NUMERIC(4,3) NULL`), `validation_issues` (`JSONB NOT NULL DEFAULT '[]'::jsonb`), `created_at` (`TIMESTAMPTZ`), `updated_at` (`TIMESTAMPTZ`).
    - **Indexes:** `(subject_id, chapter_id)`, `(question_type)`, `(blooms_level, difficulty)`, `(content_hash)`, `(validation_status)`, `(context_id) WHERE context_id IS NOT NULL`.
11. **`exam_data.paper_questions`**
    - **Purpose:** Places a `question` into an `exam_paper` / `paper_section`, supporting internal `"OR"` choices and paper-specific marking overrides.
    - **Columns:** `paper_question_id` (`UUID PK`), `paper_id` (`UUID NOT NULL FK -> exam_papers ON DELETE CASCADE`), `section_id` (`UUID NULL FK -> paper_sections ON DELETE SET NULL`), `question_id` (`UUID NOT NULL FK -> questions ON DELETE RESTRICT`), `question_number` (`TEXT NOT NULL`), `display_order` (`SMALLINT NOT NULL`), `internal_choice_group` (`TEXT NULL`), `positive_marks_override` (`NUMERIC(6,2) NULL`), `negative_marks_override` (`NUMERIC(6,2) NULL`).
    - **Unique Constraint:** `(paper_id, question_number)`.

### 2.5 Options, Explanations, Answer Keys, Assets, Translations & Lineage
12. **`exam_data.question_options`** — Normalized MCQ options (`option_id`, `question_id`, `option_label`, `option_text`, `is_correct`, `asset_file_id -> storage.stored_files`, `display_order`). Unique on `(question_id, option_label)`.
13. **`exam_data.question_explanations`** — Step-by-step solutions (`explanation_id`, `question_id`, `solution_markdown`, `shortcut_method`, `provenance`, `is_primary`, `created_at`).
14. **`exam_data.answer_keys`** — Answer key releases per paper (`answer_key_id`, `paper_id`, `key_type`, `is_canonical`, `published_date`, `source_file_id -> storage.stored_files`).
15. **`exam_data.answer_key_entries`** — Per-question answers per key release (`entry_id`, `answer_key_id`, `question_id`, `is_dropped`, `correct_option_labels` `TEXT[]`, `numerical_answer` `JSONB`, `remarks`). Unique on `(answer_key_id, question_id)`.
16. **`exam_data.question_micro_concepts`** — M:N taxonomy mapping (`question_id`, `micro_concept_id`, `is_primary`). Composite PK `(question_id, micro_concept_id)`.
17. **`exam_data.question_assets`** — Links questions/contexts/explanations to S3 images via `asset_file_id -> storage.stored_files(file_id)` with `asset_role`, `alt_text`, and `display_order`.
18. **`exam_data.question_translations`** — Multilingual localization (`translation_id`, `question_id`, `language_code`, `stem_markdown`, `options_json` `JSONB`, `explanation_markdown`). Unique on `(question_id, language_code)`.
19. **`exam_data.question_relationships`** — Deterministic repeat/variant graph (`relationship_id`, `source_question_id`, `related_question_id`, `relationship_type`, `notes`). `CHECK (source_question_id <> related_question_id)`, Unique on `(source_question_id, related_question_id, relationship_type)`.

---

## 3. Relationships Summary

- **1:N (One-to-Many):**
  - `exam_categories -> exams -> exam_sessions -> exam_papers -> paper_sections`
  - `subjects -> chapters -> micro_concepts`
  - `shared_contexts -> questions` (one passage/case study serves many questions)
  - `questions -> question_options`, `question_explanations`, `question_assets`, `question_translations`
  - `exam_papers -> answer_keys -> answer_key_entries`
- **M:N (Many-to-Many):**
  - `exam_papers <-> questions` via `paper_questions`
  - `questions <-> micro_concepts` via `question_micro_concepts`
  - `questions <-> questions` via `question_relationships` (repeats & variations)
- **Cross-Schema References to Permanent Storage (`storage.stored_files`):**
  - `exam_papers.raw_file_id`, `shared_contexts.source_file_id`, `questions.raw_file_id`, `questions.extracted_json_file_id`, `answer_keys.source_file_id`, `question_options.asset_file_id`, and `question_assets.asset_file_id` all reference `storage.stored_files(file_id)` with `ON DELETE RESTRICT`.

---

## 4. Future Expansion Readiness

- **New Exam Categories / Exams:** Data-driven rows in `exam_categories` and `exams` (no DDL changes).
- **Additional Languages:** Any ISO 639-1 code can be added to `question_translations` without altering tables.
- **New Question Types:** Add an enum value to `exam_data.question_type` and store type-specific structure in `format_data` / `answer_payload` JSONB.
- **Multiple Answer Keys & Corrections:** `answer_keys` + `answer_key_entries` preserve provisional, final, and dropped-question history while `is_canonical` marks the active key.
- **Reprocessing:** `questions.pipeline_version` and `questions.extracted_json_file_id` allow safe reprocessing from immutable `storage.stored_files` raw PDFs.
