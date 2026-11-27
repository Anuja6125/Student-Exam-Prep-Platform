"""Question Structuring & Transformation Agent powered by Google Gemini."""

import json
from typing import Any, Literal

from app.core.config import get_settings
from app.core.logging import get_logger
from app.ingestion.dispatcher.schemas import DispatchedResourceResult
from app.ingestion.transformers.schema_validator import (
    SEPPSchemaValidator,
    get_schema_validator,
)
from app.ingestion.transformers.schemas import (
    TransformationMetadataInput,
    TransformationResult,
    ValidationFailureRecord,
)

logger = get_logger(__name__)

_SYSTEM_INSTRUCTION = (
    "You are the SEPP Question Structuring & Transformation Agent. "
    "Convert the provided generic extracted examination text and page metadata into a JSON object "
    "with keys: 'shared_contexts' (list), 'questions' (list), 'answer_keys' (list), and "
    "'uncertainty_flags' (list of strings). "
    "STRICT RULES: "
    "1. Conform strictly to SEPP's question.schema.json, shared-context.schema.json, and answer-key.schema.json. "
    "2. Do NOT invent missing question text, options, answers, or metadata. "
    "3. Do NOT generate answers from general knowledge; only record answers explicitly present in the source. "
    "4. Do NOT perform syllabus taxonomy classification; keep micro_concepts as ['unclassified'] if not explicitly given. "
    "5. Preserve LaTeX math expressions, diagram/table references, question numbers, and shared passage context_id links. "
    "6. Flag any missing/ambiguous question numbers, answers, or diagram references in validation.issues and uncertainty_flags."
)


