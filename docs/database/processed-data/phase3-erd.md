# SEPP — Processed Data Architecture: Phase 3 Entity Relationship Diagram (ERD)

This ERD illustrates the `exam_data` PostgreSQL schema and its foreign-key references to the existing `storage.stored_files` permanent storage registry.

```mermaid
erDiagram
    STORAGE_STORED_FILES {
        uuid file_id PK
        text s3_bucket
        text s3_key
        char64 sha256_checksum
    }

    EXAM_CATEGORIES {
        uuid category_id PK
        text code UK
        text display_name
    }

    EXAMS {
        uuid exam_id PK
        uuid category_id FK
        text code UK
        text name
        text default_language
    }

    EXAM_SESSIONS {
        uuid session_id PK
        uuid exam_id FK
        smallint exam_year
        text exam_stage
        text shift_name
        date exam_date
        text set_code
    }

    EXAM_PAPERS {
        uuid paper_id PK
        uuid session_id FK
        uuid raw_file_id FK
        text paper_code
        text title
        text primary_language
    }

    PAPER_SECTIONS {
        uuid section_id PK
        uuid paper_id FK
        uuid subject_id FK
        text section_name
        numeric positive_marks
        numeric negative_marks
    }

    SUBJECTS {
        uuid subject_id PK
        text code UK
        text name
    }

    CHAPTERS {
        uuid chapter_id PK
        uuid subject_id FK
        text name
    }

    MICRO_CONCEPTS {
        uuid micro_concept_id PK
        uuid chapter_id FK
        text name
    }

    SHARED_CONTEXTS {
        uuid context_id PK
        uuid source_file_id FK
        context_type context_type
        text body_markdown
        jsonb tables_json
    }

    QUESTIONS {
        uuid question_id PK
        uuid context_id FK
        uuid subject_id FK
        uuid chapter_id FK
        uuid raw_file_id FK
        uuid extracted_json_file_id FK
        question_type question_type
        text language_code
        text stem_markdown
        jsonb format_data
        jsonb answer_payload
        difficulty_level difficulty
        blooms_level blooms_level
        char64 content_hash
        validation_status validation_status
    }

    PAPER_QUESTIONS {
        uuid paper_question_id PK
        uuid paper_id FK
        uuid section_id FK
        uuid question_id FK
        text question_number
        text internal_choice_group
    }

    QUESTION_OPTIONS {
        uuid option_id PK
        uuid question_id FK
        uuid asset_file_id FK
        text option_label
        text option_text
        boolean is_correct
    }

    QUESTION_EXPLANATIONS {
        uuid explanation_id PK
        uuid question_id FK
        text solution_markdown
        explanation_provenance provenance
        boolean is_primary
    }

    ANSWER_KEYS {
        uuid answer_key_id PK
        uuid paper_id FK
        uuid source_file_id FK
        answer_key_type key_type
        boolean is_canonical
    }

    ANSWER_KEY_ENTRIES {
        uuid entry_id PK
        uuid answer_key_id FK
        uuid question_id FK
        boolean is_dropped
        text_array correct_option_labels
        jsonb numerical_answer
    }

    QUESTION_MICRO_CONCEPTS {
        uuid question_id PK, FK
        uuid micro_concept_id PK, FK
        boolean is_primary
    }

    QUESTION_ASSETS {
        uuid asset_id PK
        uuid question_id FK
        uuid context_id FK
        uuid asset_file_id FK
        asset_role asset_role
    }

    QUESTION_TRANSLATIONS {
        uuid translation_id PK
        uuid question_id FK
        text language_code
        text stem_markdown
        jsonb options_json
    }

    QUESTION_RELATIONSHIPS {
        uuid relationship_id PK
        uuid source_question_id FK
        uuid related_question_id FK
        question_relationship_type relationship_type
    }

    EXAM_CATEGORIES ||--o{ EXAMS : "contains"
    EXAMS ||--o{ EXAM_SESSIONS : "has_sessions"
    EXAM_SESSIONS ||--o{ EXAM_PAPERS : "has_papers"
    EXAM_PAPERS ||--o{ PAPER_SECTIONS : "divided_into"
    EXAM_PAPERS ||--o{ PAPER_QUESTIONS : "places"
    PAPER_SECTIONS ||--o{ PAPER_QUESTIONS : "groups"
    QUESTIONS ||--o{ PAPER_QUESTIONS : "appears_in"

    SUBJECTS ||--o{ CHAPTERS : "contains"
    CHAPTERS ||--o{ MICRO_CONCEPTS : "contains"
    QUESTIONS ||--o{ QUESTION_MICRO_CONCEPTS : "tagged_with"
    MICRO_CONCEPTS ||--o{ QUESTION_MICRO_CONCEPTS : "tags"

    SHARED_CONTEXTS ||--o{ QUESTIONS : "shared_by"
    QUESTIONS ||--o{ QUESTION_OPTIONS : "has_options"
    QUESTIONS ||--o{ QUESTION_EXPLANATIONS : "has_solutions"
    QUESTIONS ||--o{ QUESTION_ASSETS : "uses_diagrams"
    QUESTIONS ||--o{ QUESTION_TRANSLATIONS : "localized_in"
    QUESTIONS ||--o{ QUESTION_RELATIONSHIPS : "source_of_variant"
    QUESTIONS ||--o{ QUESTION_RELATIONSHIPS : "variant_of"

    EXAM_PAPERS ||--o{ ANSWER_KEYS : "has_keys"
    ANSWER_KEYS ||--o{ ANSWER_KEY_ENTRIES : "contains"
    QUESTIONS ||--o{ ANSWER_KEY_ENTRIES : "answered_by"

    STORAGE_STORED_FILES ||--o{ EXAM_PAPERS : "raw_file_id"
    STORAGE_STORED_FILES ||--o{ QUESTIONS : "raw_and_json_refs"
    STORAGE_STORED_FILES ||--o{ ANSWER_KEYS : "key_pdf_ref"
    STORAGE_STORED_FILES ||--o{ QUESTION_ASSETS : "s3_asset_ref"
```
