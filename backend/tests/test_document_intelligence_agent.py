"""Unit tests for DocumentIntelligenceAgent orchestrator."""

from __future__ import annotations

from types import SimpleNamespace
import uuid

import fitz

from app.ingestion.diagrams.schemas import DiagramAgentBatchSummary
from app.ingestion.document_intelligence_agent import DocumentIntelligenceAgent


def _make_pdf_bytes() -> bytes:
    doc = fitz.open()
    doc.new_page(width=595, height=842)
    return doc.tobytes()


def test_document_intelligence_agent_dry_run_processes_verified_question_incomplete_stages(tmp_path):
    raw_id = uuid.uuid4()
    src_id = uuid.uuid4()
    qid = uuid.uuid4()
    pdf_bytes = _make_pdf_bytes()

    class FakeS3:
        def __init__(self):
            self.client = SimpleNamespace(
                get_object=lambda **_kw: {"Body": SimpleNamespace(read=lambda: pdf_bytes)}
            )

    diagram_calls = []

    class FakeDiagramAgent:
        def process_page(self, _db, **kwargs):
            diagram_calls.append(kwargs["source_page_number"])
            return DiagramAgentBatchSummary(dry_run=True, pages_inspected=1)

    class FakeCritic:
        def _deterministic_pre_check(self, _q):
            return False, "", []

        def verify_question(self, _q):
            return SimpleNamespace(
                verification_status="verified",
                independent_answer="A",
                extracted_answer="A",
                confidence_score=0.99,
            )

    class FakeDB:
        def execute(self, stmt, _params=None):
            sql = str(stmt)
            if "archive_storage.stored_files" in sql:
                return SimpleNamespace(
                    fetchone=lambda: SimpleNamespace(
                        file_id=raw_id,
                        primary_source_id=src_id,
                        s3_bucket="b",
                        s3_key="k.pdf",
                        sha256_checksum="a" * 64,
                    )
                )
            if "FROM exam_data.questions" in sql:
                return SimpleNamespace(
                    fetchall=lambda: [
                        SimpleNamespace(
                            question_id=qid,
                            question_type="mcq_single",
                            stem_markdown="Find E = mc^2 from figure",
                            format_data={},
                            validation_status="verified",
                            source_page_number=1,
                            subject="Mathematics",
                        )
                    ]
                )
            return SimpleNamespace(
                fetchall=lambda: [
                    SimpleNamespace(option_label="A", option_text="2", is_correct=True),
                    SimpleNamespace(option_label="B", option_text="3", is_correct=False),
                    SimpleNamespace(option_label="C", option_text="4", is_correct=False),
                    SimpleNamespace(option_label="D", option_text="5", is_correct=False),
                ]
            )

    from app.ingestion.quota_manager import GeminiQuotaManager, GeminiResponseCache

    agent = DocumentIntelligenceAgent(
        s3_client=FakeS3(),
        diagram_agent=FakeDiagramAgent(),
        critic_agent=FakeCritic(),
        quota_manager=GeminiQuotaManager(state_path=tmp_path / "q.json"),
        response_cache=GeminiResponseCache(cache_path=tmp_path / "c.json"),
    )
    pkg = agent.process_document(FakeDB(), raw_file_id=raw_id, dry_run=True)

    assert len(pkg.questions) == 1
    assert diagram_calls == [1]  # ran even though academic_status=='verified'
    assert pkg.questions[0].stage_status.visual_assets_done is True
    assert pkg.questions[0].stage_status.critic_done is True
    assert pkg.errors == []


def test_span_scoped_visual_detection_ignores_out_of_span_drawings():
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    # Drawing at the very top (y=10..40) outside question span
    page.draw_rect(fitz.Rect(50, 10, 150, 40))
    assert DocumentIntelligenceAgent._span_has_visual_content(
        page, [0.04, 0.5, 0.96, 0.9], "What is the capital of India?"
    ) is False
    # Drawing inside question span (y=450..500)
    page.draw_rect(fitz.Rect(50, 450, 150, 500))
    assert DocumentIntelligenceAgent._span_has_visual_content(
        page, [0.04, 0.5, 0.96, 0.9], "What is the capital of India?"
    ) is True


