"""Pytest fixtures for SEPP Backend tests."""

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Provide a FastAPI TestClient instance."""
    with TestClient(app) as test_client:
        yield test_client
