"""API v1 router aggregating all v1 endpoints."""

from fastapi import APIRouter

from app.api.v1.analytics import router as analytics_router
from app.api.v1.crawler import router as crawler_router
from app.api.v1.health import router as health_router
from app.api.v1.knowledge_graph import router as knowledge_graph_router
from app.api.v1.mock_tests import router as mock_tests_router
from app.api.v1.students import router as students_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(analytics_router)
api_v1_router.include_router(mock_tests_router)
api_v1_router.include_router(crawler_router)
api_v1_router.include_router(knowledge_graph_router)
api_v1_router.include_router(students_router)

