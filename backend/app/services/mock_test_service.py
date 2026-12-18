"""MVP Mock Test Engine with strict eligibility gating, temporary sessions, and grading."""

from __future__ import annotations

from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import math
import threading
from typing import Any
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.exam_data import (
    AnswerKey,
    AnswerKeyEntry,
    Chapter,
    PaperQuestion,
    PaperSection,
    Question,
    QuestionExplanation,
    QuestionOption,
    SharedContext,
    Subject,
)
from app.schemas.mock_test import (
    ChapterAvailabilityItem,
    MockTestAvailabilityResponse,
    MockTestGenerateBlueprintRequest,
    MockTestGenerateRequest,
    MockTestOptionPublic,
    MockTestQuestionPublic,
    MockTestResultResponse,
    MockTestSectionPublic,
    MockTestSessionResponse,
    MockTestSharedContextPublic,
    MockTestSubmitRequest,
    QuestionResultFeedback,
    SectionResultFeedback,
    SubjectAvailabilityItem,
)
from app.services.blueprint_service import (
    AUTHENTIC_BLUEPRINTS,
    ExamBlueprint,
    get_blueprint,
    make_chapter_diagnostic_blueprint,
    make_jee_subject_blueprint,
)

SUPPORTED_MCQ_TYPES = {
    "mcq_single",
    "mcq_multiple",
    "assertion_reason",
    "match_following",
    "multi_statement",
}
SUPPORTED_MOCK_TEST_TYPES = SUPPORTED_MCQ_TYPES | {"numerical"}
ELIGIBLE_VALIDATION_STATUSES = {"verified", "human_reviewed"}
NUMERICAL_EXACT_TOLERANCE = 1e-4


@dataclass(frozen=True)
class ValidatedAnswerSpec:
    """Server-only validated answer key extracted from verified DB records."""

    kind: str  # "mcq" | "numerical"
    correct_labels: tuple[str, ...] = ()
    exact_value: float | None = None
    min_value: float | None = None
    max_value: float | None = None
    display_answer: str = ""


@dataclass(frozen=True)
class StoredTestQuestion:
    """Immutable snapshot of an eligible test item stored server-side during a session."""

    question_id: uuid.UUID
    question_number: int
    question_type: str
    subject: str
    chapter: str | None
    stem_markdown: str
    has_latex: bool
    format_data: dict[str, Any]
    shared_context: MockTestSharedContextPublic | None
    positive_marks: float
    negative_marks: float
    options: tuple[MockTestOptionPublic, ...]
    answer_spec: ValidatedAnswerSpec
    explanation_markdown: str | None
    explanation_provenance: str | None
    section_id: str | None = None
    section_name: str | None = None


@dataclass
class MockTestSessionState:
    """Temporary in-memory mock test session and immutable submission result."""

    test_id: uuid.UUID
    subject: str
    chapter: str | None
    requested_question_count: int
    duration_seconds: int
    started_at: datetime
    notice: str | None
    questions: tuple[StoredTestQuestion, ...]
    blueprint_id: str | None = None
    blueprint_name: str | None = None
    coverage_warning: str | None = None
    sections: tuple[MockTestSectionPublic, ...] = ()
    owner_student_id: str | None = None
    submitted_at: datetime | None = None
    result: MockTestResultResponse | None = None


