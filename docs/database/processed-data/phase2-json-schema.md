# SEPP — Processed Data Architecture: Phase 2 Standardized JSON Structures

**Document Status:** Phase 2 Design Proposal (No SQL, Database, AWS, or Ingestion Implementation)  
**JSON Schema Standard:** Draft 2020-12 (`https://json-schema.org/draft/2020-12/schema`)  
**Scope:** Standardized JSON contracts for processed examination questions, shared contexts/passages, and answer keys across all four examination verticals.

---

## 1. Overview & Design Philosophy

The SEPP platform ingests 10 years of heterogeneous examination papers across **School Boards**, **College Entrances**, **Central Government**, and **State Government** exams. Forcing every question into a flat 4-option MCQ structure breaks numerical, match-the-following, multi-statement, case-study, and descriptive questions.

To solve this, Phase 2 defines **three lean, justified JSON Schema contracts**:
1. **[`question.schema.json`](./schemas/question.schema.json)** — Canonical representation of any examination question (MCQ, numerical, assertion-reason, match-the-following, multi-statement, case-study/passage-based, diagram-based, or descriptive).
2. **[`shared-context.schema.json`](./schemas/shared-context.schema.json)** — Standalone representation of shared passages, case studies, and Data Interpretation (DI) tables/charts referenced by 1-to-N questions via `context_id`.
3. **[`answer-key.schema.json`](./schemas/answer-key.schema.json)** — Standardized representation of provisional, final, or verified answer key releases linked to their immutable S3 source document.

> **No Binary Blobs in JSON:** Images, diagrams, graphs, and chemical structures are **never** base64-encoded inside JSON. Every visual asset is stored in AWS S3 (`processed/.../assets/...`) and referenced via an `s3_asset_ref` object (`file_id`, `s3_bucket`, `s3_key`, `s3_version_id`, `mime_type`, `alt_text`).

---

## 2. Question Schema (`question.schema.json`)

### 2.1 Top-Level Fields

| Field | Type | Required | Allowed Values / Format | Description |
| :--- | :--- | :--- | :--- | :--- |
| `schema_version` | `string` | Yes | SemVer (e.g., `"1.0.0"`) | Contract version for safe schema evolution. |
| `question_id` | `string` | Yes | UUID v4 | Globally unique question identifier. |
| `exam_context` | `object` | Yes | Nested object | Exam category (`school_board`, `college_entrance`, `central_govt`, `state_govt`), exam name, stage, year, shift, paper, section, question number, and optional `internal_choice_group`. |
| `taxonomy` | `object` | Yes | Nested object | `subject`, `chapter`, and `micro_concepts` (array of 1+ concept tags). |
| `question_type` | `string` | Yes | `mcq_single`, `mcq_multiple`, `numerical`, `assertion_reason`, `match_following`, `multi_statement`, `case_study`, `fill_in_blank`, `descriptive_short`, `descriptive_long`, `essay` | Determines conditional validation rules for `options`, `format_data`, and `answer`. |
| `language` | `string` | Yes | ISO 639-1 (`en`, `hi`, `mr`, `ta`, `kn`, etc.) | Primary language of the question record. |
| `context_id` | `string \| null` | No | UUID v4 or `null` | Reference to a `shared-context` record when this question belongs to a shared passage, case study, or DI set. |
| `content` | `object` | Yes | Nested object | Question `stem` (Markdown + LaTeX), `has_latex`, `assets` (S3 refs), optional `tables`, and optional `sub_questions` (for multi-part descriptive/case-study items). |
| `options` | `array` | Conditional | Array of option objects (`A`, `B`, `C`, ...) | Required for `mcq_single`, `mcq_multiple`, `assertion_reason`, `match_following`, `multi_statement`. |
| `format_data` | `object` | Conditional | Polymorphic nested object | Format-specific structured data: `assertion`/`reason`, `statements[]`, `match_columns`, `numerical_constraints`, or `descriptive_constraints`. |
| `answer` | `object` | Yes | Nested object | Canonical answer payload: `correct_option_labels`, `numerical_value` / `range`, `match_pairs`, `model_answer` + `rubric`, `is_dropped`, and `answer_key_ref`. |
| `explanation` | `object` | No | Nested object | Step-by-step `solution_markdown` (with LaTeX), `shortcut_method`, `assets` (S3 refs), and `provenance` (`official`, `subject_expert`, `ai_generated_verified`, `ai_generated_unverified`). |
| `metadata` | `object` | Yes | Nested object | `difficulty` (`easy`, `medium`, `hard`), `blooms_level` (`remember`, `understand`, `apply`, `analyze`, `evaluate`, `create`), `estimated_time_seconds`, and `marking_scheme`. |
| `translations` | `array` | No | Array of localized objects | Bilingual/multilingual translations (`language`, `stem`, `options`, `explanation`) without duplicating `question_id`. |
| `source_reference` | `object` | Yes | Nested object | Immutable lineage to Phase 1/2 storage: `raw_file_id`, `s3_bucket`, `s3_key`, `s3_version_id`, `raw_sha256`, `page_number`, and `extracted_json_file_id`. |
| `relationships` | `array` | No | Array of relationship objects | Deterministic duplicate/variant links (`exact_repeat`, `paraphrased_repeat`, `numerical_variation`, `conceptual_variant`, `translation_pair`) referencing `related_question_id`. |
| `validation` | `object` | Yes | Nested object | `status` (`unverified`, `auto_validated`, `human_reviewed`, `verified`, `rejected`), `confidence_score` (0–1), and `issues[]`. |

