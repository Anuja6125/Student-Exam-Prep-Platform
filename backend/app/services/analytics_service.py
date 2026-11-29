"""Read-only analytics aggregation service powering `/api/v1/analytics` endpoints."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.exam_data import (
    Chapter,
    Exam,
    ExamPaper,
    ExamSession,
    MicroConcept,
    PaperQuestion,
    Question,
    QuestionMicroConcept,
    Subject,
)
from app.schemas.analytics import (
    AnalyticsOverviewResponse,
    ChapterDistributionItem,
    ChaptersDistributionResponse,
    HistoricalTrendsResponse,
    MicroConceptDistributionItem,
    MicroConceptsDistributionResponse,
    SubjectBreakdownItem,
    SubjectsDistributionResponse,
)
from app.services.trend_analysis_service import TrendAnalysisService


class AnalyticsDashboardService:
    """Combines `TrendAnalysisService` (`pyqs`) with read-only DB taxonomy counts."""

    def __init__(self, trend_service: TrendAnalysisService | None = None) -> None:
        self.trend_service = trend_service or TrendAnalysisService()

    def get_overview(
        self,
        session: Session,
        exam_code: str | None = None,
        window_years: int = 5,
    ) -> AnalyticsOverviewResponse:
        """Return headline metrics across ingested questions, papers, subjects, chapters, and concepts."""
        effective_trend = (
            self.trend_service
            if window_years == self.trend_service.default_window_years
            else TrendAnalysisService(
                adapter=self.trend_service.adapter,
                default_window_years=window_years,
            )
        )
        report = effective_trend.analyze(session=session, exam_code=exam_code)

        catalog_subjects = int(
            session.execute(select(func.count(Subject.subject_id))).scalar_one() or 0
        )
        catalog_chapters = int(
            session.execute(select(func.count(Chapter.chapter_id))).scalar_one() or 0
        )
        catalog_concepts = int(
            session.execute(select(func.count(MicroConcept.micro_concept_id))).scalar_one() or 0
        )

        # Active counts from actual ingested questions matching optional exam_code
        active_subj_stmt = (
            select(func.count(func.distinct(Question.subject_id)))
            .join(PaperQuestion, PaperQuestion.question_id == Question.question_id)
            .join(ExamPaper, ExamPaper.paper_id == PaperQuestion.paper_id)
            .join(ExamSession, ExamSession.session_id == ExamPaper.session_id)
            .join(Exam, Exam.exam_id == ExamSession.exam_id)
        )
        active_chap_stmt = (
            select(func.count(func.distinct(Question.chapter_id)))
            .join(PaperQuestion, PaperQuestion.question_id == Question.question_id)
            .join(ExamPaper, ExamPaper.paper_id == PaperQuestion.paper_id)
            .join(ExamSession, ExamSession.session_id == ExamPaper.session_id)
            .join(Exam, Exam.exam_id == ExamSession.exam_id)
            .where(Question.chapter_id.is_not(None))
        )
        active_mc_stmt = (
            select(func.count(func.distinct(QuestionMicroConcept.micro_concept_id)))
            .join(Question, Question.question_id == QuestionMicroConcept.question_id)
            .join(PaperQuestion, PaperQuestion.question_id == Question.question_id)
            .join(ExamPaper, ExamPaper.paper_id == PaperQuestion.paper_id)
            .join(ExamSession, ExamSession.session_id == ExamPaper.session_id)
            .join(Exam, Exam.exam_id == ExamSession.exam_id)
        )

        if exam_code and exam_code.strip():
            norm_code = exam_code.strip().lower()
            active_subj_stmt = active_subj_stmt.where(Exam.code == norm_code)
            active_chap_stmt = active_chap_stmt.where(Exam.code == norm_code)
            active_mc_stmt = active_mc_stmt.where(Exam.code == norm_code)

        active_subjects = int(session.execute(active_subj_stmt).scalar_one() or 0)
        active_chapters = int(session.execute(active_chap_stmt).scalar_one() or 0)
        active_concepts = int(session.execute(active_mc_stmt).scalar_one() or 0)

        trends = report.yearly_topic_trends
        return AnalyticsOverviewResponse(
            status=report.status,
            total_papers=report.total_papers,
            total_questions=report.total_questions,
            total_marks=report.total_marks,
            total_subjects=active_subjects,
            catalog_subjects=catalog_subjects,
            total_chapters=active_chapters,
            catalog_chapters=catalog_chapters,
            total_micro_concepts=active_concepts,
            catalog_micro_concepts=catalog_concepts,
            available_years=trends.distinct_years_found,
            rolling_window=report.rolling_window,
            trends_available=trends.available,
            trends_message=trends.reason,
        )

    def get_subjects(
        self,
        session: Session,
        exam_code: str | None = None,
    ) -> SubjectsDistributionResponse:
        """Return subject-wise question distribution combined with catalog chapter counts."""
        report = self.trend_service.analyze(session=session, exam_code=exam_code)
        dist_by_name = {item.subject.casefold(): item for item in report.subject_distribution}

        # Read catalog subjects and chapter/concept coverage from DB cleanly
        catalog_chap_rows = session.execute(
            select(Subject.name, func.count(Chapter.chapter_id))
            .outerjoin(Chapter, Chapter.subject_id == Subject.subject_id)
            .group_by(Subject.name)
            .order_by(Subject.name.asc())
        ).all()

        active_chap_stmt = (
            select(Subject.name, func.count(func.distinct(Question.chapter_id)))
            .join(Question, Question.subject_id == Subject.subject_id)
            .join(PaperQuestion, PaperQuestion.question_id == Question.question_id)
            .join(ExamPaper, ExamPaper.paper_id == PaperQuestion.paper_id)
            .join(ExamSession, ExamSession.session_id == ExamPaper.session_id)
            .join(Exam, Exam.exam_id == ExamSession.exam_id)
            .where(Question.chapter_id.is_not(None))
            .group_by(Subject.name)
        )
        active_mc_stmt = (
            select(Subject.name, func.count(func.distinct(QuestionMicroConcept.micro_concept_id)))
            .join(Question, Question.subject_id == Subject.subject_id)
            .join(QuestionMicroConcept, QuestionMicroConcept.question_id == Question.question_id)
            .join(PaperQuestion, PaperQuestion.question_id == Question.question_id)
            .join(ExamPaper, ExamPaper.paper_id == PaperQuestion.paper_id)
            .join(ExamSession, ExamSession.session_id == ExamPaper.session_id)
            .join(Exam, Exam.exam_id == ExamSession.exam_id)
            .group_by(Subject.name)
        )
        if exam_code and exam_code.strip():
            norm_code = exam_code.strip().lower()
            active_chap_stmt = active_chap_stmt.where(Exam.code == norm_code)
            active_mc_stmt = active_mc_stmt.where(Exam.code == norm_code)

        active_chaps = {name: int(cnt) for name, cnt in session.execute(active_chap_stmt).all()}
        active_mcs = {name: int(cnt) for name, cnt in session.execute(active_mc_stmt).all()}

        items: list[SubjectBreakdownItem] = []
        seen_keys: set[str] = set()

        for subj_name, cat_chap_count in catalog_chap_rows:
            key = subj_name.casefold()
            seen_keys.add(key)
            dist = dist_by_name.get(key)
            items.append(
                SubjectBreakdownItem(
                    subject=subj_name,
                    questions=dist.questions if dist else 0,
                    marks=dist.marks if dist else 0.0,
                    question_share=dist.question_share if dist else 0.0,
                    marks_share=dist.marks_share if dist else 0.0,
                    papers=dist.papers if dist else 0,
                    active_chapters=active_chaps.get(subj_name, 0),
                    catalog_chapters=int(cat_chap_count or 0),
                    active_micro_concepts=active_mcs.get(subj_name, 0),
                )
            )

        for dist in report.subject_distribution:
            if dist.subject.casefold() not in seen_keys:
                items.append(
                    SubjectBreakdownItem(
                        subject=dist.subject,
                        questions=dist.questions,
                        marks=dist.marks,
                        question_share=dist.question_share,
                        marks_share=dist.marks_share,
                        papers=dist.papers,
                        active_chapters=active_chaps.get(dist.subject, 0),
                        catalog_chapters=0,
                        active_micro_concepts=active_mcs.get(dist.subject, 0),
                    )
                )

        items.sort(key=lambda r: (-r.questions, -r.marks, r.subject.casefold()))
        return SubjectsDistributionResponse(
            status=report.status,
            total_questions=report.total_questions,
            total_marks=report.total_marks,
            subjects=items,
        )

    def get_chapters(
        self,
        session: Session,
        subject: str | None = None,
        exam_code: str | None = None,
    ) -> ChaptersDistributionResponse:
        """Return chapter-wise question distribution from `TrendAnalysisService` + DB metadata."""
        clean_subject = subject.strip() if subject and subject.strip() else None
        report = self.trend_service.analyze(
            session=session, exam_code=exam_code, subject=clean_subject
        )

        # Map chapter -> (subject_name, active_micro_concepts_count) cleanly from DB
        chap_meta_stmt = (
            select(
                Chapter.name,
                Subject.name,
                func.count(func.distinct(QuestionMicroConcept.micro_concept_id)),
            )
            .join(Subject, Subject.subject_id == Chapter.subject_id)
            .join(Question, Question.chapter_id == Chapter.chapter_id)
            .join(PaperQuestion, PaperQuestion.question_id == Question.question_id)
            .join(ExamPaper, ExamPaper.paper_id == PaperQuestion.paper_id)
            .join(ExamSession, ExamSession.session_id == ExamPaper.session_id)
            .join(Exam, Exam.exam_id == ExamSession.exam_id)
            .outerjoin(
                QuestionMicroConcept, QuestionMicroConcept.question_id == Question.question_id
            )
            .group_by(Chapter.name, Subject.name)
        )
        if clean_subject:
            chap_meta_stmt = chap_meta_stmt.where(
                func.lower(Subject.name) == clean_subject.casefold()
            )
        if exam_code and exam_code.strip():
            chap_meta_stmt = chap_meta_stmt.where(Exam.code == exam_code.strip().lower())

        chap_meta: dict[str, tuple[str, int]] = {}
        for chap_name, subj_name, mc_count in session.execute(chap_meta_stmt).all():
            chap_meta[chap_name] = (subj_name, int(mc_count or 0))

        cat_stmt = select(func.count(Chapter.chapter_id)).join(
            Subject, Subject.subject_id == Chapter.subject_id
        )
        if clean_subject:
            cat_stmt = cat_stmt.where(func.lower(Subject.name) == clean_subject.casefold())
        catalog_chapters_count = int(session.execute(cat_stmt).scalar_one() or 0)

        chapters: list[ChapterDistributionItem] = []
        raw_topics = (report.chapter_frequency or {}).get("topics") or []
        for t in raw_topics:
            topic_name = str(t.get("topic") or "Unclassified")
            subj_name, mc_count = chap_meta.get(topic_name, (clean_subject, 0))
            chapters.append(
                ChapterDistributionItem(
                    chapter=topic_name,
                    subject=subj_name,
                    questions=int(t.get("questions") or 0),
                    marks=float(t.get("marks") or 0.0),
                    question_share=round(float(t.get("share") or 0.0), 4),
                    marks_share=round(float(t.get("marks_share") or 0.0), 4),
                    papers=int(t.get("papers") or 0),
                    micro_concepts_count=mc_count,
                    question_types={
                        str(k): int(v) for k, v in (t.get("types") or {}).items()
                    },
                )
            )

        return ChaptersDistributionResponse(
            status=report.status,
            subject=clean_subject,
            total_questions=report.total_questions,
            total_marks=report.total_marks,
            total_papers=report.total_papers,
            catalog_chapters_count=catalog_chapters_count,
            chapters=chapters,
        )

    def get_concepts(
        self,
        session: Session,
        chapter: str | None = None,
        subject: str | None = None,
        exam_code: str | None = None,
    ) -> MicroConceptsDistributionResponse:
        """Return micro-concept question distribution directly from persisted DB associations."""
        clean_chapter = chapter.strip() if chapter and chapter.strip() else None
        clean_subject = subject.strip() if subject and subject.strip() else None

        # Base question count in the requested scope so shares match real chapter/subject totals
        q_count_stmt = (
            select(func.count(func.distinct(Question.question_id)))
            .join(Subject, Subject.subject_id == Question.subject_id)
            .outerjoin(Chapter, Chapter.chapter_id == Question.chapter_id)
            .join(PaperQuestion, PaperQuestion.question_id == Question.question_id)
            .join(ExamPaper, ExamPaper.paper_id == PaperQuestion.paper_id)
            .join(ExamSession, ExamSession.session_id == ExamPaper.session_id)
            .join(Exam, Exam.exam_id == ExamSession.exam_id)
        )
        mc_stmt = (
            select(
                MicroConcept.name,
                Chapter.name,
                Subject.name,
                Question.question_id,
                ExamSession.exam_year,
            )
            .join(
                QuestionMicroConcept,
                QuestionMicroConcept.micro_concept_id == MicroConcept.micro_concept_id,
            )
            .join(Question, Question.question_id == QuestionMicroConcept.question_id)
            .join(Subject, Subject.subject_id == Question.subject_id)
            .outerjoin(Chapter, Chapter.chapter_id == MicroConcept.chapter_id)
            .join(PaperQuestion, PaperQuestion.question_id == Question.question_id)
            .join(ExamPaper, ExamPaper.paper_id == PaperQuestion.paper_id)
            .join(ExamSession, ExamSession.session_id == ExamPaper.session_id)
            .join(Exam, Exam.exam_id == ExamSession.exam_id)
        )

        if clean_subject:
            q_count_stmt = q_count_stmt.where(func.lower(Subject.name) == clean_subject.casefold())
            mc_stmt = mc_stmt.where(func.lower(Subject.name) == clean_subject.casefold())
        if clean_chapter:
            q_count_stmt = q_count_stmt.where(func.lower(Chapter.name) == clean_chapter.casefold())
            mc_stmt = mc_stmt.where(func.lower(Chapter.name) == clean_chapter.casefold())
        if exam_code and exam_code.strip():
            norm_code = exam_code.strip().lower()
            q_count_stmt = q_count_stmt.where(Exam.code == norm_code)
            mc_stmt = mc_stmt.where(Exam.code == norm_code)

        total_questions = int(session.execute(q_count_stmt).scalar_one() or 0)
        raw_rows = session.execute(mc_stmt).all()

        grouped: dict[tuple[str, str | None, str | None], dict] = {}
        distinct_years: set[int] = set()
        for mc_name, chap_name, subj_name, qid, yr in raw_rows:
            if not mc_name or mc_name.strip().lower() == "unclassified":
                continue
            key = (mc_name.strip(), chap_name, subj_name)
            entry = grouped.setdefault(key, {"qids": set(), "years": set()})
            entry["qids"].add(qid)
            if yr is not None:
                entry["years"].add(int(yr))
                distinct_years.add(int(yr))

        concepts: list[MicroConceptDistributionItem] = []
        for (mc_name, chap_name, subj_name), data in grouped.items():
            q_cnt = len(data["qids"])
            concepts.append(
                MicroConceptDistributionItem(
                    micro_concept=mc_name,
                    chapter=chap_name,
                    subject=subj_name,
                    questions=q_cnt,
                    question_share=round(q_cnt / total_questions, 4) if total_questions else 0.0,
                    years=sorted(data["years"]),
                )
            )
        concepts.sort(
            key=lambda item: (
                -item.questions,
                (item.chapter or "").casefold(),
                item.micro_concept.casefold(),
            )
        )

        if total_questions == 0 or not concepts:
            status = "empty"
        elif len(distinct_years) >= 2:
            status = "success"
        else:
            status = "partial_single_year"

        return MicroConceptsDistributionResponse(
            status=status,
            subject=clean_subject,
            chapter=clean_chapter,
            total_questions=total_questions,
            total_concepts=len(concepts),
            concepts=concepts,
        )

    def get_trends(
        self,
        session: Session,
        subject: str | None = None,
        exam_code: str | None = None,
        window_years: int = 5,
        start_year: int | None = None,
        end_year: int | None = None,
        only_verified: bool = True,
    ) -> HistoricalTrendsResponse:
        """Return year-wise topic trends only when >= 2 distinct years exist."""
        clean_subject = subject.strip() if subject and subject.strip() else None
        clean_exam = exam_code.strip().lower() if exam_code and exam_code.strip() else None
        effective_trend = (
            self.trend_service
            if window_years == self.trend_service.default_window_years
            else TrendAnalysisService(
                adapter=self.trend_service.adapter,
                default_window_years=window_years,
            )
        )
        report = effective_trend.analyze(
            session=session,
            exam_code=clean_exam,
            subject=clean_subject,
            window_years=window_years,
            start_year=start_year,
            end_year=end_year,
            only_verified=only_verified,
        )
        trends = report.yearly_topic_trends
        return HistoricalTrendsResponse(
            status=report.status,
            exam_code=clean_exam,
            subject=clean_subject,
            available=trends.available,
            minimum_years_required=trends.minimum_years_required,
            distinct_years_found=trends.distinct_years_found,
            rolling_window=report.rolling_window,
            reason=trends.reason,
            trends=trends.report if trends.available else None,
            archetype_distribution=report.archetype_distribution,
            topic_recurrence=report.topic_recurrence,
            yoy_topic_changes=report.yoy_topic_changes,
            difficulty_distribution=report.difficulty_distribution,
            high_yield_intelligence=report.high_yield_intelligence,
            data_quality_safeguards=report.data_quality_safeguards,
        )