def test_quota_budget_cache_and_dry_run_read_only(tmp_path):
    from app.ingestion.quota_manager import (
        GeminiQuotaManager,
        GeminiResponseCache,
        QuotaBudgetExceededError,
    )

    state_file = tmp_path / "quota.json"
    cache_file = tmp_path / "cache.json"
    qm = GeminiQuotaManager(state_path=state_file, daily_budget=2, batch_budget=2)
    cache = GeminiResponseCache(cache_path=cache_file)

    # Dry-run must not write persistent files
    qm.check_and_consume(1, dry_run=True)
    cache.set("k1", {"verification_status": "verified"}, dry_run=True)
    assert not state_file.exists()
    assert not cache_file.exists()

    # Live run writes state and cache
    qm2 = GeminiQuotaManager(state_path=state_file, daily_budget=1, batch_budget=2)
    qm2.check_and_consume(1, dry_run=False)
    assert state_file.exists()
    try:
        qm2.check_and_consume(1, dry_run=False)
        assert False, "Expected QuotaBudgetExceededError"
    except QuotaBudgetExceededError:
        pass

    cache.set("k1", {"verification_status": "verified"}, dry_run=False)
    assert cache.get("k1") == {"verification_status": "verified"}


def test_cache_key_includes_image_sha256():
    from app.ingestion.quota_manager import GeminiResponseCache

    k1 = GeminiResponseCache.build_key("critic_solver", "v1", {"stem": "x", "image_sha256": "aaa"})
    k2 = GeminiResponseCache.build_key("critic_solver", "v1", {"stem": "x", "image_sha256": "bbb"})
    assert k1 != k2


def test_quota_exhaustion_pauses_without_marking_critic_done(tmp_path):
    from app.ingestion.quota_manager import GeminiQuotaManager, GeminiResponseCache

    raw_id = uuid.uuid4()
    src_id = uuid.uuid4()
    qid = uuid.uuid4()
    pdf_bytes = _make_pdf_bytes()

    class FakeS3:
        def __init__(self):
            self.client = SimpleNamespace(
                get_object=lambda **_kw: {"Body": SimpleNamespace(read=lambda: pdf_bytes)}
            )

    class FakeDiagramAgent:
        def process_page(self, _db, **_kwargs):
            return DiagramAgentBatchSummary(dry_run=True, pages_inspected=1)

    class FakeCritic:
        def _deterministic_pre_check(self, _q):
            return False, "", []

        def verify_question(self, _q):
            raise AssertionError("Should not be called when quota is exhausted")

    class FakeDB:
        def execute(self, stmt, _params=None):
            sql = str(stmt)
            if "archive_storage.stored_files" in sql:
                return SimpleNamespace(
                    fetchone=lambda: SimpleNamespace(
                        file_id=raw_id, primary_source_id=src_id, s3_bucket="b", s3_key="k.pdf", sha256_checksum="a" * 64
                    )
                )
            if "FROM exam_data.questions" in sql:
                return SimpleNamespace(
                    fetchall=lambda: [
                        SimpleNamespace(
                            question_id=qid, question_type="mcq_single", stem_markdown="Plain text question",
                            format_data={}, validation_status="unverified", source_page_number=1, subject="Physics"
                        )
                    ]
                )
            return SimpleNamespace(fetchall=lambda: [SimpleNamespace(option_label="A", option_text="1", is_correct=True)])

    qm = GeminiQuotaManager(state_path=tmp_path / "q.json", daily_budget=0, batch_budget=0)
    cache = GeminiResponseCache(cache_path=tmp_path / "c.json")
    agent = DocumentIntelligenceAgent(
        s3_client=FakeS3(), diagram_agent=FakeDiagramAgent(), critic_agent=FakeCritic(),
        quota_manager=qm, response_cache=cache,
    )
    pkg = agent.process_document(FakeDB(), raw_file_id=raw_id, dry_run=True)
    assert any("PAUSED_QUOTA_EXHAUSTED" in e for e in pkg.errors)
    assert len(pkg.questions) == 0


