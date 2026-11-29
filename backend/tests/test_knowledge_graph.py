"""Comprehensive tests for the Syllabus Knowledge Graph (models, traversal, DAG integrity, APIs)."""

from __future__ import annotations

import uuid
from fastapi.testclient import TestClient
import networkx as nx
import pytest
from sqlalchemy.orm import Session

from app.db.session import get_engine
from app.main import app
from app.models.exam_data import (
    Chapter,
    ConceptRelationship,
    MicroConcept,
    Question,
    QuestionMicroConcept,
    Subject,
)
from app.services.knowledge_graph_service import KnowledgeGraphService


@pytest.fixture()
def db_session():
    """Standard database session."""
    engine = get_engine()
    with Session(bind=engine) as session:
        yield session


def test_knowledge_graph_overview(db_session: Session) -> None:
    """Knowledge graph overview must return accurate node, edge, and architecture metrics."""
    service = KnowledgeGraphService()
    overview = service.get_graph_overview(db_session)

    assert overview.status == "success"
    assert overview.total_nodes >= 94  # At least 94 concepts + subjects + chapters + topics
    assert overview.total_edges >= 80  # Hierarchical + relationship edges
    assert "concept" in overview.nodes_by_type
    assert "chapter" in overview.nodes_by_type
    assert "subject" in overview.nodes_by_type
    assert "PostgreSQL" in overview.architecture


def test_query_chapter_concepts(db_session: Session) -> None:
    """Querying chapter concepts must return all micro-concepts with topic groupings."""
    service = KnowledgeGraphService()
    res = service.get_chapter_concepts(db_session, "Optics")

    assert res.status == "success"
    assert res.chapter_name == "Optics"
    assert res.subject_name == "Physics"
    assert res.total_concepts >= 5

    concept_names = {c.name for c in res.concepts}
    assert "Total Internal Reflection and Critical Angle" in concept_names
    assert "Reflection and Refraction of Light" in concept_names
    assert "Interference and Superposition of Light Waves" in concept_names


def test_query_concept_prerequisites_direct_and_transitive(db_session: Session) -> None:
    """Target concept must identify both immediate prerequisites and transitive foundations."""
    service = KnowledgeGraphService()

    # Target: "AC Circuits, Impedance and Phasor Diagrams"
    # Chain: Faraday's Law -> Self and Mutual Inductance -> AC Circuits
    res = service.get_concept_prerequisites(
        db_session, "AC Circuits, Impedance and Phasor Diagrams"
    )

    assert res.status == "success"
    assert res.target_concept_name == "AC Circuits, Impedance and Phasor Diagrams"
    assert res.total_prerequisites_count >= 1

    direct_names = {p.name for p in res.direct_prerequisites}
    assert "Self and Mutual Inductance" in direct_names

    transitive_names = {p.name for p in res.transitive_prerequisites}
    # Faraday's law or Biot-Savart should be in transitive prerequisites
    all_prereqs = direct_names | transitive_names
    assert "Faraday's Law and Lenz's Law" in all_prereqs


def test_query_questions_testing_concept(db_session: Session) -> None:
    """Concept question query must return questions mapped to the micro-concept."""
    service = KnowledgeGraphService()
    res = service.get_questions_testing_concept(
        db_session, "Total Internal Reflection and Critical Angle"
    )

    assert res.status == "success"
    assert res.concept_name == "Total Internal Reflection and Critical Angle"
    assert res.chapter_name == "Optics"
    assert res.total_questions >= 1

    first_q = res.questions[0]
    assert first_q.question_number is not None
    assert len(first_q.stem_preview) > 0


def test_query_interconnected_topics_and_bridges(db_session: Session) -> None:
    """Interconnected topics query must identify cross-chapter bridges and degree centrality."""
    service = KnowledgeGraphService()
    res = service.get_interconnected_topics(db_session, subject="Physics")

    assert res.status == "success"
    assert res.total_interconnected_chapters >= 5
    assert res.total_bridges >= 10

    # Verify that cross-chapter bridges exist
    bridge_pairs = {(b.source_chapter, b.target_chapter) for b in res.bridges}
    # Work-Energy Theorem connects Work, Energy and Power -> Rotational Motion / Gravitation
    has_cross_link = any(src != tgt for src, tgt in bridge_pairs)
    assert has_cross_link


