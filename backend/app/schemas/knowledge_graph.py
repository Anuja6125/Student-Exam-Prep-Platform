"""Pydantic response schemas for the Syllabus Knowledge Graph."""

from __future__ import annotations

from typing import Any, Literal
import uuid

from pydantic import BaseModel, Field


class GraphNodeSchema(BaseModel):
    """Generic node in the syllabus knowledge graph."""

    id: str
    node_type: Literal["exam", "subject", "chapter", "topic", "concept", "question"]
    label: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class GraphEdgeSchema(BaseModel):
    """Directed or undirected edge in the syllabus knowledge graph."""

    source: str
    target: str
    relationship_type: Literal[
        "CONTAINS",
        "TESTS",
        "PREREQUISITE_OF",
        "RELATED_TO",
        "DEPENDS_ON",
        "INTERCONNECTED_WITH",
    ]
    weight: float = 1.0
    is_cross_topic: bool = False
    description: str | None = None


class ConceptItem(BaseModel):
    """Concept node details within a chapter or topic."""

    concept_id: uuid.UUID
    name: str
    chapter_name: str
    subject_name: str
    topic_name: str | None = None
    description: str | None = None
    tested_by_questions_count: int = 0
    direct_prerequisites_count: int = 0
    direct_dependents_count: int = 0


class ChapterConceptsResponse(BaseModel):
    """Response payload for GET /api/v1/graph/chapter/{name_or_id}/concepts."""

    status: str
    chapter_name: str
    subject_name: str
    total_concepts: int
    concepts: list[ConceptItem] = Field(default_factory=list)


class PrerequisiteItem(BaseModel):
    """Prerequisite concept required to learn a target concept."""

    concept_id: uuid.UUID
    name: str
    chapter_name: str
    subject_name: str
    depth: int  # 1 = direct prerequisite, 2+ = transitive foundation
    is_cross_chapter: bool = False
    description: str | None = None


class PrerequisiteResponse(BaseModel):
    """Response payload for GET /api/v1/graph/concept/{name_or_id}/prerequisites."""

    status: str
    target_concept_id: uuid.UUID
    target_concept_name: str
    target_chapter: str
    direct_prerequisites: list[PrerequisiteItem] = Field(default_factory=list)
    transitive_prerequisites: list[PrerequisiteItem] = Field(default_factory=list)
    total_prerequisites_count: int = 0


class QuestionTestingConceptItem(BaseModel):
    """Question testing a specific syllabus concept."""

    question_id: uuid.UUID
    question_number: str
    paper_title: str | None = None
    exam_year: int | None = None
    difficulty: str = "medium"
    is_primary: bool = True
    validation_status: str = "unverified"
    stem_preview: str


class ConceptQuestionsResponse(BaseModel):
    """Response payload for GET /api/v1/graph/concept/{name_or_id}/questions."""

    status: str
    concept_id: uuid.UUID
    concept_name: str
    chapter_name: str
    total_questions: int
    verified_questions_count: int
    questions: list[QuestionTestingConceptItem] = Field(default_factory=list)


class TopicInterconnectionBridge(BaseModel):
    """Cross-topic or cross-chapter dependency bridge."""

    source_chapter: str
    target_chapter: str
    subject: str
    connecting_prerequisite: str
    target_concept: str
    description: str | None = None


class TopicInterconnectionItem(BaseModel):
    """Interconnection metrics for a syllabus chapter/topic."""

    chapter_name: str
    subject_name: str
    interconnection_degree: int  # number of incoming + outgoing cross-chapter links
    inbound_dependencies: list[str] = Field(default_factory=list)
    outbound_dependents: list[str] = Field(default_factory=list)


class InterconnectedTopicsResponse(BaseModel):
    """Response payload for GET /api/v1/graph/topics/interconnected."""

    status: str
    subject_filter: str | None = None
    total_interconnected_chapters: int
    total_bridges: int
    interconnected_topics: list[TopicInterconnectionItem] = Field(default_factory=list)
    bridges: list[TopicInterconnectionBridge] = Field(default_factory=list)


class RevisionStageItem(BaseModel):
    """Ordered stage in a foundational revision path."""

    stage_order: int
    stage_title: str  # e.g. "Stage 1: Core Prerequisites", "Stage 2: Target Concepts"
    concepts: list[ConceptItem] = Field(default_factory=list)


class RevisionPathResponse(BaseModel):
    """Response payload for GET /api/v1/graph/revision-path."""

    status: str
    target_node: str
    target_type: Literal["concept", "chapter"]
    total_revision_concepts: int
    ordered_concept_names: list[str] = Field(default_factory=list)
    stages: list[RevisionStageItem] = Field(default_factory=list)
    topological_explanation: str


class GraphValidationResponse(BaseModel):
    """Response payload for GET /api/v1/graph/validate."""

    is_valid_dag: bool
    cycles_detected: list[list[str]] = Field(default_factory=list)
    total_concepts: int
    orphan_concepts_count: int
    orphan_concepts: list[str] = Field(default_factory=list)
    mapped_questions_count: int
    unmapped_questions_count: int
    uncertain_mappings_flagged: int
    validation_status: str


class KnowledgeGraphOverviewResponse(BaseModel):
    """Response payload for GET /api/v1/graph/overview."""

    status: str
    total_nodes: int
    total_edges: int
    nodes_by_type: dict[str, int] = Field(default_factory=dict)
    edges_by_type: dict[str, int] = Field(default_factory=dict)
    graph_density: float
    connected_components_count: int
    architecture: str = "PostgreSQL Relational + In-Memory NetworkX Graph Indexing ($0 Infrastructure Cost)"
