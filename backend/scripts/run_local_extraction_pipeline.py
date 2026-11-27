"""Batch local PDF extraction, checkpointing, deduplication, and idempotent Supabase loader.

Usage:
  1. Audit + sample native dry-run (4 PDFs):
     python scripts/run_local_extraction_pipeline.py --mode native --limit 4 --dry-run
  2. Full native-text batch + commit to Supabase:
     python scripts/run_local_extraction_pipeline.py --mode native --commit-to-supabase
  3. OCR batch (embedded-image + scanned PDFs) + commit:
     python scripts/run_local_extraction_pipeline.py --mode ocr --limit 3 --max-ocr-pages-per-pdf 6 --commit-to-supabase
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import re
import sys
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from pydantic import BaseModel
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.session import get_session_factory
from app.ingestion.extraction.local_jee_extractor import LocalJEEExtractor
from app.ingestion.extraction.schemas import DataExtractionResult
from app.models.exam_data import AnswerKeyEntry, ExamPaper, Question
from app.services.exam_data_service import ExtractionDatabaseLoader, _compute_content_hash
from app.services.taxonomy_enrichment_service import TaxonomyEnrichmentService

logger = get_logger(__name__)

PAPERS_DIR = BACKEND_DIR / "sample_data" / "jee_main_papers"
MANIFEST_PATH = PAPERS_DIR / "source_manifest.json"
RUNS_DIR = PAPERS_DIR / "local_extraction_runs"
BUNDLES_DIR = RUNS_DIR / "bundles"
STATE_PATH = RUNS_DIR / "pipeline_state.json"
ERROR_LOG_PATH = RUNS_DIR / "errors.log"
AUDIT_PATH = RUNS_DIR / "manifest_audit.json"
EXTRACTOR_VERSION = "1.0.0"


class _PdfBundleCache(BaseModel):
    extractor_version: str = EXTRACTOR_VERSION
    sha256: str
    local_path: str
    content_format: str
    use_ocr: bool
    bundles: list[DataExtractionResult]


def _setup_file_error_logger() -> logging.Logger:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    err_logger = logging.getLogger("sepp.local_batch_errors")
    err_logger.setLevel(logging.INFO)
    if not err_logger.handlers:
        fh = logging.FileHandler(ERROR_LOG_PATH, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
        err_logger.addHandler(fh)
    return err_logger


def _norm_stem_key(subject: str, stem: str) -> str:
    norm = re.sub(r"[^a-z0-9]+", " ", (stem or "").lower()).strip()
    return hashlib.sha256(f"{subject.strip().lower()}||{norm}".encode("utf-8")).hexdigest()


def audit_manifest(manifest_path: Path = MANIFEST_PATH) -> dict[str, Any]:
    """STEP 1: Audit existing 118 verified PDFs using source_manifest.json metadata."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    pdfs = list(manifest.get("verified_pdfs") or [])
    by_format = Counter(p.get("content_format", "unknown") for p in pdfs)
    by_category = Counter(p.get("paper_category", "unknown") for p in pdfs)
    existing_files = sum(1 for p in pdfs if (BACKEND_DIR / str(p.get("local_path", ""))).exists())

    audit = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_verified_pdfs": len(pdfs),
        "existing_on_disk": existing_files,
        "by_content_format": dict(by_format),
        "by_paper_category": dict(by_category),
        "native_digital_text_count": by_format.get("native_digital_text_questions", 0),
        "embedded_image_pdfs_count": by_format.get(
            "official_nta_metadata_text_with_embedded_question_images", 0
        ),
        "scanned_pdfs_count": by_format.get("scanned_image_pdf_requires_ocr", 0),
    }
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    AUDIT_PATH.write_text(json.dumps(audit, indent=2), encoding="utf-8")
    return audit


def _load_state() -> dict[str, Any]:
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "extracted_files": {},
        "committed_files": {},
        "errors": {},
        "last_updated": None,
    }


def _save_state(state: dict[str, Any]) -> None:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    state["last_updated"] = datetime.now(timezone.utc).isoformat()
    STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")


