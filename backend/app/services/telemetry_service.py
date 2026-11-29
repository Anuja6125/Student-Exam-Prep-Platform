"""Student Telemetry, Observable Diagnostics & Longitudinal Memory Service for SEPP.

Implements:
1. Behavioral telemetry recording (time spent, option changes, review flags, timestamps).
2. Deterministic error classification and observable diagnostic inference.
3. Longitudinal concept mastery tracking with decay alerts.
4. Prerequisite traversal integration via KnowledgeGraphService.
5. Grounded remediation recommendations.
6. Idempotent submission processing and strict student isolation.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from typing import Any
import uuid

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.models.exam_data import Chapter, MicroConcept, Question, QuestionMicroConcept, Subject
from app.models.student_memory import (
    StudentConceptMastery,
    StudentProfile,
    StudentQuestionAttempt,
    StudentTestAttempt,
)
from app.schemas.student_memory import (
    ConceptMasteryItem,
    GuessworkDiagnostics,
    MasteryLevel,
    QuestionTelemetryDetail,
    RecommendationItem,
    RootCauseCategory,
    StudentDiagnosticsResponse,
    StudentProfileResponse,
    StudentRecommendationsResponse,
    TestAttemptSummary,
    TimePressureDiagnostics,
)
from app.services.error_classifier import DeterministicErrorClassifier
from app.services.knowledge_graph_service import KnowledgeGraphService

DECAY_THRESHOLD_DAYS = 14
RAPID_GUESSWORK_TIME_SECONDS = 12.0
TIME_PRESSURE_RATIO = 0.85  # Last 15% of test duration


class TelemetryService:
    """Service orchestrating behavioral telemetry, error diagnostics, and student memory."""

    def __init__(self, graph_service: KnowledgeGraphService | None = None) -> None:
        self.graph_service = graph_service or KnowledgeGraphService()

    @staticmethod
    def compute_submission_hash(
        student_id: str,
        test_id: uuid.UUID,
        responses: list[dict[str, Any]],
    ) -> str:
        """Generate a deterministic SHA-256 fingerprint for submission deduplication."""
        serialized = []
        for r in sorted(responses, key=lambda x: str(x.get("question_id", ""))):
            serialized.append(
                f"{r.get('question_id')}:{r.get('student_response')}:{r.get('time_spent_seconds', 0):.2f}"
            )
        raw_key = f"{student_id}:{test_id}:" + "|".join(serialized)
        return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()

    def record_test_submission(
        self,
        db: Session,
        *,
        student_id: str,
        test_id: uuid.UUID,
        subject: str,
        chapter: str | None = None,
        blueprint_id: str | None = None,
        started_at: datetime,
        submitted_at: datetime | None = None,
        total_duration_seconds: float | None = None,
        time_limit_seconds: float | None = None,
        evaluated_questions: list[dict[str, Any]],
    ) -> tuple[StudentTestAttempt, bool]:
        """Record a test attempt and update student memory idempotently.

        Returns (attempt, already_processed).
        """
        submit_time = submitted_at or datetime.now(timezone.utc)
        sub_hash = self.compute_submission_hash(student_id, test_id, evaluated_questions)

        # 1. Idempotency check: prevent duplicate counting of same submission
        existing_attempt = (
            db.execute(
                select(StudentTestAttempt).where(
                    StudentTestAttempt.test_id == test_id,
                    StudentTestAttempt.submission_hash == sub_hash,
                )
            )
            .scalars()
            .first()
        )
        if existing_attempt:
            return existing_attempt, True

        # 2. Ensure StudentProfile exists
        profile = (
            db.execute(
                select(StudentProfile).where(StudentProfile.student_id == student_id)
            )
            .scalars()
            .first()
        )
        if not profile:
            profile = StudentProfile(
                student_id=student_id,
                display_name=student_id,
                created_at=submit_time,
                updated_at=submit_time,
            )
            db.add(profile)
            db.flush()

        # 3. Process question telemetry
        total_questions = len(evaluated_questions)
        attempted_count = 0
        correct_count = 0
        incorrect_count = 0
        unanswered_count = 0
        total_score = 0.0
        max_score = 0.0
        total_time_spent = 0.0

        guesswork_count = 0
        tp_correct = 0
        tp_total = 0

        question_attempt_records: list[StudentQuestionAttempt] = []

        # Effective time limit calculation
        exam_limit = time_limit_seconds or (total_duration_seconds if total_duration_seconds and total_duration_seconds > 0 else None)
        tp_cutoff_start = (exam_limit * TIME_PRESSURE_RATIO) if exam_limit else None

        for idx, q_data in enumerate(evaluated_questions):
            q_id = q_data["question_id"]
            q_type = q_data.get("question_type", "mcq_single")
            stem = q_data.get("stem_markdown", "")
            student_resp = q_data.get("student_response")
            correct_ans = str(q_data.get("correct_answer", ""))
            time_spent = float(q_data.get("time_spent_seconds", 0.0))
            total_time_spent += time_spent

            is_correct = bool(q_data.get("is_correct", False))
            is_skipped = bool(q_data.get("is_skipped", not bool(student_resp)))
            marked_review = bool(q_data.get("marked_for_review", False))
            answered_after_review = bool(q_data.get("answered_after_review", False))
            change_count = int(q_data.get("answer_change_count", 0))

            pos_marks = float(q_data.get("positive_marks", 4.0))
            neg_marks = float(q_data.get("negative_marks", 0.0))
            marks_awarded = float(q_data.get("marks_awarded", pos_marks if is_correct else (-neg_marks if not is_skipped else 0.0)))

            total_score += marks_awarded
            max_score += pos_marks

            if is_skipped:
                unanswered_count += 1
            else:
                attempted_count += 1
                if is_correct:
                    correct_count += 1
                else:
                    incorrect_count += 1

            # Determine time pressure for this question
            opened_at = q_data.get("opened_at")
            is_under_tp = bool(q_data.get("is_under_time_pressure", False))
            if not is_under_tp and tp_cutoff_start is not None and exam_limit is not None:
                # If question start time reached final 15% window or rapid wrap-up in closing questions
                cum_start = total_time_spent - time_spent
                if cum_start >= tp_cutoff_start or (idx >= int(total_questions * 0.85) and time_spent < 20.0):
                    is_under_tp = True

            if is_under_tp and not is_skipped:
                tp_total += 1
                if is_correct:
                    tp_correct += 1

            # Detect observable guesswork
            is_guess = False
            if not is_skipped and not is_correct and time_spent < RAPID_GUESSWORK_TIME_SECONDS and change_count >= 2:
                is_guess = True
                guesswork_count += 1
            elif not is_skipped and time_spent < (RAPID_GUESSWORK_TIME_SECONDS / 2.0) and not is_correct:
                is_guess = True
                guesswork_count += 1

            # Concept lookup & error classification
            concept_name = q_data.get("concept_name")
            subject_id = q_data.get("subject_id")
            chapter_id = q_data.get("chapter_id")

            # Check existing concept mastery for historical accuracy
            concept_mastery = None
            if concept_name:
                concept_mastery = (
                    db.execute(
                        select(StudentConceptMastery).where(
                            StudentConceptMastery.student_id == student_id,
                            StudentConceptMastery.concept_name == concept_name,
                        )
                    )
                    .scalars()
                    .first()
                )

            historical_acc = concept_mastery.accuracy_percent if concept_mastery else None
            hist_attempts = concept_mastery.total_attempts if concept_mastery else 0

            error_cat: RootCauseCategory | None = None
            error_reason: str | None = None

            if not is_correct and not is_skipped:
                error_cat, error_reason = DeterministicErrorClassifier.classify_error(
                    question_stem=stem,
                    question_type=q_type,
                    student_answer=student_resp,
                    correct_answer=correct_ans,
                    time_spent_seconds=time_spent,
                    is_under_time_pressure=is_under_tp,
                    concept_historical_accuracy=historical_acc,
                    concept_attempt_count=hist_attempts,
                )

            # Update Concept Mastery
            if concept_name:
                self._update_concept_mastery(
                    db=db,
                    student_id=student_id,
                    concept_name=concept_name,
                    subject_name=subject,
                    chapter_name=chapter or q_data.get("chapter_name"),
                    is_correct=is_correct,
                    is_skipped=is_skipped,
                    error_category=error_cat,
                    practiced_at=submit_time,
                )

            q_attempt = StudentQuestionAttempt(
                student_id=student_id,
                question_id=q_id,
                subject_id=subject_id,
                chapter_id=chapter_id,
                primary_concept_name=concept_name,
                question_type=q_type,
                time_spent_seconds=time_spent,
                first_selected_answer=q_data.get("first_selected_answer"),
                final_submitted_answer=student_resp,
                answer_change_count=change_count,
                is_skipped=is_skipped,
                is_correct=is_correct,
                marked_for_review=marked_review,
                answered_after_review=answered_after_review,
                opened_at=opened_at,
                first_answered_at=q_data.get("first_answered_at"),
                last_changed_at=q_data.get("last_changed_at"),
                submitted_at=submit_time,
                is_guesswork=is_guess,
                is_under_time_pressure=is_under_tp,
                error_category=error_cat,
                error_reasoning=error_reason,
            )
            question_attempt_records.append(q_attempt)

        accuracy_pct = round((correct_count / attempted_count * 100.0) if attempted_count > 0 else 0.0, 2)
        tp_accuracy_pct = round((tp_correct / tp_total * 100.0), 2) if tp_total > 0 else None

        test_attempt = StudentTestAttempt(
            student_id=student_id,
            test_id=test_id,
            blueprint_id=blueprint_id,
            subject=subject,
            chapter=chapter,
            started_at=started_at,
            submitted_at=submit_time,
            submission_hash=sub_hash,
            total_questions=total_questions,
            attempted_count=attempted_count,
            correct_count=correct_count,
            incorrect_count=incorrect_count,
            unanswered_count=unanswered_count,
            score=round(total_score, 2),
            max_score=round(max_score, 2),
            accuracy_percent=accuracy_pct,
            total_time_spent_seconds=round(total_time_spent, 2),
            time_pressure_accuracy_percent=tp_accuracy_pct,
            guesswork_count=guesswork_count,
            question_attempts=question_attempt_records,
        )
        db.add(test_attempt)

        # 4. Update Longitudinal Student Profile
        profile.overall_attempts_count += 1
        profile.overall_questions_attempted += attempted_count
        profile.overall_correct_count += correct_count
        if profile.overall_questions_attempted > 0:
            profile.overall_accuracy_percent = round(
                (profile.overall_correct_count / profile.overall_questions_attempted) * 100.0, 2
            )

        # Update average time per question
        prev_total_time = profile.average_time_per_question_seconds * (profile.overall_questions_attempted - attempted_count)
        new_total_time = max(0.0, prev_total_time + total_time_spent)
        profile.average_time_per_question_seconds = round(
            new_total_time / profile.overall_questions_attempted, 2
        ) if profile.overall_questions_attempted > 0 else 0.0

        # Update momentum and diagnostics
        self._refresh_profile_diagnostics(db, profile, test_attempt)

        profile.updated_at = submit_time
        db.commit()
        db.refresh(test_attempt)
        return test_attempt, False

    def _update_concept_mastery(
        self,
        db: Session,
        *,
        student_id: str,
        concept_name: str,
        subject_name: str,
        chapter_name: str | None,
        is_correct: bool,
        is_skipped: bool,
        error_category: RootCauseCategory | None,
        practiced_at: datetime,
    ) -> None:
        """Update longitudinal concept mastery metrics and check decay."""
        mastery = (
            db.execute(
                select(StudentConceptMastery).where(
                    StudentConceptMastery.student_id == student_id,
                    StudentConceptMastery.concept_name == concept_name,
                )
            )
            .scalars()
            .first()
        )

        if not mastery:
            # Look up prerequisite relationships from knowledge graph
            prereq_ids = self._resolve_concept_prerequisites(db, concept_name)

            mastery = StudentConceptMastery(
                student_id=student_id,
                concept_name=concept_name,
                subject_name=subject_name,
                chapter_name=chapter_name,
                total_attempts=0,
                correct_attempts=0,
                accuracy_percent=0.0,
                mastery_level="novice",
                last_practiced_at=practiced_at,
                decay_alert=False,
                repeated_error_count=0,
                foundational_prerequisite_ids=prereq_ids,
            )
            db.add(mastery)
            db.flush()

        if not is_skipped:
            mastery.total_attempts += 1
            if is_correct:
                mastery.correct_attempts += 1
            else:
                mastery.repeated_error_count += 1
                mastery.last_error_category = error_category

            mastery.accuracy_percent = round(
                (mastery.correct_attempts / mastery.total_attempts) * 100.0, 2
            )

            # Assign mastery level deterministically
            if mastery.total_attempts >= 3 and mastery.accuracy_percent >= 85.0:
                mastery.mastery_level = "mastered"
            elif mastery.total_attempts >= 2 and mastery.accuracy_percent >= 70.0:
                mastery.mastery_level = "competent"
            elif mastery.total_attempts >= 2 and mastery.accuracy_percent >= 40.0:
                mastery.mastery_level = "learning"
            else:
                mastery.mastery_level = "novice"

        # Check decay: if previously competent/mastered and practiced_at interval was large
        days_since = (practiced_at - mastery.last_practiced_at).days
        if days_since >= DECAY_THRESHOLD_DAYS and mastery.mastery_level in {"competent", "mastered"}:
            mastery.decay_alert = True
        else:
            mastery.decay_alert = False

        mastery.last_practiced_at = practiced_at

    def _resolve_concept_prerequisites(self, db: Session, concept_name: str) -> list[str]:
        """Fetch prerequisite concept names via KnowledgeGraphService."""
        try:
            self.graph_service.build_graph(db, refresh=True)
            prereq_res = self.graph_service.get_concept_prerequisites(db, concept_name)
            if prereq_res.status == "success":
                return [p.name for p in prereq_res.direct_prerequisites]
        except Exception:
            pass
        return []

    def _refresh_profile_diagnostics(
        self,
        db: Session,
        profile: StudentProfile,
        latest_attempt: StudentTestAttempt,
    ) -> None:
        """Update high-level momentum, guesswork frequency, and strong/weak subjects."""
        # 1. Fetch recent attempts for momentum
        recent_attempts = (
            db.execute(
                select(StudentTestAttempt)
                .where(StudentTestAttempt.student_id == profile.student_id)
                .order_by(desc(StudentTestAttempt.submitted_at))
                .limit(5)
            )
            .scalars()
            .all()
        )

        momentum = "neutral"
        if len(recent_attempts) >= 3:
            latest_acc = recent_attempts[0].accuracy_percent
            prev_accs = [a.accuracy_percent for a in recent_attempts[1:]]
            avg_prev = sum(prev_accs) / len(prev_accs)
            if latest_acc >= avg_prev + 5.0:
                momentum = "improving"
            elif latest_acc <= avg_prev - 5.0:
                momentum = "declining"
            else:
                momentum = "stable"

        # 2. Guesswork rate
        total_guesses = sum(a.guesswork_count for a in recent_attempts)
        total_q = sum(a.attempted_count for a in recent_attempts)
        gw_freq = round((total_guesses / total_q) if total_q > 0 else 0.0, 3)

        # 3. Time pressure sensitivity
        tp_drops = []
        for a in recent_attempts:
            if a.time_pressure_accuracy_percent is not None and a.accuracy_percent > 0:
                drop = (a.accuracy_percent - a.time_pressure_accuracy_percent) / a.accuracy_percent
                tp_drops.append(drop)
        tp_sens = round(sum(tp_drops) / len(tp_drops), 3) if tp_drops else 0.0

        profile.inferred_diagnostics = {
            "guesswork_frequency": gw_freq,
            "time_pressure_sensitivity": tp_sens,
            "recent_accuracy_momentum": momentum,
            "strong_subject": latest_attempt.subject if latest_attempt.accuracy_percent >= 75.0 else None,
            "weak_subject": latest_attempt.subject if latest_attempt.accuracy_percent < 50.0 else None,
        }

    def get_student_profile(self, db: Session, student_id: str) -> StudentProfileResponse | None:
        """Fetch longitudinal memory profile for a student."""
        profile = (
            db.execute(
                select(StudentProfile).where(StudentProfile.student_id == student_id)
            )
            .scalars()
            .first()
        )
        if not profile:
            return None

        # Fetch concept masteries
        masteries = (
            db.execute(
                select(StudentConceptMastery).where(
                    StudentConceptMastery.student_id == student_id
                )
            )
            .scalars()
            .all()
        )

        strong_concepts = [
            m.concept_name
            for m in masteries
            if m.mastery_level in {"competent", "mastered"} or m.accuracy_percent >= 75.0
        ]
        weak_concepts = [
            m.concept_name
            for m in masteries
            if m.mastery_level == "novice" and m.total_attempts >= 1
        ]
        decay_alerts = [m.concept_name for m in masteries if m.decay_alert]

        return StudentProfileResponse(
            student_id=profile.student_id,
            display_name=profile.display_name,
            created_at=profile.created_at,
            updated_at=profile.updated_at,
            overall_attempts_count=profile.overall_attempts_count,
            overall_questions_attempted=profile.overall_questions_attempted,
            overall_correct_count=profile.overall_correct_count,
            overall_accuracy_percent=profile.overall_accuracy_percent,
            average_time_per_question_seconds=profile.average_time_per_question_seconds,
            strong_concepts=strong_concepts,
            weak_concepts=weak_concepts,
            decay_alerts=decay_alerts,
            inferred_diagnostics=profile.inferred_diagnostics or {},
        )

    def get_student_diagnostics(self, db: Session, student_id: str) -> StudentDiagnosticsResponse:
        """Compute observable diagnostic metrics across historical attempts."""
        # Query all question attempts
        q_attempts = (
            db.execute(
                select(StudentQuestionAttempt).where(
                    StudentQuestionAttempt.student_id == student_id
                )
            )
            .scalars()
            .all()
        )

        if not q_attempts:
            return StudentDiagnosticsResponse(
                student_id=student_id,
                overall_accuracy_percent=0.0,
                subject_accuracy={},
                chapter_accuracy={},
                concept_accuracy={},
                average_time_per_question_seconds=0.0,
                recent_accuracy_momentum="neutral",
                guesswork=GuessworkDiagnostics(),
                time_pressure=TimePressureDiagnostics(),
                error_breakdown={},
                repeated_mistakes=[],
            )

        total_q = len(q_attempts)
        attempted_q = [q for q in q_attempts if not q.is_skipped]
        correct_q = [q for q in attempted_q if q.is_correct]

        overall_acc = round((len(correct_q) / len(attempted_q) * 100.0) if attempted_q else 0.0, 2)
        avg_time = round(sum(q.time_spent_seconds for q in q_attempts) / total_q, 2)

        # Concept accuracy
        concept_counts: dict[str, list[int]] = {}  # concept -> [correct, total]
        for q in attempted_q:
            if q.primary_concept_name:
                c_name = q.primary_concept_name
                if c_name not in concept_counts:
                    concept_counts[c_name] = [0, 0]
                concept_counts[c_name][1] += 1
                if q.is_correct:
                    concept_counts[c_name][0] += 1

        concept_accuracy = {
            c: round((v[0] / v[1]) * 100.0, 2) for c, v in concept_counts.items()
        }

        # Error breakdown
        error_breakdown: dict[RootCauseCategory, int] = {
            "conceptual_gap": 0,
            "formula_misapplication": 0,
            "calculation_error": 0,
            "misreading_question": 0,
            "time_pressure_related": 0,
            "unclassified": 0,
        }
        for q in attempted_q:
            if not q.is_correct and q.error_category:
                if q.error_category in error_breakdown:
                    error_breakdown[q.error_category] += 1

        # Guesswork diagnostics
        guesswork_attempts = [q for q in attempted_q if q.is_guesswork]
        gw_rate = round((len(guesswork_attempts) / len(attempted_q) * 100.0) if attempted_q else 0.0, 2)
        guesswork_diag = GuessworkDiagnostics(
            detected_guesswork_attempts=len(guesswork_attempts),
            guesswork_rate_percent=gw_rate,
            rapid_response_threshold_seconds=RAPID_GUESSWORK_TIME_SECONDS,
        )

        # Time pressure diagnostics
        tp_attempts = [q for q in attempted_q if q.is_under_time_pressure]
        tp_correct = [q for q in tp_attempts if q.is_correct]
        normal_attempts = [q for q in attempted_q if not q.is_under_time_pressure]
        normal_correct = [q for q in normal_attempts if q.is_correct]

        tp_acc = round((len(tp_correct) / len(tp_attempts) * 100.0) if tp_attempts else 0.0, 2)
        normal_acc = round((len(normal_correct) / len(normal_attempts) * 100.0) if normal_attempts else 0.0, 2)
        degradation = round(max(0.0, normal_acc - tp_acc), 2) if tp_attempts and normal_attempts else 0.0

        time_pressure_diag = TimePressureDiagnostics(
            time_pressure_attempts=len(tp_attempts),
            time_pressure_accuracy_percent=tp_acc,
            normal_pace_accuracy_percent=normal_acc,
            accuracy_degradation_percent=degradation,
        )

        # Repeated mistakes from concept masteries
        masteries = (
            db.execute(
                select(StudentConceptMastery).where(
                    StudentConceptMastery.student_id == student_id,
                    StudentConceptMastery.repeated_error_count >= 2,
                )
            )
            .scalars()
            .all()
        )
        repeated_mistakes = [
            {
                "concept_name": m.concept_name,
                "subject": m.subject_name,
                "repeated_errors": m.repeated_error_count,
                "accuracy_percent": m.accuracy_percent,
                "last_error_category": m.last_error_category,
                "prerequisites": m.foundational_prerequisite_ids,
            }
            for m in masteries
        ]

        # Momentum from profile
        profile = (
            db.execute(
                select(StudentProfile).where(StudentProfile.student_id == student_id)
            )
            .scalars()
            .first()
        )
        momentum = (
            profile.inferred_diagnostics.get("recent_accuracy_momentum", "neutral")
            if profile and profile.inferred_diagnostics
            else "neutral"
        )

        return StudentDiagnosticsResponse(
            student_id=student_id,
            overall_accuracy_percent=overall_acc,
            subject_accuracy={},
            chapter_accuracy={},
            concept_accuracy=concept_accuracy,
            average_time_per_question_seconds=avg_time,
            recent_accuracy_momentum=momentum,
            guesswork=guesswork_diag,
            time_pressure=time_pressure_diag,
            error_breakdown=error_breakdown,
            repeated_mistakes=repeated_mistakes,
        )

    def get_student_recommendations(
        self, db: Session, student_id: str
    ) -> StudentRecommendationsResponse:
        """Generate targeted learning recommendations based on diagnostics and Knowledge Graph."""
        recs: list[RecommendationItem] = []

        # 1. Fetch concept masteries
        masteries = (
            db.execute(
                select(StudentConceptMastery).where(
                    StudentConceptMastery.student_id == student_id
                )
            )
            .scalars()
            .all()
        )

        for m in masteries:
            # Check prerequisite remediation for conceptual gaps / repeated errors
            if m.repeated_error_count >= 2 or (m.total_attempts >= 2 and m.accuracy_percent < 45.0):
                prereqs = list(m.foundational_prerequisite_ids or [])
                if not prereqs:
                    prereqs = self._resolve_concept_prerequisites(db, m.concept_name)

                if prereqs:
                    recs.append(
                        RecommendationItem(
                            recommendation_type="prerequisite_remediation",
                            target_concept=m.concept_name,
                            subject=m.subject_name,
                            chapter=m.chapter_name,
                            urgency="high",
                            reason=f"Repeated errors ({m.repeated_error_count}) on '{m.concept_name}'. Knowledge Graph traces blocker to foundational prerequisites.",
                            prerequisite_concepts=prereqs,
                            suggested_action=f"Review foundational prerequisites ({', '.join(prereqs)}) before reattempting '{m.concept_name}'.",
                        )
                    )
                else:
                    recs.append(
                        RecommendationItem(
                            recommendation_type="targeted_quiz",
                            target_concept=m.concept_name,
                            subject=m.subject_name,
                            chapter=m.chapter_name,
                            urgency="medium",
                            reason=f"Low concept accuracy ({m.accuracy_percent:.1f}%) across {m.total_attempts} attempts.",
                            prerequisite_concepts=[],
                            suggested_action=f"Practice targeted micro-quiz on '{m.concept_name}' to reinforce core principles.",
                        )
                    )

            # Check decay alerts
            elif m.decay_alert:
                recs.append(
                    RecommendationItem(
                        recommendation_type="decay_revision",
                        target_concept=m.concept_name,
                        subject=m.subject_name,
                        chapter=m.chapter_name,
                        urgency="medium",
                        reason=f"Concept '{m.concept_name}' has not been practiced in over {DECAY_THRESHOLD_DAYS} days. Active recall required to prevent retention decay.",
                        prerequisite_concepts=[],
                        suggested_action=f"Take a brief 3-question refresher quiz on '{m.concept_name}'.",
                    )
                )

        # Check time pressure degradation
        diagnostics = self.get_student_diagnostics(db, student_id)
        if diagnostics.time_pressure.accuracy_degradation_percent >= 25.0:
            recs.append(
                RecommendationItem(
                    recommendation_type="time_management",
                    target_concept="Exam Pacing & Time Allocation",
                    subject="General",
                    chapter=None,
                    urgency="high",
                    reason=f"Observable {diagnostics.time_pressure.accuracy_degradation_percent:.1f}% accuracy drop under time pressure in final exam phases.",
                    prerequisite_concepts=[],
                    suggested_action="Practice timed sectional drills with pacing checkpoints at 25%, 50%, and 75% marks.",
                )
            )

        return StudentRecommendationsResponse(
            student_id=student_id,
            total_recommendations=len(recs),
            recommendations=recs,
            generated_at=datetime.now(timezone.utc),
        )
