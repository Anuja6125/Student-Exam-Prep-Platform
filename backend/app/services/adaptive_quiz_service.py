"""Adaptive Quiz Generation Service for SEPP Phase 2.

Selects targeted questions based on student performance profiles and Knowledge Graph
prerequisite dependencies:
1. Targeted Weak Concept Quizzes: Focuses on concepts where student accuracy is low.
2. Prerequisite Remediation Mode: Traverses the Knowledge Graph DAG to surface
   foundational concepts required to resolve student learning blockers.
3. Clean Integration Interface: Operates deterministically without inventing fake telemetry.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.exam_data import Chapter, MicroConcept, Question, QuestionMicroConcept, Subject
from app.schemas.mock_test import (
    MockTestOptionPublic,
    MockTestQuestionPublic,
    MockTestSessionResponse,
    MockTestSharedContextPublic,
)
from app.services.knowledge_graph_service import KnowledgeGraphService
from app.services.mock_test_service import (
    MockTestError,
    MockTestService,
    MockTestSessionState,
    StoredTestQuestion,
)


@dataclass
class StudentPerformanceTarget:
    """Targeted learning parameters provided by student or analytics interface."""

    student_id: str | None = None
    subject: str = "Physics"
    weak_concept_names: list[str] = field(default_factory=list)
    weak_chapter_names: list[str] = field(default_factory=list)
    remediation_mode: bool = False
    target_difficulty: str = "medium"  # "easy", "medium", "hard"
    question_count: int = 5


@dataclass
class AdaptiveQuizPlan:
    """Structured question selection plan produced by the adaptive engine."""

    subject: str
    target_concepts: list[str]
    is_remediation: bool
    prerequisite_bridges_used: list[str]
    selected_question_ids: list[uuid.UUID]
    rationale: str


class AdaptiveQuizService:
    """Engine orchestrating targeted quizzes via Knowledge Graph prerequisite resolution."""

    def __init__(
        self,
        mock_service: MockTestService | None = None,
        graph_service: KnowledgeGraphService | None = None,
    ) -> None:
        self.mock_service = mock_service or MockTestService()
        self.graph_service = graph_service or KnowledgeGraphService()

    def generate_adaptive_plan(
        self,
        session: Session,
        target: StudentPerformanceTarget,
    ) -> AdaptiveQuizPlan:
        """Derive an adaptive question selection plan based on student needs and Knowledge Graph."""
        target_concepts = list(target.weak_concept_names)
        remediation_bridges: list[str] = []

        # If remediation mode is active, traverse Knowledge Graph DAG for foundational prerequisites
        if target.remediation_mode and target.weak_concept_names:
            for c_name in target.weak_concept_names:
                prereq_res = self.graph_service.get_concept_prerequisites(session, c_name)
                if prereq_res.status == "success":
                    for p in prereq_res.direct_prerequisites:
                        if p.name not in target_concepts:
                            target_concepts.append(p.name)
                            remediation_bridges.append(f"{p.name} (Prerequisite for {c_name})")

        # Load verified eligible questions in scope
        evaluated_rows = self.mock_service._load_evaluated_questions(
            session=session,
            subject=target.subject,
        )
        eligible_rows = [r for r in evaluated_rows if r.answer_spec is not None]

        if not eligible_rows:
            raise MockTestError(
                400,
                f"No eligible verified questions available in subject '{target.subject}' for adaptive testing.",
            )

        # Prioritize questions matching targeted concepts or chapters
        selected_qids: list[uuid.UUID] = []

        # 1. Match on targeted concepts
        if target_concepts:
            concept_qids = session.execute(
                select(QuestionMicroConcept.question_id)
                .join(MicroConcept, MicroConcept.micro_concept_id == QuestionMicroConcept.micro_concept_id)
                .where(MicroConcept.name.in_(target_concepts))
            ).scalars().all()
            concept_qid_set = set(concept_qids)

            for r in eligible_rows:
                if r.question.question_id in concept_qid_set:
                    if r.question.question_id not in selected_qids:
                        selected_qids.append(r.question.question_id)
                        if len(selected_qids) >= target.question_count:
                            break

        # 2. Match on weak chapters if needed
        if len(selected_qids) < target.question_count and target.weak_chapter_names:
            weak_chap_lower = {c.casefold() for c in target.weak_chapter_names}
            for r in eligible_rows:
                if r.chapter_name and r.chapter_name.casefold() in weak_chap_lower:
                    if r.question.question_id not in selected_qids:
                        selected_qids.append(r.question.question_id)
                        if len(selected_qids) >= target.question_count:
                            break

        # 3. Fill remaining with eligible questions in subject
        if len(selected_qids) < target.question_count:
            for r in eligible_rows:
                if r.question.question_id not in selected_qids:
                    selected_qids.append(r.question.question_id)
                    if len(selected_qids) >= target.question_count:
                        break

        rationale = (
            f"Adaptive plan created for '{target.subject}'. "
            f"Targeted {len(target_concepts)} concept(s) "
            + (f"including {len(remediation_bridges)} foundational prerequisite bridge(s). " if remediation_bridges else ". ")
            + f"Selected {len(selected_qids)} verified questions."
        )

        return AdaptiveQuizPlan(
            subject=target.subject,
            target_concepts=target_concepts,
            is_remediation=target.remediation_mode,
            prerequisite_bridges_used=remediation_bridges,
            selected_question_ids=selected_qids,
            rationale=rationale,
        )

    def create_quiz_session(
        self,
        session: Session,
        target: StudentPerformanceTarget,
        duration_minutes: int | None = None,
    ) -> tuple[MockTestSessionResponse, dict[str, Any]]:
        """Generate an adaptive plan and instantiate a live mock test session."""
        plan = self.generate_adaptive_plan(session, target)

        rows = self.mock_service._load_evaluated_questions(
            session=session,
            subject=target.subject,
        )
        row_map = {r.question.question_id: r for r in rows if r.answer_spec is not None}
        selected_rows = [row_map[qid] for qid in plan.selected_question_ids if qid in row_map]

        if not selected_rows:
            raise MockTestError(
                400,
                f"Insufficient verified question pool for adaptive quiz in '{target.subject}'. "
                f"Unverified questions will NOT be silently substituted.",
            )

        stored_questions: list[StoredTestQuestion] = []
        for idx, row in enumerate(selected_rows, start=1):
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
                    section_id="adaptive_quiz_section",
                    section_name=f"{target.subject} Adaptive Assessment",
                )
            )

        dur_mins = (
            duration_minutes
            if duration_minutes is not None
            else max(5, len(stored_questions) * 2)
        )

        test_state = MockTestSessionState(
            test_id=uuid.uuid4(),
            subject=target.subject,
            chapter=None,
            requested_question_count=target.question_count,
            duration_seconds=dur_mins * 60,
            started_at=datetime.now(timezone.utc),
            notice=plan.rationale,
            questions=tuple(stored_questions),
            blueprint_id="adaptive_quiz",
            blueprint_name="Adaptive Learning Quiz",
        )
        self.mock_service.store.save(test_state)

        plan_dict = {
            "subject": plan.subject,
            "target_concepts": plan.target_concepts,
            "is_remediation": plan.is_remediation,
            "prerequisite_bridges_used": plan.prerequisite_bridges_used,
            "rationale": plan.rationale,
            "selected_question_ids": [str(qid) for qid in plan.selected_question_ids],
        }
        return self.mock_service._to_public_session(test_state), plan_dict