def _worker_consume(state_path_str: str, budget: int) -> int:
    from app.ingestion.quota_manager import GeminiQuotaManager, QuotaBudgetExceededError

    qm = GeminiQuotaManager(state_path=state_path_str, daily_budget=budget, batch_budget=budget)
    consumed = 0
    for _ in range(3):
        try:
            qm.check_and_consume(1, dry_run=False)
            consumed += 1
        except QuotaBudgetExceededError:
            break
    return consumed


def test_cross_process_quota_concurrency(tmp_path):
    from concurrent.futures import ProcessPoolExecutor
    import json

    state_file = tmp_path / "shared_quota.json"
    budget = 3
    with ProcessPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_worker_consume, [str(state_file)] * 4, [budget] * 4))

    assert sum(results) == budget
    data = json.loads(state_file.read_text(encoding="utf-8"))
    assert data["daily_used"] == budget


def test_reopen_skipped_critic_stage_when_info_available(tmp_path):
    from app.ingestion.quota_manager import GeminiQuotaManager, GeminiResponseCache

    raw_id = uuid.uuid4()
    src_id = uuid.uuid4()
    qid = uuid.uuid4()
    pdf_bytes = _make_pdf_bytes()

    class FakeS3:
        def __init__(self):
            self.client = SimpleNamespace(
                get_object=lambda **_kw: {"Body": SimpleNamespace(read=lambda: pdf_bytes)}
            )

    class FakeDiagramAgent:
        def process_page(self, _db, **_kwargs):
            return DiagramAgentBatchSummary(dry_run=True, pages_inspected=1)

    critic_calls = []

    class FakeCritic:
        def _deterministic_pre_check(self, _q):
            return False, "", []

        def verify_question(self, q):
            critic_calls.append(q["question_id"])
            return SimpleNamespace(
                verification_status="verified",
                independent_answer="A",
                extracted_answer="A",
                confidence_score=0.95,
            )

    class FakeDB:
        def execute(self, stmt, _params=None):
            sql = str(stmt)
            if "archive_storage.stored_files" in sql:
                return SimpleNamespace(
                    fetchone=lambda: SimpleNamespace(
                        file_id=raw_id, primary_source_id=src_id, s3_bucket="b", s3_key="k.pdf", sha256_checksum="a" * 64
                    )
                )
            if "FROM exam_data.questions" in sql:
                return SimpleNamespace(
                    fetchall=lambda: [
                        SimpleNamespace(
                            question_id=qid,
                            question_type="mcq_single",
                            stem_markdown="Plain text question",
                            format_data={"critic_verification": {"skipped_reason": "missing_info"}},
                            validation_status="unverified",
                            source_page_number=1,
                            subject="Physics",
                        )
                    ]
                )
            return SimpleNamespace(
                fetchall=lambda: [
                    SimpleNamespace(option_label="A", option_text="1", is_correct=True),
                    SimpleNamespace(option_label="B", option_text="2", is_correct=False),
                ]
            )

    qm = GeminiQuotaManager(state_path=tmp_path / "q.json", daily_budget=5, batch_budget=5)
    cache = GeminiResponseCache(cache_path=tmp_path / "c.json")
    agent = DocumentIntelligenceAgent(
        s3_client=FakeS3(), diagram_agent=FakeDiagramAgent(), critic_agent=FakeCritic(),
        quota_manager=qm, response_cache=cache,
    )
    pkg = agent.process_document(FakeDB(), raw_file_id=raw_id, dry_run=True)
    assert critic_calls == [str(qid)]
    assert pkg.questions[0].stage_status.critic_done is True