def test_foundational_learning_path_topological_sort(db_session: Session) -> None:
    """Topological sorting must order foundational prerequisites before advanced targets."""
    service = KnowledgeGraphService()

    # Target: "Area Under Curves" in Integral Calculus
    # Chain: Types of Relations -> Composition -> Limits -> Derivatives -> Integrals -> Area Under Curves
    res = service.get_foundational_learning_path(db_session, "Area Under Curves")

    assert res.status == "success"
    assert res.total_revision_concepts >= 3
    assert len(res.stages) >= 2

    # Verify topological order: Differentiation must precede Indefinite/Definite Integrals and Area Under Curves
    ordered = res.ordered_concept_names
    diff_idx = next((i for i, name in enumerate(ordered) if "Differentiation" in name), None)
    area_idx = next((i for i, name in enumerate(ordered) if "Area Under Curves" in name), None)

    if diff_idx is not None and area_idx is not None:
        assert diff_idx < area_idx, "Differentiation must appear before Area Under Curves"


def test_graph_validation_and_dag_integrity(db_session: Session) -> None:
    """Knowledge graph prerequisite structure must be a strictly acyclic DAG with 0 cycles."""
    service = KnowledgeGraphService()
    val = service.validate_graph(db_session)

    assert val.is_valid_dag is True, f"Cycles detected in prerequisite graph: {val.cycles_detected}"
    assert len(val.cycles_detected) == 0
    assert val.total_concepts >= 90
    assert val.mapped_questions_count >= 164
    assert val.uncertain_mappings_flagged == val.unmapped_questions_count


def test_cycle_detection_identifies_circular_dependencies() -> None:
    """Cycle detection algorithm must catch circular dependencies if introduced."""
    mock_dag = nx.DiGraph()
    mock_dag.add_edge("A", "B")
    mock_dag.add_edge("B", "C")
    mock_dag.add_edge("C", "A")  # Cycle A -> B -> C -> A

    assert nx.is_directed_acyclic_graph(mock_dag) is False
    cycles = list(nx.simple_cycles(mock_dag))
    assert len(cycles) == 1
    assert set(cycles[0]) == {"A", "B", "C"}


def test_knowledge_graph_api_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    """FastAPI Knowledge Graph endpoints must return valid 200 responses with correct schemas."""
    from app.core.config import get_settings

    test_admin_key = "test-only-graph-admin-key"
    monkeypatch.setenv("ADMIN_API_KEY", test_admin_key)
    get_settings.cache_clear()

    try:
        with TestClient(app) as client:
            # 1. Overview
            r1 = client.get("/api/v1/graph/overview")
            assert r1.status_code == 200
            assert r1.json()["status"] == "success"
            assert r1.json()["total_nodes"] >= 94

            # 2. Chapter concepts
            r2 = client.get("/api/v1/graph/chapter/Optics/concepts")
            assert r2.status_code == 200
            assert r2.json()["status"] == "success"
            assert len(r2.json()["concepts"]) >= 5

            # 3. Prerequisites
            r3 = client.get("/api/v1/graph/concept/Bohr Model and Quantum Numbers/prerequisites")
            assert r3.status_code == 200
            assert r3.json()["status"] == "success"

            # 4. Interconnected topics
            r4 = client.get("/api/v1/graph/topics/interconnected")
            assert r4.status_code == 200
            assert r4.json()["total_interconnected_chapters"] >= 5

            # 5. Revision path
            r5 = client.get("/api/v1/graph/revision-path?target=Optics")
            assert r5.status_code == 200
            assert r5.json()["status"] == "success"
            assert len(r5.json()["stages"]) >= 1

            # 6. Validation (admin-protected)
            r6 = client.get("/api/v1/graph/validate", headers={"X-Admin-Key": test_admin_key})
            assert r6.status_code == 200
            assert r6.json()["is_valid_dag"] is True
    finally:
        get_settings.cache_clear()
