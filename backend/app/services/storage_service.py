"""Central Data Lake Service managing raw/, processed/, and curated/ storage zones."""

import hashlib
import json
from pathlib import Path
from typing import Any
import uuid

import boto3
from botocore.exceptions import ClientError
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.session import get_session_factory
from app.models.exam_data import Chapter, Exam, ExamPaper, Question, Subject
from app.models.storage import StoredFile

logger = get_logger(__name__)


class CentralDataLakeService:
    """Manages the 3 storage zones: raw/, processed/, and curated/."""

    def __init__(self, data_lake_root: Path | None = None) -> None:
        self.settings = get_settings()
        self.bucket_name = self.settings.s3_bucket_name or "exam-prep-datalake-c259b675"
        self.root_dir = data_lake_root or (Path(__file__).resolve().parents[2] / "data_lake")
        self.raw_dir = self.root_dir / "raw"
        self.processed_dir = self.root_dir / "processed"
        self.curated_dir = self.root_dir / "curated"

        # Ensure directories exist
        for d in (self.raw_dir, self.processed_dir, self.curated_dir):
            d.mkdir(parents=True, exist_ok=True)

    def _get_s3_client(self) -> Any:
        endpoint_url = getattr(self.settings, "s3_endpoint_url", None)
        if endpoint_url:
            return boto3.client(
                "s3",
                endpoint_url=endpoint_url,
                aws_access_key_id=self.settings.aws_access_key_id,
                aws_secret_access_key=self.settings.aws_secret_access_key,
                region_name=self.settings.aws_region,
            )
        try:
            return boto3.client(
                "s3",
                aws_access_key_id=self.settings.aws_access_key_id,
                aws_secret_access_key=self.settings.aws_secret_access_key,
                region_name=self.settings.aws_region,
            )
        except Exception as exc:
            logger.warning("Could not instantiate S3 client: %s", exc)
            return None

    def store_raw_document(
        self,
        content: bytes,
        filename: str,
        exam_category: str,
        exam_name: str,
        year: int | str,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Store immutable original document in the raw/ zone."""
        sha256_hash = hashlib.sha256(content).hexdigest()
        s3_key = f"raw/{exam_category}/{exam_name}/{year}/{filename}"

        # 1. Local data lake copy
        local_path = self.raw_dir / exam_category / exam_name / str(year) / filename
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_bytes(content)

        # 2. Upload to S3 if available
        s3 = self._get_s3_client()
        s3_version_id = None
        if s3:
            try:
                up_res = s3.put_object(
                    Bucket=self.bucket_name,
                    Key=s3_key,
                    Body=content,
                    Metadata={"sha256": sha256_hash, **(metadata or {})},
                )
                s3_version_id = up_res.get("VersionId")
            except Exception as exc:
                logger.warning("S3 raw storage upload warning for %s: %s", s3_key, exc)

        return {
            "s3_bucket": self.bucket_name,
            "s3_key": s3_key,
            "s3_version_id": s3_version_id,
            "sha256": sha256_hash,
            "size_bytes": len(content),
            "local_path": str(local_path),
        }

    def store_processed_artifact(
        self,
        data: dict[str, Any] | list[Any],
        artifact_name: str,
        exam_category: str,
        exam_name: str,
        year: int | str,
    ) -> dict[str, Any]:
        """Store extracted structured JSON / extraction report in processed/ zone."""
        content = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
        sha256_hash = hashlib.sha256(content).hexdigest()
        s3_key = f"processed/{exam_category}/{exam_name}/{year}/{artifact_name}"

        local_path = self.processed_dir / exam_category / exam_name / str(year) / artifact_name
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_bytes(content)

        s3 = self._get_s3_client()
        if s3:
            try:
                s3.put_object(
                    Bucket=self.bucket_name,
                    Key=s3_key,
                    Body=content,
                    ContentType="application/json",
                    Metadata={"sha256": sha256_hash},
                )
            except Exception as exc:
                logger.warning("S3 processed upload warning for %s: %s", s3_key, exc)

        return {
            "s3_bucket": self.bucket_name,
            "s3_key": s3_key,
            "sha256": sha256_hash,
            "local_path": str(local_path),
        }

    def export_curated_dataset_parquet(
        self,
        session: Session | None = None,
        only_verified: bool = True,
        output_filename: str | None = None,
    ) -> dict[str, Any]:
        """Export verified / approved questions from Supabase into Parquet format for analytics."""
        session_factory = get_session_factory()
        close_session = False
        if session is None:
            session = session_factory()
            close_session = True

        try:
            stmt = (
                select(
                    Question.question_id,
                    Question.question_type,
                    Question.language_code,
                    Question.stem_markdown,
                    Question.has_latex,
                    Question.difficulty,
                    Question.blooms_level,
                    Question.validation_status,
                    Question.confidence_score,
                    Question.created_at,
                    Subject.name.label("subject_name"),
                    Chapter.name.label("chapter_name"),
                )
                .join(Subject, Question.subject_id == Subject.subject_id)
                .outerjoin(Chapter, Question.chapter_id == Chapter.chapter_id)
            )

            if only_verified:
                stmt = stmt.where(Question.validation_status == "verified")

            rows = session.execute(stmt).fetchall()
            if not rows:
                logger.warning("No questions found matching criteria for Parquet export.")
                df = pd.DataFrame()
            else:
                data = [
                    {
                        "question_id": str(r.question_id),
                        "question_type": r.question_type,
                        "language": r.language_code,
                        "stem": r.stem_markdown,
                        "has_latex": r.has_latex,
                        "difficulty": r.difficulty,
                        "blooms_level": r.blooms_level,
                        "validation_status": r.validation_status,
                        "confidence_score": float(r.confidence_score) if r.confidence_score is not None else None,
                        "created_at": r.created_at.isoformat() if r.created_at else None,
                        "subject": r.subject_name,
                        "chapter": r.chapter_name or "General",
                    }
                    for r in rows
                ]
                df = pd.DataFrame(data)

            fname = output_filename or f"curated_questions_{'verified' if only_verified else 'all'}.parquet"
            local_parquet_path = self.curated_dir / fname
            df.to_parquet(local_parquet_path, engine="pyarrow", index=False)

            parquet_bytes = local_parquet_path.read_bytes()
            sha256_hash = hashlib.sha256(parquet_bytes).hexdigest()
            s3_key = f"curated/questions/{fname}"

            # Upload Parquet to S3 curated/ zone
            s3 = self._get_s3_client()
            if s3:
                try:
                    s3.put_object(
                        Bucket=self.bucket_name,
                        Key=s3_key,
                        Body=parquet_bytes,
                        ContentType="application/octet-stream",
                        Metadata={"sha256": sha256_hash, "record_count": str(len(df))},
                    )
                except Exception as exc:
                    logger.warning("S3 curated upload warning for %s: %s", s3_key, exc)

            return {
                "s3_bucket": self.bucket_name,
                "s3_key": s3_key,
                "record_count": len(df),
                "file_size_bytes": len(parquet_bytes),
                "sha256": sha256_hash,
                "local_path": str(local_parquet_path),
            }

        finally:
            if close_session:
                session.close()
