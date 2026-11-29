"""Crawler package adapters registry."""

from app.ingestion.crawler.adapters.nta_adapter import NTAPortalAdapter
from app.ingestion.crawler.adapters.other_adapters import (
    CBSEPortalAdapter,
    SSCPortalAdapter,
    UPSCPortalAdapter,
)
from app.ingestion.crawler.base_adapter import BasePortalAdapter

PORTAL_ADAPTERS: dict[str, BasePortalAdapter] = {
    "nta_jee": NTAPortalAdapter(),
    "upsc_cse": UPSCPortalAdapter(),
    "cbse_boards": CBSEPortalAdapter(),
    "ssc_exams": SSCPortalAdapter(),
}

__all__ = [
    "PORTAL_ADAPTERS",
    "BasePortalAdapter",
    "NTAPortalAdapter",
    "UPSCPortalAdapter",
    "CBSEPortalAdapter",
    "SSCPortalAdapter",
]
