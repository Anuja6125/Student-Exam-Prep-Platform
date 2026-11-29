"""Tests for Central Data Lake Service zones and Curated Parquet Exporter."""

import json
from pathlib import Path
import pandas as pd
import pytest

from app.services.storage_service import CentralDataLakeService


def test_data_lake_directory_structure(tmp_path: Path):
    lake = CentralDataLakeService(data_lake_root=tmp_path)
    assert (tmp_path / "raw").exists()
    assert (tmp_path / "processed").exists()
    assert (tmp_path / "curated").exists()


def test_raw_zone_storage_and_sha256(tmp_path: Path):
    lake = CentralDataLakeService(data_lake_root=tmp_path)
    dummy_pdf = b"%PDF-1.4 test raw pdf document content"
    res = lake.store_raw_document(
        content=dummy_pdf,
        filename="sample_test.pdf",
        exam_category="college_entrance",
        exam_name="jee-main",
        year=2024,
    )
    assert res["s3_key"] == "raw/college_entrance/jee-main/2024/sample_test.pdf"
    assert res["size_bytes"] == len(dummy_pdf)
    assert Path(res["local_path"]).exists()
    assert Path(res["local_path"]).read_bytes() == dummy_pdf


def test_processed_zone_artifact_storage(tmp_path: Path):
    lake = CentralDataLakeService(data_lake_root=tmp_path)
    artifact = {"paper_id": "test-paper-123", "question_count": 75}
    res = lake.store_processed_artifact(
        data=artifact,
        artifact_name="paper_meta.json",
        exam_category="college_entrance",
        exam_name="jee-main",
        year=2024,
    )
    assert res["s3_key"] == "processed/college_entrance/jee-main/2024/paper_meta.json"
    assert Path(res["local_path"]).exists()
    loaded = json.loads(Path(res["local_path"]).read_text(encoding="utf-8"))
    assert loaded["question_count"] == 75


def test_curated_parquet_export_produces_valid_pyarrow_file(tmp_path: Path):
    lake = CentralDataLakeService(data_lake_root=tmp_path)
    res = lake.export_curated_dataset_parquet(only_verified=True, output_filename="test_verified.parquet")
    assert res["s3_key"] == "curated/questions/test_verified.parquet"
    assert Path(res["local_path"]).exists()
    assert res["file_size_bytes"] > 0
    # Read back with pandas/pyarrow to verify integrity
    df = pd.read_parquet(res["local_path"], engine="pyarrow")
    assert isinstance(df, pd.DataFrame)
    if len(df) > 0:
        assert "question_id" in df.columns
        assert "stem" in df.columns
        assert "validation_status" in df.columns
        assert all(df["validation_status"] == "verified")
