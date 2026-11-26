# SEPP — Processed Data Architecture: Phase 1 Requirements & Domain Analysis

**Document Status:** Phase 1 Requirements Analysis (No SQL, Tables, or Implementation)  
**Scope:** Processed Examination Data for Module 1 (10-Year Data Lake & Ingestion Engine) and Module 2 (MCQ Trend & Pattern Intelligence)  
**Storage Foundation:** AWS S3 (`raw/`, `processed/`, `curated/`) + Supabase PostgreSQL (`storage` schema already designed)  
**Explicit Exclusions:** No vector databases, embeddings, `pgvector`, or semantic search. No duplication of `storage.*` permanent file registry tables.

---

## 1. Processed Data Inventory

To power 10-year historical trend analysis, pattern intelligence, and multi-vertical exam preparation without duplicating the permanent storage layer (`storage.sources`, `storage.stored_files`), the processed data domain is organized into **10 logical groups**:

1. **Exam & Session Hierarchy:** Exam categories (4 verticals), exams, stages/tiers, and exam sessions/cycles (year, date, shift).
2. **Academic & Syllabus Taxonomy:** Subjects, chapters/units, topics, micro-concepts, and exam-specific syllabus mappings.
3. **Examination Paper Structure:** Papers, sections, internal-choice rules, and marking scheme profiles.
4. **Shared Stimuli / Contexts:** Reading comprehension passages, case studies, Data Interpretation (DI) sets, and shared diagrams/tables.
5. **Questions & Paper Appearances:** Core question records, question types/formats, mathematical expressions (LaTeX), Bloom's Taxonomy levels, difficulty ratings, and paper-specific placements.
6. **Options & Structured Answers:** MCQ options, match-the-following pairs, multi-statement blocks, numerical answer ranges, and descriptive rubrics/model answers.
7. **Answer Keys & Provenance:** Provisional keys, final official keys, verified keys, dropped/bonus question flags, and source document links.
8. **Explanations & Solutions:** Step-by-step solutions, shortcut methods, and derivation notes.
9. **Languages & Translations:** Original language tracking and localized translations of passages, stems, options, and explanations.
10. **Question Deduplication & Variation Graph:** Deterministic relationships linking exact repeats, paraphrased repeats, and numerical variations across years and shifts.

---

## 2. Entity Descriptions

### 2.1 Exam & Session Hierarchy
- **Exam Category (`exam_categories`):** The four top-level verticals:
  1. `school_board` (CBSE, ICSE/ISC, State Boards)
  2. `college_entrance` (JEE, NEET, CUET, CLAT, CAT, GATE)
  3. `central_govt` (UPSC, SSC, IBPS, SBI, RRB)
  4. `state_govt` (MPSC, UPPSC, BPSC, TNPSC, KPSC, State Police, Teaching)
- **Exam (`exams`):** Specific examination body/program (e.g., `JEE Main`, `UPSC CSE`, `CBSE Class 12`, `MPSC Rajyaseva`). Tracks conducting body, default languages, and exam category.
- **Exam Stage / Tier (`exam_stages`):** Distinguishes multi-stage exams (e.g., `Prelims`, `Mains`, `Tier-1`, `Tier-2`, `Paper-I`, `Paper-II`).
- **Exam Session (`exam_sessions`):** A specific sitting/administration of an exam (e.g., `JEE Main 2024 — Jan 27 Shift 1`, `UPSC CSE Prelims 2023`, `CBSE Class 12 2024 Set-1`). Tracks exam year, date, shift/slot, and set code.

