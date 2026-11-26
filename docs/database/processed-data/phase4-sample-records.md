# SEPP — Processed Data Architecture: Phase 4 Validated Sample Records

This document validates **four end-to-end representative examination records** across all four exam verticals, demonstrating for each:
1. Standardized JSON representation (conforming to `question.schema.json`).
2. Target PostgreSQL tables (`exam_data.*`).
3. S3 permanent storage & asset references (`storage.stored_files`).
4. Connection to the **5-level taxonomy** (`Exam Category → Exam → Subject → Chapter → Micro-Concept`).

---

## Sample 1: CBSE Class 10 — Assertion-Reason Question (School Board)

### 1. Standardized JSON
```json
{
  "schema_version": "1.0.0",
  "question_id": "55555555-5555-4555-8555-555555555501",
  "context_id": null,
  "exam_context": {
    "exam_category": "school_board",
    "exam_name": "cbse-class-10",
    "exam_stage": "board-exam",
    "year": 2024,
    "shift": "default",
    "paper_code": "31/1/1",
    "section_name": "Section A - Assertion-Reason",
    "question_number": "18",
    "internal_choice_group": null
  },
  "taxonomy": {
    "subject": "Science (Physics)",
    "chapter": "Light - Reflection and Refraction",
    "micro_concepts": ["Concave Mirror Image Formation", "Magnification Sign Convention"]
  },
  "question_type": "assertion_reason",
  "language": "en",
  "content": {
    "stem": "Read the Assertion (A) and Reason (R) carefully and choose the correct option.",
    "has_latex": false
  },
  "format_data": {
    "assertion": "A concave mirror is used by dentists to see enlarged images of teeth.",
    "reason": "When an object is placed between the pole and focus of a concave mirror, a virtual, erect, and magnified image is formed."
  },
  "options": [
    { "label": "A", "text": "Both A and R are true and R is the correct explanation of A." },
    { "label": "B", "text": "Both A and R are true but R is not the correct explanation of A." },
    { "label": "C", "text": "A is true but R is false." },
    { "label": "D", "text": "A is false but R is true." }
  ],
  "answer": {
    "is_dropped": false,
    "correct_option_labels": ["A"],
    "answer_key_ref": { "key_type": "official_final", "source_file_id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbb010" }
  },
  "metadata": {
    "difficulty": "easy",
    "blooms_level": "understand",
    "estimated_time_seconds": 45,
    "marking_scheme": { "positive_marks": 1, "negative_marks": 0, "unattempted_marks": 0, "partial_marking": false, "partial_marking_rule": null }
  },
  "source_reference": {
    "raw_file_id": "cccccccc-cccc-4ccc-8ccc-ccccccccc010",
    "s3_bucket": "exam-prep-datalake-c259b675",
    "s3_key": "raw/school-board/cbse-class-10/2024/science/set-1/1a2b3c4d5e6f_cbse-10-science-2024.pdf",
    "s3_version_id": null,
    "raw_sha256": "1a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e6f708192a3b4c5d6e7f809",
    "page_number": 6,
    "extracted_json_file_id": "dddddddd-dddd-4ddd-8ddd-ddddddddd010"
  },
  "validation": { "status": "verified", "confidence_score": 0.99, "issues": [] }
}
```

- **PostgreSQL Tables Populated:** `exam_categories`, `exams`, `exam_sessions`, `exam_papers`, `paper_sections`, `subjects`, `chapters`, `micro_concepts`, `questions` (`format_data` holds `assertion`/`reason`), `paper_questions`, `question_options` (4 rows, `A` has `is_correct = true`), `question_micro_concepts` (2 rows), `answer_keys` + `answer_key_entries`.
- **S3 References (`storage.stored_files`):** Raw paper PDF (`raw/school-board/cbse-class-10/2024/science/set-1/...`), Official Marking Scheme PDF (`bbbb...010`), Extracted JSON (`dddd...010`).
- **5-Level Taxonomy:** `school_board` → `cbse-class-10` → `Science (Physics)` → `Light - Reflection and Refraction` → `Concave Mirror Image Formation`.

---

## Sample 2: JEE Main — Numerical Question with LaTeX & Diagram (College Entrance)