def _prioritize_entries(pdfs: list[dict[str, Any]], mode: str) -> list[dict[str, Any]]:
    native = [p for p in pdfs if p.get("content_format") == "native_digital_text_questions"]
    # Process smaller subject-wise & single-shift native PDFs before massive multi-shift bundles
    cat_rank = {
        "subject_wise_native_text_paper_1": 0,
        "shift_combined_paper_1": 1,
        "session_native_text_bundle_paper_1": 2,
    }
    native.sort(key=lambda p: (cat_rank.get(str(p.get("paper_category")), 9), int(p.get("page_count") or 999)))

    embedded = [
        p
        for p in pdfs
        if p.get("content_format") == "official_nta_metadata_text_with_embedded_question_images"
    ]
    embedded.sort(key=lambda p: (int(p.get("page_count") or 999), str(p.get("year"))))
    scanned = [p for p in pdfs if p.get("content_format") == "scanned_image_pdf_requires_ocr"]

    if mode == "native":
        return native
    if mode == "ocr":
        return scanned + embedded
    return native + scanned + embedded


def _deduplicate_bundle(
    bundle: DataExtractionResult,
    seen_hashes: set[str],
    seen_stem_keys: set[str],
) -> tuple[DataExtractionResult, int]:
    """Strip duplicate questions already seen across DB or prior files in the batch."""
    kept: list[dict[str, Any]] = []
    skipped = 0
    for q in bundle.questions:
        stem = str((q.get("content") or {}).get("stem") or "").strip()
        raw_opts = list(q.get("options") or [])
        c_hash = _compute_content_hash(stem, raw_opts)
        subj = str((q.get("taxonomy") or {}).get("subject") or "General")
        s_key = _norm_stem_key(subj, stem)
        if c_hash in seen_hashes or s_key in seen_stem_keys:
            skipped += 1
            continue
        seen_hashes.add(c_hash)
        seen_stem_keys.add(s_key)
        kept.append(q)

    kept_qnums = {str((q.get("exam_context") or {}).get("question_number") or "") for q in kept}
    filtered_keys: list[dict[str, Any]] = []
    for ak in bundle.answer_keys:
        entries = [e for e in (ak.get("entries") or []) if str(e.get("question_number") or "") in kept_qnums]
        if entries:
            ak_copy = dict(ak)
            ak_copy["entries"] = entries
            filtered_keys.append(ak_copy)

    updated = bundle.model_copy(
        update={
            "questions": kept,
            "answer_keys": filtered_keys,
        }
    )
    return updated, skipped


