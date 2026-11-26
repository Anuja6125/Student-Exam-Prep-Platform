"""Configuration checks for SQLAlchemy, Alembic, and AWS S3 (no live mutations)."""

from pathlib import Path

from alembic.config import Config as AlembicConfig

from app.core.config import _normalize_postgres_uri, get_settings
from app.db.session import get_engine, get_session_factory
from app.storage.s3 import get_s3_client


def test_postgres_uri_normalization_encodes_at_in_password() -> None:
    raw = "postgresql://user:pa@ss@db.example.com:6543/postgres"
    normalized = _normalize_postgres_uri(raw)
    assert normalized == "postgresql+psycopg://user:pa%40ss@db.example.com:6543/postgres"


def test_sqlalchemy_engine_and_session_factory_initialize() -> None:
    settings = get_settings()
    assert settings.sqlalchemy_database_uri is not None
    engine = get_engine()
    assert engine.dialect.name == "postgresql"
    session_factory = get_session_factory()
    assert session_factory is not None


def test_s3_client_initializes_from_environment() -> None:
    s3 = get_s3_client()
    assert s3.bucket_name == "exam-prep-datalake-c259b675"
    assert s3.region_name == "ap-south-1"
    assert s3.client is not None


def test_alembic_config_loads() -> None:
    ini_path = Path(__file__).resolve().parents[1] / "alembic.ini"
    assert ini_path.exists()
    alembic_cfg = AlembicConfig(str(ini_path))
    assert alembic_cfg.get_main_option("script_location") == "alembic"
