"""Deterministic JSON Schema validator using existing SEPP schema contracts (read-only)."""

from functools import lru_cache
import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

_SCHEMAS_DIR = (
    Path(__file__).resolve().parents[4] / "docs" / "database" / "processed-data" / "schemas"
)


def _load_validator(filename: str) -> Draft202012Validator:
    schema_path = _SCHEMAS_DIR / filename
    if not schema_path.exists():
        raise FileNotFoundError(f"Required SEPP JSON Schema not found: {schema_path.name}")
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    return Draft202012Validator(schema, format_checker=FormatChecker())


class SEPPSchemaValidator:
    """Validates transformed records against existing question, shared-context, and answer-key schemas."""

    def __init__(self) -> None:
        self._question_validator = _load_validator("question.schema.json")
        self._context_validator = _load_validator("shared-context.schema.json")
        self._answer_key_validator = _load_validator("answer-key.schema.json")

    def _collect_errors(self, validator: Draft202012Validator, payload: dict[str, Any]) -> list[str]:
        errs: list[str] = []
        for err in sorted(validator.iter_errors(payload), key=lambda e: list(e.absolute_path)):
            loc = ".".join(str(p) for p in err.absolute_path) or "<root>"
            errs.append(f"{loc}: {err.message}")
        return errs

    def validate_question(self, payload: dict[str, Any]) -> list[str]:
        return self._collect_errors(self._question_validator, payload)

    def validate_shared_context(self, payload: dict[str, Any]) -> list[str]:
        return self._collect_errors(self._context_validator, payload)

    def validate_answer_key(self, payload: dict[str, Any]) -> list[str]:
        return self._collect_errors(self._answer_key_validator, payload)


@lru_cache
def get_schema_validator() -> SEPPSchemaValidator:
    """Return a cached SEPPSchemaValidator instance."""
    return SEPPSchemaValidator()
