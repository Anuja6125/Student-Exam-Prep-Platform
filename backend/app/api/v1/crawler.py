"""FastAPI router for Automated Web Crawler endpoints."""

import asyncio
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status

from app.api.deps import require_admin_api_key
from app.ingestion.crawler.adapters import PORTAL_ADAPTERS
from app.ingestion.crawler.crawler_service import AutomatedWebCrawlerService
from app.ingestion.crawler.schemas import CrawlJobRequest, CrawlJobSummary

router = APIRouter(
    prefix="/crawler",
    tags=["Automated Web Crawler"],
    dependencies=[Depends(require_admin_api_key)],
)

# Singleton service instance
_crawler_service = AutomatedWebCrawlerService()


@router.get("/portals", response_model=dict[str, Any])
def list_supported_portals() -> dict[str, Any]:
    """List all supported official examination portal adapters."""
    return {
        "status": "success",
        "supported_portals": [
            {
                "portal_id": adapter.portal_id,
                "portal_name": adapter.portal_name,
                "allowed_domains": sorted(adapter.allowed_domains),
                "exam_category": adapter.default_exam_category,
                "exam_name": adapter.default_exam_name,
            }
            for adapter in PORTAL_ADAPTERS.values()
        ],
    }


@router.post("/trigger", response_model=CrawlJobSummary, status_code=status.HTTP_202_ACCEPTED)
async def trigger_crawl_job(
    request: CrawlJobRequest,
    background_tasks: BackgroundTasks,
    run_async: bool = Query(default=False, description="Run in background asynchronously or wait"),
) -> CrawlJobSummary:
    """Trigger a web crawling job to discover, download, and ingest official exam resources."""
    for portal in request.portals:
        if portal not in PORTAL_ADAPTERS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Portal '{portal}' is not supported. Supported: {list(PORTAL_ADAPTERS.keys())}",
            )

    if run_async:
        background_tasks.add_task(_crawler_service.execute_crawl_job, request)
        return CrawlJobSummary(
            portals_targeted=request.portals,
            status="running",
            errors=["Job started in background task."],
        )

    # Run synchronously and return detailed summary
    return await _crawler_service.execute_crawl_job(request)


@router.get("/history", response_model=list[CrawlJobSummary])
def get_crawl_history() -> list[CrawlJobSummary]:
    """Retrieve history of all crawl executions, discovery metrics, and errors."""
    return _crawler_service.get_job_history()