- **Standardized JSON:** Full validated record in [`samples/college-entrance-jee-numerical.json`](./samples/college-entrance-jee-numerical.json).
  - Stem contains LaTeX (`$R_{\text{eq}}$`, `$12\text{ V}$`, `$\Omega$`), `question_type = "numerical"`, `answer.numerical = { exact_value: 8, min_value: 8, max_value: 8, unit: "ohm" }`.
- **PostgreSQL Tables Populated:** `exam_categories`, `exams`, `exam_sessions` (`2024`, `session-1`, `jan-27-shift-1`), `exam_papers`, `paper_sections` (`positive_marks = 4`, `negative_marks = 1`), `questions` (`has_latex = true`, `format_data` holds `numerical_constraints`, `answer_payload` holds `numerical`), `paper_questions`, `question_explanations` (LaTeX derivation), `question_assets` (1 row linking `stem_diagram`), `question_micro_concepts` (2 rows).
- **S3 References (`storage.stored_files`):**
  - Raw PDF: `raw/college-entrance/jee-main/2024/pcm/jan-27-shift-1/a3f9c2e18b4d_jee-main-2024-27jan-s1.pdf` (`raw_file_id`)
  - Diagram Asset: `processed/college-entrance/jee-main/2024/pcm/jan-27-shift-1/a3f9c2e18b4d/v1.0/assets/q24-circuit-diagram.png` (`question_assets.asset_file_id`)
- **5-Level Taxonomy:** `college_entrance` → `jee-main` → `Physics` → `Current Electricity` → `Wheatstone Bridge Balance Condition`.

---

## Sample 3: UPSC CSE Prelims — Multi-Statement Bilingual Question (Central Govt)

- **Standardized JSON:** Full validated record in [`samples/central-govt-upsc-multi-statement.json`](./samples/central-govt-upsc-multi-statement.json).
  - `question_type = "multi_statement"`, 3 statements in `format_data.statements[]`, bilingual `en` base + `hi` in `translations[]`, `relationships[]` linking to a 2018 conceptual variant.
- **PostgreSQL Tables Populated:** `exam_categories`, `exams`, `exam_sessions` (`2024`, `prelims`, `gs-paper-1`, `Set-A`), `exam_papers`, `paper_sections` (`+2 / -0.66`), `questions` (`format_data` holds `statements[]`), `paper_questions`, `question_options` (4 rows, `B` correct), `question_explanations`, `question_translations` (1 row for `hi`), `question_relationships` (1 row `conceptual_variant`), `question_micro_concepts` (2 rows), `answer_keys` + `answer_key_entries`.
- **S3 References (`storage.stored_files`):** Raw GS-1 PDF (`raw/central-govt/upsc-cse/2024/gs-paper-1/set-a/...`), Official Final Key PDF (`raw/central-govt/upsc-cse/2024/gs-paper-1/set-a/f1e2d3c4b5a6_upsc-2024-final-key-gs1.pdf`).
- **5-Level Taxonomy:** `central_govt` → `upsc-cse` → `Indian Polity` → `Parliament and Legislative Procedures` → `Money Bill Definition (Article 110)`.

---

## Sample 4: MPSC Rajyaseva — Regional-Language Match-the-Following (State Govt)

- **Standardized JSON:** Full validated record in [`samples/state-govt-mpsc-match-following.json`](./samples/state-govt-mpsc-match-following.json).
  - Primary language `mr` (Marathi) with `en` translation, `question_type = "match_following"`, `format_data.match_columns` containing List 1 (Dams) and List 2 (Rivers).
- **PostgreSQL Tables Populated:** `exam_categories`, `exams`, `exam_sessions` (`2023`, `prelims`, `paper-1`, `Set-C`), `exam_papers` (`primary_language = 'mr'`), `paper_sections` (`+2 / -0.5`), `questions` (`language_code = 'mr'`, `format_data` holds `match_columns`), `paper_questions`, `question_options` (4 rows, `1` correct), `question_explanations`, `question_translations` (1 row for `en`), `question_micro_concepts` (2 rows).
- **S3 References (`storage.stored_files`):** Raw MPSC Prelims PDF (`raw/state-govt/mpsc-rajyaseva/2023/gs-paper-1/set-c/7c2a91e4f0b3_mpsc-prelims-2023-gs1.pdf`), Official Final Key PDF (`bbbb...004`).
- **5-Level Taxonomy:** `state_govt` → `mpsc-rajyaseva` → `Maharashtra Geography` → `Rivers and Dams of Maharashtra` → `Major Hydroelectric Projects in Maharashtra`.
