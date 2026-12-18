"""Strict Pydantic schemas for Diagram Detection & Asset Management Agent."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class VisionDiagramDetection(BaseModel):
    """Single diagram detection returned by a Vision-Language Model."""

    has_diagram: bool = True
    question_id: str | None = None
    role: Literal["stem", "option", "explanation"] = "stem"
    option_label: str | None = None
    bbox: list[float] = Field(..., min_length=4, max_length=4)  # normalized [x0, y0, x1, y1] in 0..1
    diagram_type: str = "diagram"
    confidence: float = Field(..., ge=0.0, le=1.0)
    reason: str = ""

    @field_validator("bbox")
    @classmethod
    def validate_normalized_bbox(cls, v: list[float]) -> list[float]:
        x0, y0, x1, y1 = v
        # Gemini Vision commonly returns 0..1000 normalized coordinates; convert to 0..1
        if max(v) > 1.0 and max(v) <= 1000.0 and min(v) >= 0.0:
            x0, y0, x1, y1 = x0 / 1000.0, y0 / 1000.0, x1 / 1000.0, y1 / 1000.0
        if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
            raise ValueError(f"Normalized bbox must satisfy 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1, got {v}")
        return [x0, y0, x1, y1]


class VisionPageAnalysis(BaseModel):
    """Structured VLM output for a single page or image."""

    has_diagram: bool = False
    detections: list[VisionDiagramDetection] = Field(default_factory=list)
    notes: str = ""


class CropValidationResult(BaseModel):
    """Deterministic quality-check result for a cropped diagram PNG."""

    valid: bool
    width_px: int = 0
    height_px: int = 0
    file_size_bytes: int = 0
    sha256_checksum: str = ""
    blank_ratio: float = 0.0
    rejection_reason: str | None = None


class DiagramAgentBatchSummary(BaseModel):
    """Execution summary for a DiagramAgentOrchestrator run."""

    dry_run: bool
    pages_inspected: int = 0
    diagrams_detected: int = 0
    assets_uploaded: int = 0
    assets_skipped_idempotent: int = 0
    assets_rejected_quality: int = 0
    db_records_created: int = 0
    failures: list[str] = Field(default_factory=list)