### 2.2 Academic & Syllabus Taxonomy
- **Subject (`subjects`):** High-level academic discipline (e.g., Physics, Organic Chemistry, Indian Polity, Quantitative Aptitude, Legal Reasoning, State History).
- **Chapter / Unit (`chapters`):** Broad syllabus unit within a subject (e.g., Electrostatics, Fundamental Rights, Time & Work).
- **Micro-Concept (`micro_concepts`):** Granular, testable concept within a chapter (e.g., *Gauss's Law in Spherical Shells*, *Article 21 Judicial Interpretations*). Crucial for **Module 2 (Trend & Pattern Intelligence)** to track 10-year concept frequency and weightage.
- **Exam Syllabus Mapping (`exam_syllabus_mappings`):** Links exams/stages to subjects, chapters, and micro-concepts (since the same micro-concept can appear in CBSE, JEE, and NEET with different weightage or syllabus status).

### 2.3 Examination Paper Structure
- **Exam Paper (`exam_papers`):** Represents a concrete question paper for an `exam_session`. Links directly to the archived raw document via `storage.stored_files(file_id)` (never duplicating S3 bucket/key/checksum fields). Tracks total marks, duration, total questions, and primary language.
- **Paper Section (`paper_sections`):** Logical divisions inside a paper (e.g., *Section A: 20 Single-Choice MCQs*, *Section B: 10 Numerical — Attempt any 5*, *Part II: Descriptive Essays*). Tracks section order, compulsory vs. optional attempt limits, and default marking scheme.
- **Marking Scheme (`marking_schemes`):** Reusable scoring rules: positive marks, negative marks, unattempted marks, partial-marking rules (e.g., JEE Advanced multi-correct), and descriptive step-marking indicators.

### 2.4 Shared Stimuli & Visual Assets
- **Question Context / Stimulus (`question_contexts`):** Shared reading comprehension passages (CAT, CLAT, UPSC CSAT), case studies (CBSE, NEET), or Data Interpretation (DI) tables/charts (IBPS, SBI, CAT) referenced by 1-to-N child questions.
- **Question Media / Assets (`question_assets`):** Links a question, option, context, or explanation to a cropped diagram, figure, graph, or chemical structure stored in S3 `processed/` via `storage.stored_files(file_id)`. Includes placement role (`stem_diagram`, `option_image`, `solution_figure`, `passage_chart`), alt text, and display order.

### 2.5 Questions, Formats & Cognitive Metadata
- **Question (`questions`):** The core processed question entity.
  - **Supported Question Types (`question_type`):**
    - `mcq_single` — Single-correct multiple choice
    - `mcq_multiple` — Multi-correct multiple choice (e.g., JEE Advanced, GATE MSQ)
    - `numerical` — Integer or decimal value (with exact value or min/max tolerance)
    - `assertion_reason` — Assertion (A) and Reason (R) pair
    - `match_following` — List I / List II column matching or matrix match
    - `multi_statement` — Statement-based evaluation (e.g., UPSC "Only one / Only two / All three")
    - `case_study` — Parent/child comprehension or case-based question
    - `fill_in_blank` — Short exact-phrase completion
    - `descriptive_short` / `descriptive_long` / `essay` — Subjective questions with word limits and marking rubrics (CBSE/ICSE, UPSC/State PSC Mains)
  - **Content & Math:** Question stem stored in clean Markdown + **LaTeX** (`$...$` / `$$...$$`) for mathematical, physical, and chemical equations.
  - **Intelligence Metadata (Module 2):**
    - **Bloom's Taxonomy Level:** `remember`, `understand`, `apply`, `analyze`, `evaluate`, `create`.
    - **Difficulty Level:** `easy`, `medium`, `hard` (plus optional empirical difficulty score).
    - **Concept Tagging:** Many-to-many link to `micro_concepts` (a single question often tests 1–3 micro-concepts).
    - **Extraction Provenance:** Links to the source `storage.stored_files(file_id)` (raw PDF/image) and the processed JSON artifact `storage.stored_files(file_id)` that produced it.
- **Paper Question Placement (`paper_questions`):** Maps a `question` to an `exam_paper` and `paper_section`, storing its exact `question_number`, `display_order`, optional `internal_choice_group` (for CBSE "OR" questions), and any paper-specific marking override.

### 2.6 Options & Structured Answers
- **Question Options (`question_options`):** Normalized rows for MCQ options (`A`, `B`, `C`, `D`, `E`), storing option label, text (Markdown + LaTeX), optional image reference (`storage.stored_files.file_id`), and `is_correct` flag (derived from the active canonical answer key).
- **Structured Format Payload (`format_payload`):** Handles non-MCQ structures cleanly without exploding table counts:
  - *Numerical:* exact value, acceptable range `[min, max]`, unit, rounding precision.
  - *Match-the-Following:* List I items, List II items, and correct pair mappings.
  - *Assertion-Reason / Multi-Statement:* Structured statement array (`S1`, `S2`, `S3`...) so Module 2 can analyze statement-count trends.
  - *Descriptive:* Expected word limit, mandatory rubric/marking-scheme points, and key terms.

### 2.7 Answer Keys & Solutions
- **Answer Key (`answer_keys`):** Tracks answer key releases per `exam_paper` (e.g., `official_provisional`, `official_final`, `coaching_verified`, `expert_reviewed`), linking to the archived answer-key PDF/document in `storage.stored_files(file_id)`.
- **Question Answer Key Entry (`question_answer_entries`):** Records the answer for a specific question under a specific `answer_key`, including `is_dropped` (cancelled/bonus question) and `is_canonical` flags.
- **Explanations & Solutions (`question_explanations`):** Step-by-step solutions (Markdown + LaTeX), alternative/shortcut methods, and common-error notes. Tracks provenance (`official`, `subject_expert`, `ai_generated_verified`, `ai_generated_unverified`).

### 2.8 Languages & Translations
- **Localization (`question_translations`, `context_translations`, `option_translations`, `explanation_translations`):**
  - Every core record specifies its `original_language` (ISO 639-1 code, e.g., `en`, `hi`, `mr`, `ta`, `kn`).
  - Translations store localized text per `language_code`, supporting bilingual papers (e.g., UPSC/SSC/IBPS English + Hindi) and regional-language exams (MPSC Marathi, TNPSC Tamil, KPSC Kannada, State Boards) without duplicating question IDs or breaking 10-year trend counts.

### 2.9 Question Deduplication & Variation Relationships
- **Question Relationships (`question_relationships`):** Deterministic, relational graph linking questions across years and shifts (no vector DB / embeddings):
  - `exact_repeat`: Identical question reused in another year/shift (common in SSC, RRB, State Police).
  - `paraphrased_repeat`: Same concept and answer, reworded stem.
  - `numerical_variation`: Same template/formula with changed numeric values (common in JEE/GATE/CAT).
  - `conceptual_variant`: Closely related question testing the exact same micro-concept cluster.
  - `translation_pair`: Same question extracted separately from two single-language papers before merging.

---

## 3. Data Relationships Overview

All processed entities live in a dedicated PostgreSQL schema (e.g., `content` or `exam_data`) and reference the existing `storage` schema strictly via `file_id` / `source_id` foreign keys.

```mermaid
flowchart TD
    subgraph PermanentStorage["Existing Permanent Storage Schema (storage.*)"]
        SF["storage.stored_files (raw PDFs, answer keys, cropped assets, processed JSON)"]
    end

    subgraph Taxonomy["Exam & Syllabus Taxonomy"]
        Cat["exam_categories (4 Verticals)"] --> Ex["exams"]
        Ex --> Stg["exam_stages"]
        Stg --> Sess["exam_sessions (Year/Shift)"]
        Sub["subjects"] --> Ch["chapters"] --> MC["micro_concepts"]
    end

    subgraph PaperLayer["Paper & Question Structure"]
        Sess --> Paper["exam_papers"]
        Paper --> Sec["paper_sections"]
        MS["marking_schemes"] --> Sec
        Ctx["question_contexts (Passages/DI/Case Studies)"] --> Q["questions"]
        Sec --> PQ["paper_questions"]
        Q --> PQ
        Q <--> MC
    end

    subgraph Answers["Answers, Solutions & Localization"]
        Q --> Opt["question_options"]
        Q --> Exp["question_explanations"]
        Paper --> AK["answer_keys"] --> AKE["question_answer_entries"]
        Q --> AKE
        Q --> Tr["translations (en, hi, mr, ta, kn...)"]
        Q <--> QR["question_relationships (Repeats/Variations)"]
    end

    Paper -.->|"raw_file_id"| SF
    AK -.->|"key_file_id"| SF
    Q -.->|"source_file_id / extracted_json_file_id"| SF
    Q -.->|"question_assets -> asset_file_id"| SF
```

---

## 4. PostgreSQL vs. JSON/JSONB vs. S3 Responsibilities

| Entity / Data Type | Primary Storage | Format / Mechanism | Reference to Original Source | Rationale |
| :--- | :--- | :--- | :--- | :--- |
| **Exams, Sessions, Papers, Sections, Marking Schemes** | **PostgreSQL** | Normalized relational tables | `exam_papers.raw_file_id -> storage.stored_files` | Core dimensions for filtering, joins, and 10-year trend aggregations. |
| **Subjects, Chapters, Micro-Concepts** | **PostgreSQL** | Normalized hierarchical tables | Linked via `questions` | Enables fast SQL `GROUP BY` for Module 2 weightage & Bloom's trend intelligence. |
| **Questions (Stem, Type, Bloom's, Difficulty)** | **PostgreSQL** | Relational columns (Markdown + LaTeX text) | `source_file_id` + `extracted_json_file_id -> storage.stored_files` | Must be queryable, filterable, and joinable for analytics and practice delivery. |
| **MCQ Options** | **PostgreSQL** | Normalized `question_options` table | Linked via `question_id` | Clean option-level stats, localized translations, and option-specific images. |
| **Non-MCQ Format Structures** (Match pairs, numerical range, statements, descriptive rubrics) | **PostgreSQL** | **`JSONB` column** (`format_payload`) | Linked via `question_id` | Justified `JSONB`: avoids 6+ sparse format-specific tables while keeping answers queryable in PostgreSQL. |
| **Answer Keys, Solutions, Translations, Question Relationships** | **PostgreSQL** | Normalized relational tables | `answer_keys.source_file_id -> storage.stored_files` | High-integrity relational tracking of key revisions, dropped questions, and repeat graphs. |
| **Raw OCR / LLM Extraction Outputs & Bounding Boxes** | **AWS S3 (`processed/`)** | Separate **JSON files** in S3 | Registered in `storage.stored_files` & linked via `storage.file_relationships` | Large, noisy, pipeline-version-specific payloads; keeping them out of PostgreSQL prevents DB bloat. |
| **Cropped Diagrams, Figures, Charts, Chemical Structures** | **AWS S3 (`processed/`)** | **Binary image assets** (`.png`, `.svg`, `.webp`) | Registered in `storage.stored_files`; linked via `question_assets.asset_file_id` | S3 is purpose-built for media storage and CDN/presigned-URL delivery. |
| **10-Year Analytical Snapshots (Module 2 Heavy Analytics)** | **AWS S3 (`curated/`)** | **Apache Parquet** (Hive-partitioned) | Lineage columns (`source_s3_uri`, `source_version_id`, `source_sha256`) | Directly satisfies RFP Section 6 (*"curated Parquet tables for analytics"*) for large-scale BI/trend queries. |

---

## 5. Differences Across the Four Exam Categories

| Dimension | School Board Exams (CBSE, ICSE/ISC, State Boards) | College Entrance Exams (JEE, NEET, CUET, CLAT, CAT, GATE) | Central Govt Exams (UPSC, SSC, IBPS, SBI, RRB) | State Govt Exams (MPSC, UPPSC, BPSC, TNPSC, KPSC, Police, Teaching) |
| :--- | :--- | :--- | :--- | :--- |
| **Dominant Question Types** | Descriptive (short/long), case-study, assertion-reason, fill-in-blank, MCQs | Single/Multi-MCQ, Numerical/Integer, Match-the-Following, Passage/DILR | Multi-statement MCQs (UPSC), standard MCQs (SSC/RRB/IBPS), Mains descriptive essays | Standard & multi-statement MCQs, Mains descriptive, state-specific GK |
| **Marking & Choice Rules** | Step-marking rubrics, no negative marking, frequent internal `"OR"` choices | Strict negative marking (`-1`, `-1/3`), partial marking (JEE Adv), section attempt limits (JEE Main Sec B) | Negative marking (`-1/3` UPSC, `-1/4` SSC/IBPS), qualifying vs. merit papers | Negative marking varies by board; frequent **dropped/cancelled** questions after objections |
| **Languages** | English + Hindi + regional board languages | Primarily English (JEE/NEET/CUET also in Hindi & 11+ regional languages) | Bilingual side-by-side (English + Hindi); UPSC Mains allows 22 scheduled languages | **Regional language primary** (Marathi, Tamil, Kannada, Hindi) alongside English |
| **Visuals & Math** | Heavy geometry/science diagrams, LaTeX math | Very heavy LaTeX, physics/circuit/organic chemistry diagrams, CAT DI charts | Maps, graphs, IBPS/SBI DI tables, reasoning figures | State maps, basic math/reasoning figures |
| **Repeat / Trend Patterns** | High chapter/blueprint predictability; NCERT-aligned micro-concepts | Concept & numerical-variation repeats across shifts | High exact/paraphrased repeats in SSC/RRB; evolving multi-statement patterns in UPSC | High repeat rate of state GK & previous-year PSC questions |

---

## 6. Important Design Decisions & Unresolved Questions

### Key Design Decisions
1. **Strict Separation from `storage.*`:** Processed tables never store `s3_bucket`, `s3_key`, or `sha256_checksum`; they reference `storage.stored_files(file_id)` so file immutability and lineage remain single-sourced.
2. **Canonical Question + Paper Placement Split:** Separating `questions` from `paper_questions` allows a single question to be cleanly linked to multiple papers/shifts (or tracked as variations) without corrupting paper-level reconstruction.
3. **Markdown + LaTeX for Math/Science:** Storing equations as LaTeX strings inside text columns keeps them lightweight, searchable, and renderable on any frontend, while complex visual diagrams are stored as S3 image assets.
4. **Deterministic Deduplication Only:** Question repeat detection relies on normalized text hashes, micro-concept overlap, and explicit `question_relationships` edges—no vector databases or embeddings.

### Unresolved Questions for Approval Before Phase 2 (Schema & DDL)
1. **Schema Namespace:** Should processed data tables live in a dedicated PostgreSQL schema named `exam_data` (or `content`) alongside the `storage` schema, or in `public`?
2. **Bilingual Paper Representation:** When a single PDF contains both English and Hindi side-by-side (e.g., UPSC/SSC), should we store `en` as the base `questions` row and `hi` in `question_translations`, or treat `original_language` dynamically per paper?
3. **Question Versioning / Edits:** If an AI-extracted question is later corrected by a human reviewer (fixing a LaTeX typo or answer key), should we maintain an explicit version history of question edits in Phase 2, or track only `updated_at` + `verification_status` for the MVP?
4. **Descriptive Rubrics Depth:** For School Board and UPSC/State PSC Mains descriptive questions, is a structured `JSONB` rubric (expected points + marks per point + word limit) sufficient for MVP?