---

## 3. Handling Complex Content

1. **Mathematical & Chemical Equations (LaTeX):**
   - Inline math uses `$...$` and display equations use `$$...$$` inside Markdown strings (`content.stem`, `options[].text`, `explanation.solution_markdown`).
   - `content.has_latex: true` flags records requiring KaTeX/MathJax rendering.
2. **Images & Diagrams (S3 Object References):**
   - Referenced via `assets[]` objects containing `file_id` (from `storage.stored_files`), `s3_bucket`, `s3_key`, `s3_version_id`, `role` (`stem_diagram`, `option_image`, `solution_figure`, `passage_chart`), `mime_type`, and `alt_text`.
3. **Tables & Structured Passages:**
   - Tabular data (e.g., DI tables, experimental data) is represented as structured `tables[]` (`caption`, `headers[]`, `rows[][]`) so it remains machine-readable for analytics and responsive UI rendering.
4. **Shared Passages (`shared-context.schema.json`):**
   - Stored once with a unique `context_id` (UUID). Multiple child questions reference the same `context_id`, avoiding duplicated passage text and preserving passage-level analytics.
5. **Bilingual & Regional-Language Questions:**
   - The primary language sits at the root (`language`, `content.stem`, `options`), while secondary languages (e.g., Hindi alongside English in UPSC/SSC, or English alongside Marathi in MPSC) sit in `translations[]` keyed by ISO 639-1 `language`.
6. **Multi-Part Questions:**
   - Supported via `content.sub_questions[]` (e.g., CBSE Case Study parts `(i)`, `(ii)`, `(iii)` with individual marks and sub-answers) or via `context_id` linking independent questions to one shared passage.
7. **Diverse Marking Schemes:**
   - `metadata.marking_scheme` captures `positive_marks`, `negative_marks`, `unattempted_marks`, `partial_marking` (boolean + rules), and `is_optional_section`.

---

## 4. Validation Rules Summary

- **Conditional Type Enforcement (`allOf` / `if-then` in `question.schema.json`):**
  - `mcq_single`, `mcq_multiple`, `assertion_reason`, `match_following`, `multi_statement` → **must** include `options` (min 2 items) and `answer.correct_option_labels` (unless `answer.is_dropped = true`).
  - `numerical` → **must** include `answer.numerical` (with `exact_value` or `min_value`/`max_value`).
  - `assertion_reason` → **must** include `format_data.assertion` and `format_data.reason`.
  - `multi_statement` → **must** include `format_data.statements` (min 2 items).
  - `match_following` → **must** include `format_data.match_columns` (`list_1` and `list_2`).
  - `descriptive_short`, `descriptive_long`, `essay` → **must** include `answer.descriptive` (`model_answer` or `rubric`).
- **Referential & Checksum Integrity:**
  - `source_reference.raw_sha256` must match `^[a-f0-9]{64}$`.
  - All IDs (`question_id`, `context_id`, `raw_file_id`, `asset.file_id`) must be valid UUIDs.

---

## 5. Representative Sample Files (`samples/`)

All four examination verticals and key complex formats are demonstrated in [`docs/database/processed-data/samples/`](./samples/):

| Sample File | Exam Category | Exam & Format Demonstrated |
| :--- | :--- | :--- |
| [`college-entrance-jee-numerical.json`](./samples/college-entrance-jee-numerical.json) | College Entrance | JEE Main — Numerical-answer, LaTeX equations, S3 diagram reference, tolerance range |
| [`central-govt-upsc-multi-statement.json`](./samples/central-govt-upsc-multi-statement.json) | Central Govt | UPSC CSE Prelims — Multi-statement MCQ, bilingual (`en` + `hi`), negative marking, variant link |
| [`school-board-cbse-case-study-descriptive.json`](./samples/school-board-cbse-case-study-descriptive.json) | School Board | CBSE Class 12 — Multi-part Case-Study / Descriptive with `context_id`, step-marking rubric, `"OR"` choice |
| [`state-govt-mpsc-match-following.json`](./samples/state-govt-mpsc-match-following.json) | State Govt | MPSC Rajyaseva — Match-the-Following, Marathi primary + English translation, final key reference |
| [`shared-context-cbse-case-study.json`](./samples/shared-context-cbse-case-study.json) | School Board | Shared Case-Study passage with structured table and S3 diagram reference |
| [`answer-key-upsc-2024.json`](./samples/answer-key-upsc-2024.json) | Central Govt | Official Final Answer Key release with dropped/bonus question handling |
