"""FastAPI API v1 endpoints for the Syllabus Knowledge Graph."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_admin_api_key
from app.schemas.knowledge_graph import (
    ChapterConceptsResponse,
    ConceptQuestionsResponse,
    GraphValidationResponse,
    InterconnectedTopicsResponse,
    KnowledgeGraphOverviewResponse,
    PrerequisiteResponse,
    RevisionPathResponse,
)
from app.services.knowledge_graph_service import KnowledgeGraphService

router = APIRouter(prefix="/graph", tags=["Knowledge Graph"])
_graph_service = KnowledgeGraphService()


@router.get("/overview", response_model=KnowledgeGraphOverviewResponse, summary="Knowledge Graph overview")
def get_graph_overview(db: Session = Depends(get_db)) -> KnowledgeGraphOverviewResponse:
    """Return headline graph topology metrics, node and edge breakdowns."""
    return _graph_service.get_graph_overview(db)


@router.get(
    "/chapter/{chapter_name_or_id}/concepts",
    response_model=ChapterConceptsResponse,
    summary="Concepts in chapter",
)
def get_chapter_concepts(
    chapter_name_or_id: str,
    db: Session = Depends(get_db),
) -> ChapterConceptsResponse:
    """Query: What concepts belong to a particular chapter?"""
    return _graph_service.get_chapter_concepts(db, chapter_name_or_id)


@router.get(
    "/concept/{concept_name_or_id}/prerequisites",
    response_model=PrerequisiteResponse,
    summary="Concept prerequisites",
)
def get_concept_prerequisites(
    concept_name_or_id: str,
    db: Session = Depends(get_db),
) -> PrerequisiteResponse:
    """Query: Which concepts are prerequisites for this topic/concept?"""
    return _graph_service.get_concept_prerequisites(db, concept_name_or_id)


@router.get(
    "/concept/{concept_name_or_id}/questions",
    response_model=ConceptQuestionsResponse,
    summary="Questions testing concept",
)
def get_questions_testing_concept(
    concept_name_or_id: str,
    only_verified: bool = Query(default=True, description="Filter only to Critic-verified questions"),
    db: Session = Depends(get_db),
) -> ConceptQuestionsResponse:
    """Query: Which questions test a particular concept?"""
    return _graph_service.get_questions_testing_concept(
        db, concept_name_or_id, only_verified=only_verified
    )


@router.get(
    "/topics/interconnected",
    response_model=InterconnectedTopicsResponse,
    summary="Interconnected topics & bridges",
)
def get_interconnected_topics(
    subject: str | None = Query(default=None, description="Optional subject filter"),
    db: Session = Depends(get_db),
) -> InterconnectedTopicsResponse:
    """Query: Which topics/chapters are interconnected via cross-topic dependencies?"""
    return _graph_service.get_interconnected_topics(db, subject=subject)


@router.get(
    "/revision-path",
    response_model=RevisionPathResponse,
    summary="Foundational learning & revision path",
)
def get_foundational_learning_path(
    target: str = Query(..., description="Target concept name or chapter name to prepare for"),
    db: Session = Depends(get_db),
) -> RevisionPathResponse:
    """Query: Which foundational concepts should a student revise first?

    Computes a topological sort on the prerequisite subgraph so foundational concepts
    appear in Stage 1, bridge concepts in Stage 2, and target concepts in Stage 3.
    """
    return _graph_service.get_foundational_learning_path(db, target)


@router.get(
    "/validate",
    response_model=GraphValidationResponse,
    summary="Validate knowledge graph integrity",
    dependencies=[Depends(require_admin_api_key)],
)
def validate_knowledge_graph(db: Session = Depends(get_db)) -> GraphValidationResponse:
    """Check relationship integrity, circular dependencies, and question mapping status."""
    return _graph_service.validate_graph(db)
