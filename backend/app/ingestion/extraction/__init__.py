"""Phase 13 Data Extraction package (Metadata Extraction + Data Extraction Agent)."""

from app.ingestion.extraction.data_extraction_agent import DataExtractionAgent
from app.ingestion.extraction.local_jee_extractor import LocalJEEExtractor
from app.ingestion.extraction.metadata_extractor import DeterministicMetadataExtractor
from app.ingestion.extraction.schemas import (
    DataExtractionResult,
    ExtractedMarkingScheme,
    MetadataConflict,
    MetadataExtractionResult,
    MetadataFieldProvenance,
)

__all__ = [
    "DataExtractionAgent",
    "DataExtractionResult",
    "DeterministicMetadataExtractor",
    "ExtractedMarkingScheme",
    "LocalJEEExtractor",
    "MetadataConflict",
    "MetadataExtractionResult",
    "MetadataFieldProvenance",
]