class QuestionTransformationAgent:
    """Transforms Phase 10 generic extraction results into schema-validated SEPP JSON records."""

    def __init__(
        self,
        api_key: str | None = None,
        model_name: str | None = None,
        genai_client: Any | None = None,
        validator: SEPPSchemaValidator | None = None,
        provider: Literal["local", "gemini", "hybrid"] | None = None,
    ) -> None:
        settings = get_settings()
        self._api_key = api_key if api_key is not None else settings.gemini_api_key
        self.model_name = model_name or settings.gemini_model
        self._client = genai_client
        self._validator = validator or get_schema_validator()
        if provider is not None:
            self.provider = provider
        elif genai_client is not None or api_key is not None:
            self.provider = "gemini"
        else:
            self.provider = settings.extraction_provider

    def is_available(self) -> bool:
        """Return True only when Gemini is enabled by provider config and credentials exist."""
        if self.provider == "local":
            return False
        return self._client is not None or bool(self._api_key and self._api_key.strip())

    def _get_client(self) -> Any:
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self._api_key)
        return self._client

    def _build_prompt(
        self,
        extraction: DispatchedResourceResult,
        metadata: TransformationMetadataInput,
    ) -> str:
        context_payload = {
            "original_source": extraction.original_source,
            "route_taken": extraction.route_taken,
            "page_count": extraction.page_count,
            "exam_metadata": metadata.model_dump(),
            "extracted_text": extraction.extracted_text,
        }
        return (
            f"{_SYSTEM_INSTRUCTION}\n\n"
            f"Extraction Input (JSON):\n{json.dumps(context_payload, ensure_ascii=False)}"
        )

    def _enforce_source_reference(
        self, item: dict[str, Any], metadata: TransformationMetadataInput, include_extracted_json: bool = False
    ) -> None:
        """Ensure authoritative S3 provenance is preserved and never hallucinated."""
        src = item.get("source_reference")
        if not isinstance(src, dict):
            src = {}
        src["raw_file_id"] = metadata.raw_file_id
        src["s3_bucket"] = metadata.s3_bucket
        src["s3_key"] = metadata.s3_key
        src["s3_version_id"] = metadata.s3_version_id
        src["raw_sha256"] = metadata.raw_sha256
        if include_extracted_json and metadata.extracted_json_file_id:
            src["extracted_json_file_id"] = metadata.extracted_json_file_id
        item["source_reference"] = src

    def transform(
        self,
        extraction: DispatchedResourceResult,
        metadata: TransformationMetadataInput | None = None,
    ) -> TransformationResult:
        """Transform generic Phase 10 extraction output into validated SEPP JSON records."""
        meta = metadata or TransformationMetadataInput()

        if not extraction.extracted_text.strip():
            return TransformationResult(
                original_source=extraction.original_source,
                agent_used=False,
                agent_available=self.is_available(),
                status="empty",
                warnings=["No extracted text available for transformation."],
            )

        if not self.is_available():
            return TransformationResult(
                original_source=extraction.original_source,
                agent_used=False,
                agent_available=False,
                status="unavailable",
                warnings=["Gemini API is not configured; transformation skipped."],
            )

        try:
            client = self._get_client()
            prompt = self._build_prompt(extraction, meta)
            response = client.models.generate_content(
                model=self.model_name,
                contents=prompt,
                config={"response_mime_type": "application/json"},
            )
            raw_text = getattr(response, "text", None)
            if not raw_text:
                raise ValueError("Gemini returned an empty response.")
            parsed_bundle = json.loads(raw_text)
            if not isinstance(parsed_bundle, dict):
                raise ValueError("Gemini output must be a JSON object.")
        except Exception as exc:
            logger.warning("Question transformation failed for '%s': %s", extraction.original_source, exc)
            return TransformationResult(
                original_source=extraction.original_source,
                agent_used=True,
                agent_available=True,
                status="error",
                errors=[f"Malformed or failed Gemini transformation output: {exc.__class__.__name__}: {exc}"],
            )

        raw_contexts = parsed_bundle.get("shared_contexts") or []
        raw_questions = parsed_bundle.get("questions") or []
        raw_answer_keys = parsed_bundle.get("answer_keys") or []
        uncertainty_flags = [str(f) for f in (parsed_bundle.get("uncertainty_flags") or [])]

        valid_contexts: list[dict[str, Any]] = []
        valid_questions: list[dict[str, Any]] = []
        valid_answer_keys: list[dict[str, Any]] = []
        rejected: list[ValidationFailureRecord] = []
        warnings: list[str] = []

        # 1. Validate Shared Contexts
        valid_context_ids: set[str] = set()
        for idx, ctx in enumerate(raw_contexts):
            if not isinstance(ctx, dict):
                rejected.append(
                    ValidationFailureRecord(
                        item_kind="shared_context",
                        item_index=idx,
                        errors=["Shared context item is not a JSON object."],
                    )
                )
                continue
            self._enforce_source_reference(ctx, meta, include_extracted_json=False)
            errs = self._validator.validate_shared_context(ctx)
            if errs:
                rejected.append(
                    ValidationFailureRecord(
                        item_kind="shared_context",
                        item_index=idx,
                        errors=errs,
                        raw_item=ctx,
                    )
                )
            else:
                valid_contexts.append(ctx)
                valid_context_ids.add(ctx["context_id"])

        # 2. Validate Questions
        extracted_q_numbers: set[str] = set()
        for idx, q in enumerate(raw_questions):
            if not isinstance(q, dict):
                rejected.append(
                    ValidationFailureRecord(
                        item_kind="question",
                        item_index=idx,
                        errors=["Question item is not a JSON object."],
                    )
                )
                continue
            self._enforce_source_reference(q, meta, include_extracted_json=True)
            errs = self._validator.validate_question(q)
            q_num = (
                q.get("exam_context", {}).get("question_number")
                if isinstance(q.get("exam_context"), dict)
                else None
            )
            if errs:
                rejected.append(
                    ValidationFailureRecord(
                        item_kind="question",
                        item_index=idx,
                        question_number=q_num,
                        errors=errs,
                        raw_item=q,
                    )
                )
            else:
                valid_questions.append(q)
                if q_num:
                    extracted_q_numbers.add(str(q_num))
                ctx_id = q.get("context_id")
                if ctx_id and ctx_id not in valid_context_ids:
                    uncertainty_flags.append(
                        f"Question '{q_num}' references context_id '{ctx_id}' not present in shared_contexts."
                    )
                val_issues = q.get("validation", {}).get("issues") or []
                for issue in val_issues:
                    uncertainty_flags.append(f"Q{q_num or idx}: {issue}")

        # 3. Validate Answer Keys & Cross-Check Question Numbers
        unmatched_answers: list[str] = []
        for idx, ak in enumerate(raw_answer_keys):
            if not isinstance(ak, dict):
                rejected.append(
                    ValidationFailureRecord(
                        item_kind="answer_key",
                        item_index=idx,
                        errors=["Answer key item is not a JSON object."],
                    )
                )
                continue
            self._enforce_source_reference(ak, meta, include_extracted_json=False)
            errs = self._validator.validate_answer_key(ak)
            if errs:
                rejected.append(
                    ValidationFailureRecord(
                        item_kind="answer_key",
                        item_index=idx,
                        errors=errs,
                        raw_item=ak,
                    )
                )
            else:
                valid_answer_keys.append(ak)
                for entry in ak.get("entries", []):
                    q_no = str(entry.get("question_number", ""))
                    if extracted_q_numbers and q_no not in extracted_q_numbers:
                        unmatched_answers.append(q_no)
                        uncertainty_flags.append(
                            f"Answer key entry for question '{q_no}' has no matching extracted question."
                        )

        if rejected:
            warnings.append(f"{len(rejected)} item(s) failed JSON Schema validation and were quarantined.")

        if not valid_questions and not valid_contexts and not valid_answer_keys:
            status = "error" if rejected else "empty"
        elif rejected or unmatched_answers:
            status = "partial"
        else:
            status = "success"

        return TransformationResult(
            original_source=extraction.original_source,
            questions=valid_questions,
            shared_contexts=valid_contexts,
            answer_keys=valid_answer_keys,
            rejected_items=rejected,
            unmatched_answer_entries=unmatched_answers,
            uncertainty_flags=list(dict.fromkeys(uncertainty_flags)),
            agent_used=True,
            agent_available=True,
            status=status,
            warnings=warnings,
            errors=[],
        )
