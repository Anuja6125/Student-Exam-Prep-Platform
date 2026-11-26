# SEPP — Phase 11: Question Structuring & Transformation Agent

## 1. Agent Responsibilities & Boundaries

`QuestionTransformationAgent` (`app/ingestion/transformers/question_transformer.py`) is a dedicated Gemini-powered transformation component that converts generic extraction output (`DispatchedResourceResult` from Phase 10) into **schema-validated** SEPP JSON records.

- **Does:**
  - Segments generic text into individual questions, options, shared passages, and answer-key entries.
  - Preserves LaTeX math, diagram/table references, page numbers, question numbers, and authoritative S3 provenance.
  - Deterministically validates every output against `question.schema.json`, `shared-context.schema.json`, and `answer-key.schema.json`.
  - Quarantines invalid items into `rejected_items` (never silently drops questions) and flags ambiguity in `uncertainty_flags` and `unmatched_answer_entries`.
- **Does NOT:**
  - Select parsers or execute collectors (Phase 10 responsibility).
  - Upload to S3 or write to Supabase PostgreSQL.
  - Generate new exam questions or answer questions from general knowledge.
  - Perform syllabus taxonomy classification.

## 2. Input & Output Structures

- **Input:** `DispatchedResourceResult` (Phase 10) + `TransformationMetadataInput` (authoritative exam & S3 `storage.stored_files` metadata).
- **Output:** `TransformationResult` containing validated `questions[]`, `shared_contexts[]`, `answer_keys[]`, `rejected_items[]`, `unmatched_answer_entries[]`, `uncertainty_flags[]`, and `status`.

## 3. Validation & Uncertainty Handling

- `SEPPSchemaValidator` (`app/ingestion/transformers/schema_validator.py`) loads the existing Draft 2020-12 schemas read-only from `docs/database/processed-data/schemas/`.
- Authoritative `source_reference` fields (`raw_file_id`, `s3_bucket`, `s3_key`, `raw_sha256`) are deterministically injected before validation so provenance cannot be hallucinated.
- Answer-key entries are cross-checked against extracted question numbers; unmatched entries are recorded in `unmatched_answer_entries`.
- If Gemini is unconfigured (`GEMINI_API_KEY` missing), the agent returns `status="unavailable"` cleanly.

## 4. Configuration & Testing

Uses existing `GEMINI_API_KEY` and `GEMINI_MODEL` settings in `app/core/config.py`.
```powershell
cd backend
.\.venv\Scripts\pytest.exe -v tests/test_phase11_question_transformer.py
```
