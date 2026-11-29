"""Unit and integration tests for Automated Web Crawler and Portal Adapters."""

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest import MonkeyPatch

from app.ingestion.crawler.adapters import PORTAL_ADAPTERS
from app.ingestion.crawler.adapters.nta_adapter import NTAPortalAdapter
from app.ingestion.crawler.adapters.other_adapters import CBSEPortalAdapter, UPSCPortalAdapter
from app.ingestion.crawler.crawler_service import AutomatedWebCrawlerService
from app.ingestion.crawler.schemas import (
    CrawlJobRequest,
    CrawlJobSummary,
    CrawlStatus,
    DiscoveredResource,
    DocumentCategory,
)


def test_supported_portals_registry():
    assert "nta_jee" in PORTAL_ADAPTERS
    assert "upsc_cse" in PORTAL_ADAPTERS
    assert "cbse_boards" in PORTAL_ADAPTERS
    assert "ssc_exams" in PORTAL_ADAPTERS

    nta = PORTAL_ADAPTERS["nta_jee"]
    assert nta.is_allowed_url("https://nta.ac.in/Downloads")
    assert nta.is_allowed_url("https://jeemain.nta.nic.in/document.pdf")
    assert not nta.is_allowed_url("https://malicious-site.com/fake.pdf")


def test_heuristic_document_classification():
    adapter = NTAPortalAdapter()
    assert adapter.classify_document("Final Answer Key for JEE Main 2024", "https://nta.ac.in/key.pdf") == DocumentCategory.FINAL_ANSWER_KEY
    assert adapter.classify_document("Provisional Answer Key Session 1", "https://nta.ac.in/prov.pdf") == DocumentCategory.PROVISIONAL_ANSWER_KEY
    assert adapter.classify_document("Question Paper B.Tech Shift 1", "https://nta.ac.in/qp.pdf") == DocumentCategory.QUESTION_PAPER
    assert adapter.classify_document("B Tech 2nd Apr 2026 Shift 1", "https://cdnbbsr.s3waas.gov.in/qp.pdf") == DocumentCategory.QUESTION_PAPER
    assert adapter.classify_document("Syllabus for JEE Main", "https://cdnbbsr.s3waas.gov.in/syl.pdf") == DocumentCategory.SYLLABUS
    assert adapter.classify_document("Public Notice for Exam Date", "https://nta.ac.in/notice.pdf") == DocumentCategory.PUBLIC_NOTICE
    assert adapter.classify_document("Downloads", "https://nta.ac.in/Downloads") == DocumentCategory.PORTAL_INDEX
    # Multi-signal verification using sample_text
    assert adapter.classify_document("Document", "https://nta.ac.in/doc.pdf", sample_text="Question Paper Name : B.Tech Shift 1 Total Marks : 300") == DocumentCategory.QUESTION_PAPER
    assert adapter.classify_document("Notice", "https://nta.ac.in/doc.pdf", sample_text="FINAL ANSWER KEY FOR JEE MAIN SESSION 1") == DocumentCategory.FINAL_ANSWER_KEY


def test_year_inference():
    adapter = NTAPortalAdapter()
    assert adapter.infer_year("JEE Main Question Paper 2024 Morning Shift") == 2024
    assert adapter.infer_year("2021_shift_1_paper.pdf") == 2021
    assert adapter.infer_year("Generic notice without digits") is None


@pytest.mark.anyio
async def test_crawler_service_duplicate_detection_and_safeguards(tmp_path: Path, monkeypatch: MonkeyPatch):
    service = AutomatedWebCrawlerService(downloads_cache_dir=tmp_path)

    # Mock duplicate check in DB
    mock_db = MagicMock()
    mock_existing_file = MagicMock()
    mock_existing_file.file_id = "test-existing-uuid"
    mock_existing_file.s3_key = "raw/college_entrance/jee-main/2024/existing.pdf"

    # Configure session factory mock
    mock_session = MagicMock()
    mock_session.__enter__.return_value = mock_db
    mock_session.__exit__.return_value = None
    mock_session_factory = MagicMock(return_value=mock_session)
    monkeypatch.setattr("app.ingestion.crawler.crawler_service.get_session_factory", lambda: mock_session_factory)

    # Case 1: Duplicate found in DB
    mock_db.execute.return_value.scalars.return_value.first.return_value = mock_existing_file

    mock_client = AsyncMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.content = b"%PDF-1.4 Mock PDF Content with enough bytes to pass sanity test" * 5
    mock_client.get.return_value = mock_resp

    res = DiscoveredResource(
        portal_id="nta_jee",
        portal_name="NTA JEE",
        source_url="https://nta.ac.in/sample.pdf",
        title="Sample Duplicate Paper",
        document_category=DocumentCategory.QUESTION_PAPER,
        exam_category="college_entrance",
        exam_name="jee-main",
        exam_year=2024,
    )

    await service._download_and_store_resource(mock_client, res, trigger_ingestion=False)
    assert res.download_status == "skipped_duplicate"
    assert res.file_id == "test-existing-uuid"
    assert res.s3_key == "raw/college_entrance/jee-main/2024/existing.pdf"

    # Case 2: New file, no duplicate
    mock_db.execute.return_value.scalars.return_value.first.return_value = None
    res_new = DiscoveredResource(
        portal_id="nta_jee",
        portal_name="NTA JEE",
        source_url="https://nta.ac.in/new.pdf",
        title="New Exam Paper 2024",
        document_category=DocumentCategory.QUESTION_PAPER,
        exam_category="college_entrance",
        exam_name="jee-main",
        exam_year=2024,
    )

    await service._download_and_store_resource(mock_client, res_new, trigger_ingestion=False)
    assert res_new.download_status == "downloaded"
    assert res_new.ingested_into_raw_storage is True
    assert res_new.s3_key is not None
    assert "raw/college_entrance/jee-main/2024/" in res_new.s3_key
    assert Path(res_new.local_filepath).exists()


def test_crawler_api_endpoints(monkeypatch: pytest.MonkeyPatch):
    from fastapi.testclient import TestClient
    from app.core.config import get_settings
    from app.main import app

    test_admin_key = "test-only-crawler-admin-key"
    monkeypatch.setenv("ADMIN_API_KEY", test_admin_key)
    get_settings.cache_clear()

    try:
        client = TestClient(app)
        headers = {"X-Admin-Key": test_admin_key}

        # 1. Portals list endpoint
        resp = client.get("/api/v1/crawler/portals", headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "success"
        portal_ids = [p["portal_id"] for p in data["supported_portals"]]
        assert "nta_jee" in portal_ids
        assert "upsc_cse" in portal_ids

        # 2. History endpoint
        resp_hist = client.get("/api/v1/crawler/history", headers=headers)
        assert resp_hist.status_code == 200
        assert isinstance(resp_hist.json(), list)
    finally:
        get_settings.cache_clear()
