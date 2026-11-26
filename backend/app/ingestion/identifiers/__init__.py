"""Central file identification package powered by Google Magika."""

from app.ingestion.identifiers.magika_identifier import (
    MagikaFileIdentifier,
    get_file_identifier,
)
from app.ingestion.identifiers.schemas import (
    SUPPORTED_FILE_TYPES,
    FileIdentificationResult,
)

__all__ = [
    "FileIdentificationResult",
    "MagikaFileIdentifier",
    "SUPPORTED_FILE_TYPES",
    "get_file_identifier",
]