def run_pipeline(
    *,
    mode: str = "native",
    limit: int | None = None,
    commit_to_supabase: bool = False,
    with_ocr_inline: bool = False,
    max_ocr_pages_per_pdf: int | None = None,
    force_reextract: bool = False,
    path_filter: str | None = None,
) -> dict[str, Any]:
    err_logger = _setup_file_error_logger()
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    BUNDLES_DIR.mkdir(parents=True, exist_ok=True)

    settings = get_settings()
    audit = audit_manifest()
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    candidates = _prioritize_entries(list(manifest.get("verified_pdfs") or []), mode=mode)
    if path_filter:
        candidates = [c for c in candidates if path_filter.lower() in str(c.get("local_path", "")).lower()]
    if limit is not None and limit > 0:
        candidates = candidates[:limit]

    state = _load_state()
    extractor = LocalJEEExtractor()
    loader = ExtractionDatabaseLoader()

    # Load existing DB fingerprints to guarantee cross-PDF deduplication and preservation
    seen_hashes: set[str] = set()
    seen_stem_keys: set[str] = set()
    db_before: dict[str, int] = {}
    session_factory = get_session_factory()
    with session_factory() as db:
        db_before = {
            "exam_papers": int(db.execute(select(func.count(ExamPaper.paper_id))).scalar_one() or 0),
            "questions": int(db.execute(select(func.count(Question.question_id))).scalar_one() or 0),
            "answer_key_entries": int(db.execute(select(func.count(AnswerKeyEntry.entry_id))).scalar_one() or 0),
        }
        existing_rows = db.execute(
            select(Question.content_hash, Question.stem_markdown, Question.subject_id)
        ).all()
        for ch, st, _ in existing_rows:
            if ch:
                seen_hashes.add(ch)
            # Also store coarse stem digest regardless of subject label normalization
            if st:
                seen_stem_keys.add(hashlib.sha256(re.sub(r"[^a-z0-9]+", " ", st.lower()).strip().encode()).hexdigest())

        if commit_to_supabase:
            # Ensure canonical JEE syllabus catalog exists before loading bundles
            TaxonomyEnrichmentService(provider="local").seed_canonical_catalog(db)
            db.commit()

    stats: dict[str, Any] = {
        "provider_config": {
            "extraction_provider": settings.extraction_provider,
            "critic_provider": settings.critic_provider,
            "taxonomy_provider": settings.taxonomy_provider,
            "ollama_enabled": settings.ollama_enabled,
        },
        "audit": audit,
        "mode": mode,
        "commit_to_supabase": commit_to_supabase,
        "target_pdfs_count": len(candidates),
        "pdfs_extracted_now": 0,
        "pdfs_resumed_from_cache": 0,
        "pdfs_failed": 0,
        "total_bundles_produced": 0,
        "total_valid_questions": 0,
        "total_rejected_items": 0,
        "total_duplicates_skipped": 0,
        "total_answered_questions": 0,
        "total_classified_questions": 0,
        "total_pending_classification": 0,
        "total_inserted_questions_supabase": 0,
        "total_skipped_questions_supabase": 0,
        "per_file_results": [],
        "db_before": db_before,
        "db_after": db_before,
    }

    for entry in candidates:
        rel_path = str(entry.get("local_path") or "")
        pdf_path = BACKEND_DIR / rel_path
        sha = str(entry.get("sha256") or "")
        if not sha and pdf_path.exists():
            sha = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(rel_path).stem)[:60]
        is_native = entry.get("content_format") == "native_digital_text_questions"
        use_ocr = True if not is_native else with_ocr_inline
        cache_tag = f"{'ocr' if use_ocr else 'text'}_{max_ocr_pages_per_pdf or 'all'}"
        cache_file = BUNDLES_DIR / f"{sha[:16]}_{slug}_{cache_tag}.json"

        bundles: list[DataExtractionResult] = []
        try:
            if cache_file.exists() and not force_reextract:
                cached = _PdfBundleCache.model_validate_json(cache_file.read_text(encoding="utf-8"))
                if cached.extractor_version == EXTRACTOR_VERSION:
                    bundles = cached.bundles
                    stats["pdfs_resumed_from_cache"] += 1
            if not bundles and not (cache_file.exists() and not force_reextract):
                bundles = extractor.extract_pdf(
                    pdf_path,
                    manifest_entry=entry,
                    use_ocr=use_ocr,
                    max_ocr_pages=max_ocr_pages_per_pdf,
                )
                payload = _PdfBundleCache(
                    sha256=sha,
                    local_path=rel_path,
                    content_format=str(entry.get("content_format") or ""),
                    use_ocr=use_ocr,
                    bundles=bundles,
                )
                cache_file.write_text(payload.model_dump_json(indent=2), encoding="utf-8")
                stats["pdfs_extracted_now"] += 1
                state["extracted_files"][sha] = {
                    "local_path": rel_path,
                    "cache_file": str(cache_file.relative_to(BACKEND_DIR)),
                    "bundles_count": len(bundles),
                    "questions_count": sum(len(b.questions) for b in bundles),
                }
                _save_state(state)
        except Exception as exc:
            stats["pdfs_failed"] += 1
            msg = f"Extraction failed for {rel_path}: {exc.__class__.__name__}: {exc}"
            logger.exception(msg)
            err_logger.error(msg)
            state["errors"][sha or rel_path] = msg
            _save_state(state)
            continue

        file_valid = 0
        file_rejected = 0
        file_dups = 0
        file_inserted = 0

        for b in bundles:
            stats["total_bundles_produced"] += 1
            file_rejected += len(b.rejected_items)
            stats["total_rejected_items"] += len(b.rejected_items)

            # Deduplicate against already seen DB/batch questions (also track bare stem digest)
            deduped, dup_cnt = _deduplicate_bundle(b, seen_hashes=seen_hashes, seen_stem_keys=seen_stem_keys)
            # Track bare stem digest into seen_stem_keys as well
            for q in deduped.questions:
                st = str((q.get("content") or {}).get("stem") or "")
                seen_stem_keys.add(hashlib.sha256(re.sub(r"[^a-z0-9]+", " ", st.lower()).strip().encode()).hexdigest())

            file_dups += dup_cnt
            stats["total_duplicates_skipped"] += dup_cnt
            file_valid += len(deduped.questions)
            stats["total_valid_questions"] += len(deduped.questions)

            for q in deduped.questions:
                ans = q.get("answer") or {}
                if ans.get("correct_option_labels") or (isinstance(ans.get("numerical"), dict) and ans["numerical"].get("exact_value") is not None):
                    stats["total_answered_questions"] += 1
                if (q.get("taxonomy") or {}).get("chapter"):
                    stats["total_classified_questions"] += 1
                else:
                    stats["total_pending_classification"] += 1

            if commit_to_supabase and deduped.questions:
                commit_key = f"{sha}:{b.metadata_result.shift}:{b.metadata_result.subject}"
                if commit_key in state["committed_files"]:
                    continue
                with session_factory() as db:
                    try:
                        summary = loader.load_extraction_result(db, deduped)
                        if summary.status == "error":
                            db.rollback()
                            err_msg = "; ".join(summary.errors)
                            err_logger.error("Supabase load failed for %s: %s", commit_key, err_msg)
                            state["errors"][commit_key] = err_msg
                        else:
                            db.commit()
                            file_inserted += summary.inserted_questions
                            stats["total_inserted_questions_supabase"] += summary.inserted_questions
                            stats["total_skipped_questions_supabase"] += summary.skipped_questions
                            state["committed_files"][commit_key] = {
                                "inserted_questions": summary.inserted_questions,
                                "skipped_questions": summary.skipped_questions,
                                "paper_id": str(summary.paper_id) if summary.paper_id else None,
                            }
                        _save_state(state)
                    except Exception as exc:
                        db.rollback()
                        err_msg = f"{exc.__class__.__name__}: {exc}"
                        err_logger.error("Supabase commit exception for %s: %s", commit_key, err_msg)
                        state["errors"][commit_key] = err_msg
                        _save_state(state)

        stats["per_file_results"].append(
            {
                "local_path": rel_path,
                "year": entry.get("year"),
                "valid_questions": file_valid,
                "rejected_items": file_rejected,
                "duplicates_skipped": file_dups,
                "inserted_to_supabase": file_inserted,
            }
        )

    with session_factory() as db:
        stats["db_after"] = {
            "exam_papers": int(db.execute(select(func.count(ExamPaper.paper_id))).scalar_one() or 0),
            "questions": int(db.execute(select(func.count(Question.question_id))).scalar_one() or 0),
            "answer_key_entries": int(db.execute(select(func.count(AnswerKeyEntry.entry_id))).scalar_one() or 0),
        }

    report_path = RUNS_DIR / f"last_run_{mode}_{'commit' if commit_to_supabase else 'dryrun'}.json"
    report_path.write_text(json.dumps(stats, indent=2), encoding="utf-8")
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Run SEPP local PDF extraction and optional Supabase loader.")
    parser.add_argument("--mode", choices=["native", "ocr", "all"], default="native")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--commit-to-supabase", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="Explicitly skip Supabase writes (default).")
    parser.add_argument("--with-ocr-inline", action="store_true")
    parser.add_argument("--max-ocr-pages-per-pdf", type=int, default=None)
    parser.add_argument("--force-reextract", action="store_true")
    parser.add_argument("--filter", type=str, default=None, help="Filter local_path substring.")
    args = parser.parse_args()

    commit = bool(args.commit_to_supabase) and not bool(args.dry_run)
    res = run_pipeline(
        mode=args.mode,
        limit=args.limit,
        commit_to_supabase=commit,
        with_ocr_inline=args.with_ocr_inline,
        max_ocr_pages_per_pdf=args.max_ocr_pages_per_pdf,
        force_reextract=args.force_reextract,
        path_filter=args.filter,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