class MockTestError(Exception):
    """Domain error mapped cleanly to HTTP responses by the API router."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def _format_num(val: float) -> str:
    return str(int(val)) if float(val).is_integer() else f"{val:g}"


def _resolve_marks(
    pq: PaperQuestion | None,
    section: PaperSection | None,
    question_type: str,
) -> tuple[float, float]:
    if pq is not None and pq.positive_marks_override is not None:
        pos = float(pq.positive_marks_override)
    elif section is not None and section.positive_marks is not None:
        pos = float(section.positive_marks)
    else:
        pos = 4.0

    if pq is not None and pq.negative_marks_override is not None:
        neg = float(pq.negative_marks_override)
    elif section is not None and section.negative_marks is not None:
        neg = float(section.negative_marks)
    else:
        neg = 0.0 if question_type == "numerical" else 1.0

    return pos, max(0.0, neg)


def _extract_validated_answer(
    q: Question,
    options: list[QuestionOption],
    ak_entry: AnswerKeyEntry | None,
) -> tuple[ValidatedAnswerSpec | None, str | None]:
    """Extract a validated answer specification or return a rejection reason."""
    q_type = (q.question_type or "").strip().lower()
    if q_type not in SUPPORTED_MOCK_TEST_TYPES:
        return None, f"unsupported_question_type:{q_type or 'unknown'}"

    payload = q.answer_payload if isinstance(q.answer_payload, dict) else {}
    if payload.get("is_dropped") or (ak_entry is not None and ak_entry.is_dropped):
        return None, "dropped_question"

    if q_type in SUPPORTED_MCQ_TYPES:
        if len(options) < 2:
            return None, "incomplete_options"
        labels_seen: set[str] = set()
        for opt in options:
            lbl = (opt.option_label or "").strip().upper()
            txt = (opt.option_text or "").strip()
            if not lbl or not txt or lbl in labels_seen:
                return None, "incomplete_or_duplicate_options"
            labels_seen.add(lbl)

        # Precedence: canonical AnswerKeyEntry -> QuestionOption.is_correct -> answer_payload
        raw_labels: list[str] = []
        if ak_entry is not None and ak_entry.correct_option_labels:
            raw_labels = [
                str(x).strip().upper() for x in ak_entry.correct_option_labels if str(x).strip()
            ]
        elif any(opt.is_correct for opt in options):
            raw_labels = [
                opt.option_label.strip().upper() for opt in options if opt.is_correct
            ]
        elif isinstance(payload.get("correct_option_labels"), list):
            raw_labels = [
                str(x).strip().upper()
                for x in payload["correct_option_labels"]
                if str(x).strip()
            ]

        unique_labels = tuple(dict.fromkeys(raw_labels))
        if not unique_labels:
            return None, "missing_validated_answer"
        if any(lbl not in labels_seen for lbl in unique_labels):
            return None, "answer_label_not_in_options"
        if q_type != "mcq_multiple" and len(unique_labels) != 1:
            return None, "ambiguous_single_choice_answer"

        return (
            ValidatedAnswerSpec(
                kind="mcq",
                correct_labels=unique_labels,
                display_answer=", ".join(unique_labels),
            ),
            None,
        )

    # Numerical type validation
    num_obj = None
    if ak_entry is not None and isinstance(ak_entry.numerical_answer, dict):
        num_obj = ak_entry.numerical_answer
    elif isinstance(payload.get("numerical"), dict):
        num_obj = payload["numerical"]

    if not isinstance(num_obj, dict):
        return None, "missing_validated_answer"

    raw_exact = num_obj.get("exact_value")
    raw_min = num_obj.get("min_value")
    raw_max = num_obj.get("max_value")

    try:
        exact_val = float(raw_exact) if raw_exact is not None else None
        min_val = float(raw_min) if raw_min is not None else None
        max_val = float(raw_max) if raw_max is not None else None
    except (TypeError, ValueError):
        return None, "invalid_numerical_answer"

    if min_val is not None and max_val is not None:
        if min_val > max_val or not (math.isfinite(min_val) and math.isfinite(max_val)):
            return None, "invalid_numerical_range"
        disp = (
            _format_num(min_val)
            if math.isclose(min_val, max_val, abs_tol=1e-9)
            else f"{_format_num(min_val)} to {_format_num(max_val)}"
        )
        return (
            ValidatedAnswerSpec(
                kind="numerical",
                exact_value=exact_val if exact_val is not None else min_val,
                min_value=min_val,
                max_value=max_val,
                display_answer=disp,
            ),
            None,
        )

    if exact_val is not None and math.isfinite(exact_val):
        return (
            ValidatedAnswerSpec(
                kind="numerical",
                exact_value=exact_val,
                display_answer=_format_num(exact_val),
            ),
            None,
        )

    return None, "missing_validated_answer"


def check_question_eligibility(
    q: Question,
    options: list[QuestionOption],
    ak_entry: AnswerKeyEntry | None,
) -> tuple[ValidatedAnswerSpec | None, str | None]:
    """Strictly verify whether a DB question is safe for automated Mock Test grading."""
    if not (q.stem_markdown and q.stem_markdown.strip()):
        return None, "incomplete_stem"

    status = (q.validation_status or "").strip().lower()
    if status not in ELIGIBLE_VALIDATION_STATUSES:
        return None, "unverified_or_review_status"

    # Reject unresolved Critic/review blocks unless human-reviewed cleared it
    if status != "human_reviewed":
        for issue in q.validation_issues or []:
            if isinstance(issue, dict) and isinstance(issue.get("critic_verification"), dict):
                cv = issue["critic_verification"]
                if cv.get("requires_human_review") is True or (
                    cv.get("verification_status") not in (None, "verified")
                ):
                    return None, "unresolved_critic_review"

    return _extract_validated_answer(q, options, ak_entry)


def evaluate_response(
    spec: ValidatedAnswerSpec,
    pos_marks: float,
    neg_marks: float,
    resp_labels: list[str] | None,
    resp_num: float | None,
) -> tuple[str, str | None, float]:
    """Grade one student response against a validated answer specification."""
    if spec.kind == "mcq":
        cleaned = tuple(
            dict.fromkeys(str(lbl).strip().upper() for lbl in (resp_labels or []) if str(lbl).strip())
        )
        if not cleaned:
            return "unanswered", None, 0.0
        display_resp = ", ".join(cleaned)
        if set(cleaned) == set(spec.correct_labels):
            return "correct", display_resp, pos_marks
        return "incorrect", display_resp, -neg_marks

    # Numerical evaluation
    if resp_num is None or not math.isfinite(resp_num):
        return "unanswered", None, 0.0

    display_resp = _format_num(resp_num)
    if spec.min_value is not None and spec.max_value is not None:
        is_right = (spec.min_value - 1e-9) <= resp_num <= (spec.max_value + 1e-9)
    elif spec.exact_value is not None:
        is_right = abs(resp_num - spec.exact_value) <= NUMERICAL_EXACT_TOLERANCE
    else:
        is_right = False

    if is_right:
        return "correct", display_resp, pos_marks
    return "incorrect", display_resp, -neg_marks


DEFAULT_SESSION_TTL_SECONDS = 24 * 60 * 60  # 24 hours
DEFAULT_MAX_SESSIONS = 500


class InMemoryMockTestStore:
    """Thread-safe bounded in-memory session store with 24-hour TTL for active sessions."""

    def __init__(
        self,
        ttl_seconds: int = DEFAULT_SESSION_TTL_SECONDS,
        max_sessions: int = DEFAULT_MAX_SESSIONS,
    ) -> None:
        self._lock = threading.Lock()
        self.ttl_seconds = ttl_seconds
        self.max_sessions = max_sessions
        self._sessions: OrderedDict[uuid.UUID, MockTestSessionState] = OrderedDict()

    def _is_expired(self, state: MockTestSessionState, now: datetime) -> bool:
        """Active (unsubmitted) sessions expire after ttl_seconds."""
        if state.result is not None:
            return False
        started = state.started_at
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        return (now - started) >= timedelta(seconds=self.ttl_seconds)

    def _purge_expired_locked(self, now: datetime) -> None:
        expired_ids = [
            tid for tid, st in self._sessions.items() if self._is_expired(st, now)
        ]
        for tid in expired_ids:
            self._sessions.pop(tid, None)

    def _enforce_capacity_locked(self) -> None:
        while len(self._sessions) > self.max_sessions:
            # Prefer evicting the oldest active (unsubmitted) session first
            evict_id = next(
                (tid for tid, st in self._sessions.items() if st.result is None),
                None,
            )
            if evict_id is not None:
                self._sessions.pop(evict_id, None)
            else:
                self._sessions.popitem(last=False)

    def save(self, state: MockTestSessionState) -> None:
        now = datetime.now(timezone.utc)
        with self._lock:
            self._purge_expired_locked(now)
            self._sessions[state.test_id] = state
            self._sessions.move_to_end(state.test_id)
            self._enforce_capacity_locked()

    def get(self, test_id: uuid.UUID) -> MockTestSessionState | None:
        now = datetime.now(timezone.utc)
        with self._lock:
            self._purge_expired_locked(now)
            state = self._sessions.get(test_id)
            if state is None:
                return None
            if self._is_expired(state, now):
                self._sessions.pop(test_id, None)
                return None
            return state


@dataclass
class _LoadedQuestionRow:
    question: Question
    subject_name: str
    chapter_name: str | None
    options: list[QuestionOption]
    ak_entry: AnswerKeyEntry | None
    explanation: QuestionExplanation | None
    shared_context: SharedContext | None
    positive_marks: float
    negative_marks: float
    answer_spec: ValidatedAnswerSpec | None
    ineligible_reason: str | None


def _load_verified_assets_batch(
    db: Session,
    question_ids: list[uuid.UUID],
) -> dict[uuid.UUID, list[MockTestAssetPublic]]:
    """Batch-load presigned S3 URLs for verified QuestionAssets (avoids N+1 queries)."""
    if not question_ids:
        return {}
    try:
        from sqlalchemy import text
        from app.schemas.mock_test import MockTestAssetPublic
        from app.storage.s3 import get_s3_client

        rows = db.execute(
            text("""
                SELECT qa.question_id, qa.asset_id, qa.role, qa.display_order, sf.s3_bucket, sf.s3_key
                FROM exam_data.question_assets qa
                JOIN archive_storage.stored_files sf ON sf.file_id = qa.stored_file_id
                WHERE qa.question_id = ANY(:qids)
                  AND qa.verification_status = 'verified'
                ORDER BY qa.question_id, qa.display_order, qa.asset_id
            """),
            {"qids": question_ids},
        ).fetchall()
        if not rows:
            return {}
        s3 = get_s3_client()
        by_qid: dict[uuid.UUID, list[MockTestAssetPublic]] = {}
        for r in rows:
            url = s3.client.generate_presigned_url(
                "get_object",
                Params={"Bucket": r.s3_bucket, "Key": r.s3_key},
                ExpiresIn=3600,
            )
            by_qid.setdefault(r.question_id, []).append(
                MockTestAssetPublic(
                    asset_id=r.asset_id,
                    role=r.role,
                    url=url,
                    display_order=int(r.display_order or 1),
                )
            )
        return by_qid
    except Exception:
        return {}


class MockTestService:
    """Generates and grades mock tests strictly from verified, answer-keyed Supabase questions."""

    def __init__(self, store: InMemoryMockTestStore | None = None) -> None:
        self.store = store or InMemoryMockTestStore()

    def _load_evaluated_questions(
        self,
        session: Session,
        subject: str | None = None,
        chapter: str | None = None,
    ) -> list[_LoadedQuestionRow]:
        stmt = (
            select(Question, Subject.name, Chapter.name, SharedContext)
            .join(Subject, Subject.subject_id == Question.subject_id)
            .outerjoin(Chapter, Chapter.chapter_id == Question.chapter_id)
            .outerjoin(SharedContext, SharedContext.context_id == Question.context_id)
            .order_by(Question.created_at.asc(), Question.question_id.asc())
        )
        if subject:
            stmt = stmt.where(func.lower(Subject.name) == subject.strip().casefold())
        if chapter:
            stmt = stmt.where(func.lower(Chapter.name) == chapter.strip().casefold())

        q_rows = session.execute(stmt).all()
        if not q_rows:
            return []

        qids = [q.question_id for q, _, _, _ in q_rows]

        opts_by_qid: dict[uuid.UUID, list[QuestionOption]] = {qid: [] for qid in qids}
        for opt in (
            session.execute(
                select(QuestionOption)
                .where(QuestionOption.question_id.in_(qids))
                .order_by(QuestionOption.display_order.asc(), QuestionOption.option_label.asc())
            )
            .scalars()
            .all()
        ):
            opts_by_qid.setdefault(opt.question_id, []).append(opt)

        ak_by_qid: dict[uuid.UUID, AnswerKeyEntry] = {}
        for ak_entry, _canon in session.execute(
            select(AnswerKeyEntry, AnswerKey.is_canonical)
            .join(AnswerKey, AnswerKey.answer_key_id == AnswerKeyEntry.answer_key_id)
            .where(AnswerKeyEntry.question_id.in_(qids))
            .order_by(AnswerKey.is_canonical.desc(), AnswerKey.created_at.desc())
        ).all():
            ak_by_qid.setdefault(ak_entry.question_id, ak_entry)

        exp_by_qid: dict[uuid.UUID, QuestionExplanation] = {}
        for exp in (
            session.execute(
                select(QuestionExplanation)
                .where(QuestionExplanation.question_id.in_(qids))
                .order_by(QuestionExplanation.is_primary.desc(), QuestionExplanation.created_at.asc())
            )
            .scalars()
            .all()
        ):
            exp_by_qid.setdefault(exp.question_id, exp)

        pq_by_qid: dict[uuid.UUID, tuple[PaperQuestion, PaperSection | None]] = {}
        for pq, sec in session.execute(
            select(PaperQuestion, PaperSection)
            .outerjoin(PaperSection, PaperSection.section_id == PaperQuestion.section_id)
            .where(PaperQuestion.question_id.in_(qids))
        ).all():
            pq_by_qid.setdefault(pq.question_id, (pq, sec))

        results: list[_LoadedQuestionRow] = []
        for q, subj_name, chap_name, ctx in q_rows:
            opts = opts_by_qid.get(q.question_id, [])
            ak = ak_by_qid.get(q.question_id)
            exp = exp_by_qid.get(q.question_id)
            pq_sec = pq_by_qid.get(q.question_id)
            pos, neg = _resolve_marks(
                pq_sec[0] if pq_sec else None,
                pq_sec[1] if pq_sec else None,
                (q.question_type or "").strip().lower(),
            )
            spec, reason = check_question_eligibility(q, opts, ak)
            results.append(
                _LoadedQuestionRow(
                    question=q,
                    subject_name=subj_name,
                    chapter_name=chap_name,
                    options=opts,
                    ak_entry=ak,
                    explanation=exp,
                    shared_context=ctx,
                    positive_marks=pos,
                    negative_marks=neg,
                    answer_spec=spec,
                    ineligible_reason=reason,
                )
            )
        return results

    def get_availability(self, session: Session) -> MockTestAvailabilityResponse:
        """Inspect DB questions and report strictly verified, answer-keyed counts."""
        all_rows = self._load_evaluated_questions(session)
        db_subjects = session.execute(select(Subject.name).order_by(Subject.name.asc())).scalars().all()

        reason_counts: Counter[str] = Counter()
        subj_map: dict[str, dict[str, Any]] = {
            name: {"total": 0, "eligible": 0, "chapters": {}} for name in db_subjects
        }

        eligible_total = 0
        for row in all_rows:
            s_entry = subj_map.setdefault(
                row.subject_name, {"total": 0, "eligible": 0, "chapters": {}}
            )
            s_entry["total"] += 1
            chap_label = row.chapter_name or "Unassigned"
            c_entry = s_entry["chapters"].setdefault(chap_label, {"total": 0, "eligible": 0})
            c_entry["total"] += 1

            if row.answer_spec is not None:
                eligible_total += 1
                s_entry["eligible"] += 1
                c_entry["eligible"] += 1
            elif row.ineligible_reason:
                reason_counts[row.ineligible_reason] += 1

        subjects_out: list[SubjectAvailabilityItem] = []
        for s_name, s_data in subj_map.items():
            chaps = [
                ChapterAvailabilityItem(
                    chapter=c_name,
                    eligible_questions=c_vals["eligible"],
                    total_questions=c_vals["total"],
                )
                for c_name, c_vals in sorted(
                    s_data["chapters"].items(), key=lambda kv: (-kv[1]["eligible"], kv[0].casefold())
                )
            ]
            subjects_out.append(
                SubjectAvailabilityItem(
                    subject=s_name,
                    eligible_questions=s_data["eligible"],
                    total_questions=s_data["total"],
                    chapters=chaps,
                )
            )
        subjects_out.sort(key=lambda s: (-s.eligible_questions, -s.total_questions, s.subject.casefold()))

        total_in_db = len(all_rows)
        ineligible_total = total_in_db - eligible_total
        if total_in_db == 0:
            msg = "No questions found in database."
        elif eligible_total == 0:
            msg = (
                f"No verified questions with validated answer keys are currently eligible for mock tests "
                f"({ineligible_total} unverified or unkeyed question(s) safely excluded)."
            )
        else:
            msg = (
                f"{eligible_total} verified, answer-keyed question(s) ready for mock tests "
                f"({ineligible_total} ineligible question(s) excluded)."
            )

        return MockTestAvailabilityResponse(
            total_questions_in_db=total_in_db,
            eligible_questions=eligible_total,
            ineligible_questions=ineligible_total,
            ineligibility_reasons=dict(reason_counts),
            subjects=subjects_out,
            message=msg,
        )

    def generate_test(
        self, session: Session, req: MockTestGenerateRequest
    ) -> MockTestSessionResponse:
        """Create an in-memory mock test strictly using eligible verified questions."""
        rows = self._load_evaluated_questions(
            session, subject=req.subject, chapter=req.chapter
        )
        eligible = [r for r in rows if r.answer_spec is not None]
        if not eligible:
            scope = f"{req.subject}" + (f" / {req.chapter}" if req.chapter else "")
            if rows:
                raise MockTestError(
                    400,
                    f"No eligible verified questions found for {scope}: all {len(rows)} question(s) "
                    f"in scope lack verified status or validated answer keys and cannot be graded.",
                )
            raise MockTestError(
                400,
                f"No eligible verified questions found for {scope}.",
            )

        selected = eligible[: req.question_count]
        notice = None
        if len(selected) < req.question_count:
            notice = (
                f"Only {len(selected)} eligible question(s) available for the selected filter "
                f"(requested {req.question_count})."
            )

        stored_questions: list[StoredTestQuestion] = []
        for idx, row in enumerate(selected, start=1):
            q = row.question
            assert row.answer_spec is not None
            ctx_pub = (
                MockTestSharedContextPublic(
                    title=row.shared_context.title,
                    body_markdown=row.shared_context.body_markdown,
                    has_latex=row.shared_context.has_latex,
                )
                if row.shared_context is not None
                else None
            )
            public_opts = tuple(
                MockTestOptionPublic(
                    option_label=o.option_label.strip().upper(),
                    option_text=o.option_text.strip(),
                )
                for o in row.options
            )
            fmt = dict(q.format_data or {}) if isinstance(q.format_data, dict) else {}
            stored_questions.append(
                StoredTestQuestion(
                    question_id=q.question_id,
                    question_number=idx,
                    question_type=(q.question_type or "").strip().lower(),
                    subject=row.subject_name,
                    chapter=row.chapter_name,
                    stem_markdown=q.stem_markdown,
                    has_latex=q.has_latex,
                    format_data=fmt,
                    shared_context=ctx_pub,
                    positive_marks=row.positive_marks,
                    negative_marks=row.negative_marks,
                    options=public_opts,
                    answer_spec=row.answer_spec,
                    explanation_markdown=(
                        row.explanation.solution_markdown if row.explanation else None
                    ),
                    explanation_provenance=(
                        row.explanation.provenance if row.explanation else None
                    ),
                )
            )

        dur_minutes = (
            req.duration_minutes
            if req.duration_minutes is not None
            else max(5, len(stored_questions) * 2)
        )
        state = MockTestSessionState(
            test_id=uuid.uuid4(),
            subject=selected[0].subject_name,
            chapter=req.chapter,
            requested_question_count=req.question_count,
            duration_seconds=dur_minutes * 60,
            started_at=datetime.now(timezone.utc),
            notice=notice,
            questions=tuple(stored_questions),
        )
        self.store.save(state)
        return self._to_public_session(state, db=session)

    def generate_blueprint_test(
        self, session: Session, req: MockTestGenerateBlueprintRequest
    ) -> MockTestSessionResponse:
        """Create a full or section-level mock test strictly following an exam blueprint."""
        bp: ExamBlueprint | None = None
        if req.chapter:
            bp = make_chapter_diagnostic_blueprint(
                subject=req.subject or "Physics",
                chapter=req.chapter,
            )
        elif req.subject and req.subject.casefold() not in {"all", "all subjects"}:
            bp = make_jee_subject_blueprint(req.subject)
        elif req.blueprint_id in AUTHENTIC_BLUEPRINTS:
            bp = get_blueprint(req.blueprint_id)

        if bp is None:
            raise MockTestError(404, f"Blueprint '{req.blueprint_id}' not found.")

        # Load all eligible rows across needed subjects
        needed_subjects = {sec.subject for sec in bp.sections}
        all_eval_rows: list[_LoadedQuestionRow] = []
        for s in needed_subjects:
            all_eval_rows.extend(self._load_evaluated_questions(session, subject=s))

        eligible_pool = [r for r in all_eval_rows if r.answer_spec is not None]
        if not eligible_pool:
            raise MockTestError(
                400,
                f"Insufficient verified question pool: 0 verified questions found matching blueprint "
                f"'{bp.display_name}'. Unverified questions will NOT be silently substituted.",
            )

        stored_questions: list[StoredTestQuestion] = []
        picked_qids: set[uuid.UUID] = set()
        warnings: list[str] = []
        q_counter = 1

        for sec in bp.sections:
            sec_candidates = [
                r
                for r in eligible_pool
                if r.subject_name.casefold() == sec.subject.casefold()
                and r.question.question_id not in picked_qids
                and (
                    sec.chapter_filter is None
                    or (r.chapter_name and r.chapter_name.casefold() == sec.chapter_filter.casefold())
                )
                and (r.question.question_type or "").strip().lower() in sec.allowed_question_types
            ]

            # High-yield prioritization: prioritize chapters with highest representation
            chap_counts = Counter(r.chapter_name for r in eligible_pool if r.chapter_name)
            sec_candidates.sort(key=lambda r: chap_counts.get(r.chapter_name, 0), reverse=True)

            sec_selected = sec_candidates[: sec.question_count]
            if len(sec_selected) < sec.question_count:
                warnings.append(
                    f"Section '{sec.section_name}': requested {sec.question_count} questions, "
                    f"but only {len(sec_selected)} verified question(s) available in pool."
                )

            for row in sec_selected:
                picked_qids.add(row.question.question_id)
                q = row.question
                assert row.answer_spec is not None
                ctx_pub = (
                    MockTestSharedContextPublic(
                        title=row.shared_context.title,
                        body_markdown=row.shared_context.body_markdown,
                        has_latex=row.shared_context.has_latex,
                    )
                    if row.shared_context is not None
                    else None
                )
                public_opts = tuple(
                    MockTestOptionPublic(
                        option_label=o.option_label.strip().upper(),
                        option_text=o.option_text.strip(),
                    )
                    for o in row.options
                )
                fmt = dict(q.format_data or {}) if isinstance(q.format_data, dict) else {}
                stored_questions.append(
                    StoredTestQuestion(
                        question_id=q.question_id,
                        question_number=q_counter,
                        question_type=(q.question_type or "").strip().lower(),
                        subject=row.subject_name,
                        chapter=row.chapter_name,
                        stem_markdown=q.stem_markdown,
                        has_latex=q.has_latex,
                        format_data=fmt,
                        shared_context=ctx_pub,
                        positive_marks=sec.positive_marks,
                        negative_marks=sec.negative_marks,
                        options=public_opts,
                        answer_spec=row.answer_spec,
                        explanation_markdown=(
                            row.explanation.solution_markdown if row.explanation else None
                        ),
                        explanation_provenance=(
                            row.explanation.provenance if row.explanation else None
                        ),
                        section_id=sec.section_id,
                        section_name=sec.section_name,
                    )
                )
                q_counter += 1

        if not stored_questions:
            raise MockTestError(
                400,
                f"Insufficient verified question pool: 0 verified questions found matching blueprint "
                f"'{bp.display_name}'. Unverified questions will NOT be silently substituted.",
            )

        coverage_warning = None
        if warnings:
            coverage_warning = (
                f"Insufficient verified question pool for full blueprint: requested {bp.total_questions} "
                f"questions across {len(bp.sections)} sections, but only {len(stored_questions)} verified "
                f"questions currently available. Unverified questions were NOT substituted. "
                + " ".join(warnings)
            )

        sec_public = tuple(
            MockTestSectionPublic(
                section_id=s.section_id,
                section_name=s.section_name,
                subject=s.subject,
                question_count=s.question_count,
                positive_marks=s.positive_marks,
                negative_marks=s.negative_marks,
                is_compulsory=s.is_compulsory,
                attempt_limit=s.attempt_limit,
            )
            for s in bp.sections
        )

        state = MockTestSessionState(
            test_id=uuid.uuid4(),
            subject=bp.sections[0].subject if len(bp.sections) == 1 else "All Subjects",
            chapter=req.chapter,
            requested_question_count=bp.total_questions,
            duration_seconds=bp.duration_minutes * 60,
            started_at=datetime.now(timezone.utc),
            notice=coverage_warning,
            questions=tuple(stored_questions),
            blueprint_id=bp.blueprint_id,
            blueprint_name=bp.display_name,
            coverage_warning=coverage_warning,
            sections=sec_public,
        )
        self.store.save(state)
        return self._to_public_session(state, db=session)

    def get_test(self, test_id: uuid.UUID, db: Session | None = None) -> MockTestSessionResponse:
        """Return test questions with answers strictly stripped."""
        state = self.store.get(test_id)
        if state is None:
            raise MockTestError(404, f"Mock test '{test_id}' not found.")
        return self._to_public_session(state, db=db)

    def submit_test(
        self,
        test_id: uuid.UUID,
        payload: MockTestSubmitRequest,
        session: Session | None = None,
        authenticated_student_id: str | None = None,
    ) -> MockTestResultResponse:
        """Evaluate student responses idempotently; repeat submissions return frozen first result."""
        state = self.store.get(test_id)
        if state is None:
            raise MockTestError(404, f"Mock test '{test_id}' not found.")

        if authenticated_student_id:
            if payload.student_id and payload.student_id.strip() != authenticated_student_id:
                raise MockTestError(
                    403,
                    "Forbidden: Cannot submit mock test on behalf of another student.",
                )
            if state.owner_student_id is not None and state.owner_student_id != authenticated_student_id:
                raise MockTestError(
                    403,
                    "Forbidden: Cannot access or overwrite another student's mock test.",
                )

        if state.result is not None:
            return state.result.model_copy(update={"already_submitted": True})

        resp_map = {r.question_id: r for r in payload.responses}
        correct_count = 0
        incorrect_count = 0
        unanswered_count = 0
        total_score = 0.0
        max_score = 0.0
        feedback_items: list[QuestionResultFeedback] = []

        for q in state.questions:
            max_score += q.positive_marks
            ans_input = resp_map.get(q.question_id)
            status, student_disp, awarded = evaluate_response(
                spec=q.answer_spec,
                pos_marks=q.positive_marks,
                neg_marks=q.negative_marks,
                resp_labels=ans_input.selected_options if ans_input else None,
                resp_num=ans_input.numerical_answer if ans_input else None,
            )
            if status == "correct":
                correct_count += 1
            elif status == "incorrect":
                incorrect_count += 1
            else:
                unanswered_count += 1

            total_score += awarded
            feedback_items.append(
                QuestionResultFeedback(
                    question_id=q.question_id,
                    question_number=q.question_number,
                    question_type=q.question_type,
                    subject=q.subject,
                    chapter=q.chapter,
                    section_id=q.section_id,
                    stem_markdown=q.stem_markdown,
                    options=list(q.options),
                    status=status,  # type: ignore[arg-type]
                    student_response=student_disp,
                    correct_answer=q.answer_spec.display_answer,
                    positive_marks=q.positive_marks,
                    negative_marks=q.negative_marks,
                    marks_awarded=round(awarded, 2),
                    explanation_markdown=q.explanation_markdown,
                    explanation_provenance=q.explanation_provenance,
                )
            )

        attempted = correct_count + incorrect_count
        accuracy = round((correct_count / attempted) * 100.0, 1) if attempted > 0 else 0.0

        # Section-wise aggregation
        sec_buckets: dict[str, dict[str, Any]] = {}
        for q, fb in zip(state.questions, feedback_items):
            sec_id = q.section_id or "default_section"
            sec_name = q.section_name or f"{q.subject} Section"
            if sec_id not in sec_buckets:
                sec_buckets[sec_id] = {
                    "section_id": sec_id,
                    "section_name": sec_name,
                    "subject": q.subject,
                    "total_questions": 0,
                    "attempted_count": 0,
                    "correct_count": 0,
                    "incorrect_count": 0,
                    "score": 0.0,
                    "max_score": 0.0,
                }
            sb = sec_buckets[sec_id]
            sb["total_questions"] += 1
            sb["max_score"] += q.positive_marks
            sb["score"] += fb.marks_awarded
            if fb.status == "correct":
                sb["correct_count"] += 1
                sb["attempted_count"] += 1
            elif fb.status == "incorrect":
                sb["incorrect_count"] += 1
                sb["attempted_count"] += 1

        sec_feedbacks: list[SectionResultFeedback] = []
        for sb in sec_buckets.values():
            s_att = sb["attempted_count"]
            s_acc = round((sb["correct_count"] / s_att) * 100.0, 1) if s_att > 0 else 0.0
            sec_feedbacks.append(
                SectionResultFeedback(
                    section_id=sb["section_id"],
                    section_name=sb["section_name"],
                    subject=sb["subject"],
                    total_questions=sb["total_questions"],
                    attempted_count=sb["attempted_count"],
                    correct_count=sb["correct_count"],
                    incorrect_count=sb["incorrect_count"],
                    score=round(sb["score"], 2),
                    max_score=round(sb["max_score"], 2),
                    accuracy_percent=s_acc,
                )
            )

        now_utc = datetime.now(timezone.utc)
        result = MockTestResultResponse(
            test_id=state.test_id,
            subject=state.subject,
            chapter=state.chapter,
            blueprint_id=state.blueprint_id,
            submitted_at=now_utc,
            already_submitted=False,
            total_questions=len(state.questions),
            attempted_count=attempted,
            correct_count=correct_count,
            incorrect_count=incorrect_count,
            unanswered_count=unanswered_count,
            score=round(total_score, 2),
            max_score=round(max_score, 2),
            accuracy_percent=accuracy,
            section_feedback=sec_feedbacks,
            question_feedback=feedback_items,
        )
        if authenticated_student_id and state.owner_student_id is None:
            state.owner_student_id = authenticated_student_id
        state.submitted_at = now_utc
        state.result = result
        self.store.save(state)

        # Record student telemetry and longitudinal memory using verified student identity
        effective_student_id = authenticated_student_id or payload.student_id
        if effective_student_id and session is not None:
            try:
                from app.services.telemetry_service import TelemetryService
                eval_telemetry = []
                for q, fb in zip(state.questions, feedback_items):
                    ans_in = resp_map.get(q.question_id)
                    eval_telemetry.append(
                        {
                            "question_id": q.question_id,
                            "question_type": q.question_type,
                            "subject": q.subject,
                            "chapter": q.chapter,
                            "concept_name": q.chapter or q.subject,
                            "stem_markdown": q.stem_markdown,
                            "is_correct": fb.status == "correct",
                            "is_skipped": fb.status == "unanswered",
                            "student_response": fb.student_response,
                            "correct_answer": fb.correct_answer,
                            "time_spent_seconds": ans_in.time_spent_seconds if ans_in else 0.0,
                            "first_selected_answer": ans_in.first_selected_answer if ans_in else None,
                            "final_submitted_answer": fb.student_response,
                            "answer_change_count": ans_in.answer_change_count if ans_in else 0,
                            "marked_for_review": ans_in.marked_for_review if ans_in else False,
                            "answered_after_review": ans_in.answered_after_review if ans_in else False,
                            "opened_at": ans_in.opened_at if ans_in else None,
                            "first_answered_at": ans_in.first_answered_at if ans_in else None,
                            "last_changed_at": ans_in.last_changed_at if ans_in else None,
                            "positive_marks": q.positive_marks,
                            "negative_marks": q.negative_marks,
                            "marks_awarded": fb.marks_awarded,
                        }
                    )
                with session.begin_nested():
                    session.execute(
                        text("""
                            CREATE TABLE IF NOT EXISTS exam_data.mock_test_results (
                                test_id UUID PRIMARY KEY,
                                student_id TEXT NOT NULL,
                                result_payload JSONB NOT NULL,
                                submitted_at TIMESTAMPTZ NOT NULL DEFAULT now()
                            )
                        """)
                    )
                    session.execute(
                        text("""
                            INSERT INTO exam_data.mock_test_results (test_id, student_id, result_payload, submitted_at)
                            VALUES (:tid, :sid, CAST(:payload AS jsonb), :sub_at)
                            ON CONFLICT (test_id) DO NOTHING
                        """),
                        {
                            "tid": state.test_id,
                            "sid": effective_student_id,
                            "payload": result.model_dump_json(),
                            "sub_at": now_utc,
                        },
                    )
                    TelemetryService().record_test_submission(
                        db=session,
                        student_id=effective_student_id,
                        test_id=state.test_id,
                        subject=state.subject,
                        chapter=state.chapter,
                        blueprint_id=state.blueprint_id,
                        started_at=payload.started_at or state.started_at,
                        submitted_at=now_utc,
                        total_duration_seconds=payload.total_duration_seconds or state.duration_seconds,
                        time_limit_seconds=state.duration_seconds,
                        evaluated_questions=eval_telemetry,
                    )
            except Exception:
                pass

        return result

    def get_results(
        self,
        test_id: uuid.UUID,
        *,
        db: Session | None = None,
        student_id: str | None = None,
    ) -> MockTestResultResponse:
        """Return evaluated results strictly only after the test has been submitted, enforcing ownership."""
        state = self.store.get(test_id)
        if state is not None:
            if state.result is None:
                raise MockTestError(
                    409,
                    "Mock test has not been submitted yet. Correct answers are hidden until submission.",
                )
            if student_id is not None and getattr(state, "student_id", None) is not None and str(state.student_id) != str(student_id):
                raise MockTestError(403, "You do not have permission to view these results.")
            return state.result

        if db is not None:
            try:
                row = db.execute(
                    text("SELECT student_id, result_payload FROM exam_data.mock_test_results WHERE test_id = :tid"),
                    {"tid": test_id},
                ).fetchone()
                if row is not None:
                    if student_id is not None and str(row.student_id) != str(student_id):
                        raise MockTestError(403, "You do not have permission to view these results.")
                    return MockTestResultResponse.model_validate(row.result_payload)
            except MockTestError:
                raise
            except Exception:
                pass

        raise MockTestError(404, f"Mock test '{test_id}' not found.")

    def _to_public_session(
        self,
        state: MockTestSessionState,
        db: Session | None = None,
    ) -> MockTestSessionResponse:
        assets_by_qid = (
            _load_verified_assets_batch(db, [q.question_id for q in state.questions])
            if db is not None
            else {}
        )
        return MockTestSessionResponse(
            test_id=state.test_id,
            subject=state.subject,
            chapter=state.chapter,
            blueprint_id=state.blueprint_id,
            blueprint_name=state.blueprint_name,
            coverage_warning=state.coverage_warning,
            requested_question_count=state.requested_question_count,
            question_count=len(state.questions),
            duration_seconds=state.duration_seconds,
            started_at=state.started_at,
            submitted=state.result is not None,
            notice=state.notice,
            sections=list(state.sections),
            questions=[
                MockTestQuestionPublic(
                    question_id=q.question_id,
                    question_number=q.question_number,
                    question_type=q.question_type,
                    subject=q.subject,
                    chapter=q.chapter,
                    section_id=q.section_id,
                    section_name=q.section_name,
                    stem_markdown=q.stem_markdown,
                    has_latex=q.has_latex,
                    format_data=q.format_data,
                    shared_context=q.shared_context,
                    positive_marks=q.positive_marks,
                    negative_marks=q.negative_marks,
                    options=list(q.options),
                    assets=assets_by_qid.get(q.question_id, []),
                )
                for q in state.questions
            ],
        )
