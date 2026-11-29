"""Syllabus Knowledge Graph Service for SEPP Phase 2.

Implements graph representation, relationship traversal, prerequisite resolution,
topological learning paths, and question-concept mappings powered by PostgreSQL + NetworkX.
Zero-cost, zero-latency graph architecture without external graph databases.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
import uuid
from typing import Any

import networkx as nx
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.exam_data import (
    Chapter,
    ConceptRelationship,
    Exam,
    ExamPaper,
    ExamSession,
    MicroConcept,
    PaperQuestion,
    Question,
    QuestionMicroConcept,
    Subject,
    Topic,
    TopicRelationship,
)
from app.schemas.knowledge_graph import (
    ChapterConceptsResponse,
    ConceptItem,
    ConceptQuestionsResponse,
    GraphValidationResponse,
    InterconnectedTopicsResponse,
    KnowledgeGraphOverviewResponse,
    PrerequisiteItem,
    PrerequisiteResponse,
    QuestionTestingConceptItem,
    RevisionPathResponse,
    RevisionStageItem,
    TopicInterconnectionBridge,
    TopicInterconnectionItem,
)


class KnowledgeGraphService:
    """In-memory DAG & graph traversal engine backed by PostgreSQL relational persistence."""

    def __init__(self) -> None:
        self._graph: nx.DiGraph | None = None
        self._prereq_dag: nx.DiGraph | None = None

    def build_graph(self, session: Session, refresh: bool = False) -> nx.DiGraph:
        """Construct full multi-entity knowledge graph in memory from PostgreSQL tables."""
        if self._graph is not None and not refresh:
            return self._graph

        g = nx.DiGraph()
        prereq_g = nx.DiGraph()

        # 1. Subjects
        subjects = session.execute(select(Subject)).scalars().all()
        for s in subjects:
            s_id = str(s.subject_id)
            g.add_node(
                s_id,
                node_type="subject",
                label=s.name,
                code=s.code,
                raw_id=s.subject_id,
            )

        # 2. Chapters (Subject CONTAINS Chapter)
        chapters = session.execute(select(Chapter)).scalars().all()
        for ch in chapters:
            ch_id = str(ch.chapter_id)
            g.add_node(
                ch_id,
                node_type="chapter",
                label=ch.name,
                subject_id=str(ch.subject_id),
                raw_id=ch.chapter_id,
            )
            g.add_edge(str(ch.subject_id), ch_id, relationship="CONTAINS")

        # 3. Topics (Chapter CONTAINS Topic)
        topics = session.execute(select(Topic)).scalars().all()
        for t in topics:
            t_id = str(t.topic_id)
            g.add_node(
                t_id,
                node_type="topic",
                label=t.name,
                chapter_id=str(t.chapter_id),
                raw_id=t.topic_id,
            )
            g.add_edge(str(t.chapter_id), t_id, relationship="CONTAINS")

        # 4. Micro-Concepts (Topic/Chapter CONTAINS Concept)
        concepts = session.execute(select(MicroConcept)).scalars().all()
        for mc in concepts:
            mc_id = str(mc.micro_concept_id)
            t_id = getattr(mc, "topic_id", None)
            g.add_node(
                mc_id,
                node_type="concept",
                label=mc.name,
                chapter_id=str(mc.chapter_id),
                topic_id=str(t_id) if t_id else None,
                raw_id=mc.micro_concept_id,
            )
            prereq_g.add_node(mc_id, label=mc.name, chapter_id=str(mc.chapter_id))
            if t_id:
                g.add_edge(str(t_id), mc_id, relationship="CONTAINS")
            else:
                g.add_edge(str(mc.chapter_id), mc_id, relationship="CONTAINS")

        # 5. Concept Relationships (PREREQUISITE_OF, RELATED_TO)
        concept_rels = session.execute(select(ConceptRelationship)).scalars().all()
        for cr in concept_rels:
            s_id = str(cr.source_concept_id)
            t_id = str(cr.target_concept_id)
            rel = cr.relationship_type.upper()  # 'PREREQUISITE_OF' or 'RELATED_TO'
            g.add_edge(
                s_id,
                t_id,
                relationship=rel,
                weight=float(cr.weight),
                is_cross_chapter=cr.is_cross_chapter,
                description=cr.description,
            )
            if rel == "PREREQUISITE_OF":
                prereq_g.add_edge(s_id, t_id, description=cr.description, is_cross=cr.is_cross_chapter)

        # 6. Question TESTS Concept edges
        qmc_rows = session.execute(select(QuestionMicroConcept)).scalars().all()
        for qmc in qmc_rows:
            q_id = str(qmc.question_id)
            mc_id = str(qmc.micro_concept_id)
            g.add_node(q_id, node_type="question", raw_id=qmc.question_id)
            g.add_edge(
                q_id,
                mc_id,
                relationship="TESTS",
                is_primary=qmc.is_primary,
            )

        self._graph = g
        self._prereq_dag = prereq_g
        return self._graph

    def get_chapter_concepts(
        self,
        session: Session,
        chapter_name_or_id: str,
    ) -> ChapterConceptsResponse:
        """Query: What concepts belong to a particular chapter?"""
        g = self.build_graph(session)
        clean = chapter_name_or_id.strip()

        # Find matching chapter
        chapter_node = None
        for nid, data in g.nodes(data=True):
            if data.get("node_type") == "chapter":
                if str(data.get("raw_id")) == clean or data.get("label", "").casefold() == clean.casefold():
                    chapter_node = (nid, data)
                    break

        if not chapter_node:
            return ChapterConceptsResponse(
                status="not_found",
                chapter_name=clean,
                subject_name="Unknown",
                total_concepts=0,
                concepts=[],
            )

        ch_id, ch_data = chapter_node
        subj_node = g.nodes.get(ch_data.get("subject_id"), {})
        subj_name = subj_node.get("label", "Unknown")

        # Find all concepts directly or via topics belonging to this chapter
        concepts: list[ConceptItem] = []
        for nid, data in g.nodes(data=True):
            if data.get("node_type") == "concept" and data.get("chapter_id") == ch_id:
                # Count incoming questions
                q_count = sum(
                    1
                    for u, _, ed in g.in_edges(nid, data=True)
                    if ed.get("relationship") == "TESTS"
                )
                # Count incoming prerequisites (concepts that are prerequisite for this one)
                prereq_count = sum(
                    1
                    for u, _, ed in g.in_edges(nid, data=True)
                    if ed.get("relationship") == "PREREQUISITE_OF"
                )
                # Count outgoing dependencies (concepts this is a prerequisite of)
                dep_count = sum(
                    1
                    for _, v, ed in g.out_edges(nid, data=True)
                    if ed.get("relationship") == "PREREQUISITE_OF"
                )

                t_name = None
                if data.get("topic_id"):
                    t_name = g.nodes.get(data.get("topic_id"), {}).get("label")

                concepts.append(
                    ConceptItem(
                        concept_id=data["raw_id"],
                        name=data["label"],
                        chapter_name=ch_data["label"],
                        subject_name=subj_name,
                        topic_name=t_name,
                        description=data.get("description"),
                        tested_by_questions_count=q_count,
                        direct_prerequisites_count=prereq_count,
                        direct_dependents_count=dep_count,
                    )
                )

        concepts.sort(key=lambda c: (c.topic_name or "", c.name))
        return ChapterConceptsResponse(
            status="success",
            chapter_name=ch_data["label"],
            subject_name=subj_name,
            total_concepts=len(concepts),
            concepts=concepts,
        )

    def get_concept_prerequisites(
        self,
        session: Session,
        concept_name_or_id: str,
    ) -> PrerequisiteResponse:
        """Query: Which concepts are prerequisites for this concept or topic?"""
        self.build_graph(session)
        clean = concept_name_or_id.strip()

        # Find target concept
        target_id = None
        target_data = None
        for nid, data in self._graph.nodes(data=True):
            if data.get("node_type") == "concept":
                if str(data.get("raw_id")) == clean or data.get("label", "").casefold() == clean.casefold():
                    target_id = nid
                    target_data = data
                    break

        if not target_id or not target_data:
            return PrerequisiteResponse(
                status="not_found",
                target_concept_id=uuid.uuid4(),
                target_concept_name=clean,
                target_chapter="Unknown",
                direct_prerequisites=[],
                transitive_prerequisites=[],
                total_prerequisites_count=0,
            )

        target_ch_data = self._graph.nodes.get(target_data.get("chapter_id"), {})
        target_chapter = target_ch_data.get("label", "Unknown")

        # In self._prereq_dag: edge A -> B means A is prerequisite_of B.
        # So prerequisites for target B are ancestors / predecessors of B!
        direct_prereq_nodes = list(self._prereq_dag.predecessors(target_id))

        # Transitive prerequisites using reverse BFS / shortest paths
        all_ancestors = nx.ancestors(self._prereq_dag, target_id)

        direct_items: list[PrerequisiteItem] = []
        transitive_items: list[PrerequisiteItem] = []

        for anc_id in all_ancestors:
            anc_data = self._graph.nodes.get(anc_id, {})
            anc_ch_data = self._graph.nodes.get(anc_data.get("chapter_id"), {})
            anc_ch = anc_ch_data.get("label", "Unknown")
            anc_subj = self._graph.nodes.get(anc_ch_data.get("subject_id"), {}).get("label", "Unknown")

            # Calculate shortest path length (depth) from ancestor to target
            depth = nx.shortest_path_length(self._prereq_dag, source=anc_id, target=target_id)
            is_cross = anc_ch.casefold() != target_chapter.casefold()

            desc = None
            if anc_id in direct_prereq_nodes:
                edge_d = self._prereq_dag.get_edge_data(anc_id, target_id, default={})
                desc = edge_d.get("description")

            item = PrerequisiteItem(
                concept_id=anc_data["raw_id"],
                name=anc_data["label"],
                chapter_name=anc_ch,
                subject_name=anc_subj,
                depth=depth,
                is_cross_chapter=is_cross,
                description=desc,
            )

            if depth == 1:
                direct_items.append(item)
            else:
                transitive_items.append(item)

        direct_items.sort(key=lambda x: (not x.is_cross_chapter, x.name))
        transitive_items.sort(key=lambda x: (x.depth, not x.is_cross_chapter, x.name))

        return PrerequisiteResponse(
            status="success",
            target_concept_id=target_data["raw_id"],
            target_concept_name=target_data["label"],
            target_chapter=target_chapter,
            direct_prerequisites=direct_items,
            transitive_prerequisites=transitive_items,
            total_prerequisites_count=len(direct_items) + len(transitive_items),
        )

    def get_questions_testing_concept(
        self,
        session: Session,
        concept_name_or_id: str,
        only_verified: bool = False,
    ) -> ConceptQuestionsResponse:
        """Query: Which questions test a particular concept?"""
        clean = concept_name_or_id.strip()

        # Query concept
        stmt = select(MicroConcept, Chapter).join(Chapter, Chapter.chapter_id == MicroConcept.chapter_id)
        try:
            val_uuid = uuid.UUID(clean)
            stmt = stmt.where(MicroConcept.micro_concept_id == val_uuid)
        except ValueError:
            stmt = stmt.where(func.lower(MicroConcept.name) == clean.casefold())

        row = session.execute(stmt).first()
        if not row:
            return ConceptQuestionsResponse(
                status="not_found",
                concept_id=uuid.uuid4(),
                concept_name=clean,
                chapter_name="Unknown",
                total_questions=0,
                verified_questions_count=0,
                questions=[],
            )

        mc, ch = row

        # Query mapped questions
        q_stmt = (
            select(
                Question,
                QuestionMicroConcept.is_primary,
                PaperQuestion.question_number,
                ExamPaper.title,
                ExamSession.exam_year,
            )
            .join(QuestionMicroConcept, QuestionMicroConcept.question_id == Question.question_id)
            .join(PaperQuestion, PaperQuestion.question_id == Question.question_id)
            .join(ExamPaper, ExamPaper.paper_id == PaperQuestion.paper_id)
            .join(ExamSession, ExamSession.session_id == ExamPaper.session_id)
            .where(QuestionMicroConcept.micro_concept_id == mc.micro_concept_id)
            .order_by(ExamSession.exam_year.desc(), PaperQuestion.display_order.asc())
        )

        if only_verified:
            q_stmt = q_stmt.where(Question.validation_status == "verified")

        q_rows = session.execute(q_stmt).all()

        questions: list[QuestionTestingConceptItem] = []
        verified_count = 0
        for q, is_prim, q_no, paper_title, yr in q_rows:
            if q.validation_status == "verified":
                verified_count += 1

            stem_snippet = q.stem_markdown[:160].strip() + ("..." if len(q.stem_markdown) > 160 else "")
            questions.append(
                QuestionTestingConceptItem(
                    question_id=q.question_id,
                    question_number=str(q_no),
                    paper_title=paper_title,
                    exam_year=yr,
                    difficulty=q.difficulty,
                    is_primary=is_prim,
                    validation_status=q.validation_status,
                    stem_preview=stem_snippet,
                )
            )

        return ConceptQuestionsResponse(
            status="success",
            concept_id=mc.micro_concept_id,
            concept_name=mc.name,
            chapter_name=ch.name,
            total_questions=len(questions),
            verified_questions_count=verified_count,
            questions=questions,
        )

    def get_interconnected_topics(
        self,
        session: Session,
        subject: str | None = None,
    ) -> InterconnectedTopicsResponse:
        """Query: Which topics/chapters are interconnected?"""
        self.build_graph(session)

        # Cross-chapter edges in the concept relationships
        query = (
            select(
                cr.description,
                ch_src.name.label("source_chapter"),
                ch_tgt.name.label("target_chapter"),
                s.name.label("subject"),
                mc_src.name.label("source_concept"),
                mc_tgt.name.label("target_concept"),
            )
            .join(MicroConcept.cr_source, isouter=False) if False else None
        )

        raw_bridges = session.execute(
            text(
                """
                SELECT
                    ch_src.name AS source_chapter,
                    ch_tgt.name AS target_chapter,
                    s.name AS subject,
                    mc_src.name AS source_concept,
                    mc_tgt.name AS target_concept,
                    cr.description
                FROM exam_data.concept_relationships cr
                JOIN exam_data.micro_concepts mc_src ON mc_src.micro_concept_id = cr.source_concept_id
                JOIN exam_data.micro_concepts mc_tgt ON mc_tgt.micro_concept_id = cr.target_concept_id
                JOIN exam_data.chapters ch_src ON ch_src.chapter_id = mc_src.chapter_id
                JOIN exam_data.chapters ch_tgt ON ch_tgt.chapter_id = mc_tgt.chapter_id
                JOIN exam_data.subjects s ON s.subject_id = ch_src.subject_id
                WHERE cr.is_cross_chapter = TRUE
                ORDER BY s.name, ch_src.name, ch_tgt.name
                """
            )
        ).all()

        clean_subj = subject.strip().casefold() if subject and subject.strip() else None

        bridges: list[TopicInterconnectionBridge] = []
        topic_connections: dict[str, dict[str, Any]] = {}

        for src_ch, tgt_ch, subj_name, src_c, tgt_c, desc in raw_bridges:
            if clean_subj and subj_name.casefold() != clean_subj:
                continue

            bridges.append(
                TopicInterconnectionBridge(
                    source_chapter=src_ch,
                    target_chapter=tgt_ch,
                    subject=subj_name,
                    connecting_prerequisite=src_c,
                    target_concept=tgt_c,
                    description=desc,
                )
            )

            # Record connections for src_ch
            src_entry = topic_connections.setdefault(
                src_ch,
                {"subject": subj_name, "inbound": set(), "outbound": set()},
            )
            src_entry["outbound"].add(tgt_ch)

            # Record connections for tgt_ch
            tgt_entry = topic_connections.setdefault(
                tgt_ch,
                {"subject": subj_name, "inbound": set(), "outbound": set()},
            )
            tgt_entry["inbound"].add(src_ch)

        items: list[TopicInterconnectionItem] = []
        for ch_name, data in topic_connections.items():
            deg = len(data["inbound"]) + len(data["outbound"])
            items.append(
                TopicInterconnectionItem(
                    chapter_name=ch_name,
                    subject_name=data["subject"],
                    interconnection_degree=deg,
                    inbound_dependencies=sorted(data["inbound"]),
                    outbound_dependents=sorted(data["outbound"]),
                )
            )

        items.sort(key=lambda x: (-x.interconnection_degree, x.chapter_name))

        return InterconnectedTopicsResponse(
            status="success",
            subject_filter=subject,
            total_interconnected_chapters=len(items),
            total_bridges=len(bridges),
            interconnected_topics=items,
            bridges=bridges,
        )

    def get_foundational_learning_path(
        self,
        session: Session,
        target_concept_or_chapter: str,
    ) -> RevisionPathResponse:
        """Query: Which foundational concepts should a student revise first?

        Performs a topological sort on the prerequisite subgraph so concepts
        with zero prerequisites (foundational bases) appear first.
        """
        self.build_graph(session)
        clean = target_concept_or_chapter.strip()

        # Step 1: Identify target node (either concept or chapter)
        target_concept_ids: list[str] = []
        target_type: str = "concept"

        # Check concept first
        for nid, data in self._graph.nodes(data=True):
            if data.get("node_type") == "concept":
                if str(data.get("raw_id")) == clean or data.get("label", "").casefold() == clean.casefold():
                    target_concept_ids.append(nid)
                    target_type = "concept"
                    break

        # Check chapter if not a concept
        if not target_concept_ids:
            for nid, data in self._graph.nodes(data=True):
                if data.get("node_type") == "chapter":
                    if str(data.get("raw_id")) == clean or data.get("label", "").casefold() == clean.casefold():
                        target_type = "chapter"
                        # Collect all concepts in chapter
                        target_concept_ids = [
                            c_id
                            for c_id, c_data in self._graph.nodes(data=True)
                            if c_data.get("node_type") == "concept" and c_data.get("chapter_id") == nid
                        ]
                        break

        if not target_concept_ids:
            return RevisionPathResponse(
                status="not_found",
                target_node=clean,
                target_type="concept",
                total_revision_concepts=0,
                ordered_concept_names=[],
                stages=[],
                topological_explanation=f"Target '{clean}' was not found in knowledge graph.",
            )

        # Step 2: Extract all ancestors for the target concepts
        required_nodes: set[str] = set(target_concept_ids)
        for tid in target_concept_ids:
            if tid in self._prereq_dag:
                required_nodes.update(nx.ancestors(self._prereq_dag, tid))

        # Step 3: Induced subgraph & topological sort
        subgraph = self._prereq_dag.subgraph(required_nodes)

        # Check for cycles
        if not nx.is_directed_acyclic_graph(subgraph):
            cycle = nx.find_cycle(subgraph)
            return RevisionPathResponse(
                status="cycle_detected",
                target_node=clean,
                target_type=target_type,  # type: ignore
                total_revision_concepts=len(required_nodes),
                ordered_concept_names=[],
                stages=[],
                topological_explanation=f"Circular dependency detected: {cycle}",
            )

        topological_order = list(nx.topological_sort(subgraph))

        # Step 4: Group into 3 pedagogical stages:
        # Stage 1: In-degree 0 in subgraph (Foundational Prerequisites)
        # Stage 2: Intermediate Bridges (in-degree > 0 and not in target concepts)
        # Stage 3: Target Concepts
        stage1_nodes: list[str] = []
        stage2_nodes: list[str] = []
        stage3_nodes: list[str] = []

        target_set = set(target_concept_ids)
        for nid in topological_order:
            if nid in target_set:
                stage3_nodes.append(nid)
            elif subgraph.in_degree(nid) == 0:
                stage1_nodes.append(nid)
            else:
                stage2_nodes.append(nid)

        def _node_to_item(nid: str) -> ConceptItem:
            d = self._graph.nodes[nid]
            ch_d = self._graph.nodes.get(d.get("chapter_id"), {})
            ch_name = ch_d.get("label", "Unknown")
            subj_name = self._graph.nodes.get(ch_d.get("subject_id"), {}).get("label", "Unknown")
            q_cnt = sum(1 for u, _, ed in self._graph.in_edges(nid, data=True) if ed.get("relationship") == "TESTS")
            return ConceptItem(
                concept_id=d["raw_id"],
                name=d["label"],
                chapter_name=ch_name,
                subject_name=subj_name,
                tested_by_questions_count=q_cnt,
            )

        stages: list[RevisionStageItem] = []
        if stage1_nodes:
            stages.append(
                RevisionStageItem(
                    stage_order=1,
                    stage_title="Stage 1: Foundational Prerequisites (Master First)",
                    concepts=[_node_to_item(nid) for nid in stage1_nodes],
                )
            )
        if stage2_nodes:
            stages.append(
                RevisionStageItem(
                    stage_order=2,
                    stage_title="Stage 2: Intermediate Concepts (Bridge Principles)",
                    concepts=[_node_to_item(nid) for nid in stage2_nodes],
                )
            )
        if stage3_nodes:
            stages.append(
                RevisionStageItem(
                    stage_order=3,
                    stage_title="Stage 3: Target Syllabus Concepts (Final Application)",
                    concepts=[_node_to_item(nid) for nid in stage3_nodes],
                )
            )

        ordered_names = [self._graph.nodes[nid]["label"] for nid in topological_order]
        explanation = (
            f"Topological prerequisite sort identified {len(topological_order)} concept dependencies. "
            f"Foundational concepts with zero prerequisites must be reviewed in Stage 1 before advancing "
            f"to Stage 2 bridges and Stage 3 targets."
        )

        return RevisionPathResponse(
            status="success",
            target_node=clean,
            target_type=target_type,  # type: ignore
            total_revision_concepts=len(topological_order),
            ordered_concept_names=ordered_names,
            stages=stages,
            topological_explanation=explanation,
        )

    def validate_graph(self, session: Session) -> GraphValidationResponse:
        """Verify relationship integrity, cycles, orphan concepts, and question coverage."""
        self.build_graph(session, refresh=True)

        # 1. Cycle detection on prerequisite graph
        cycles = list(nx.simple_cycles(self._prereq_dag))
        cycle_names = [
            [self._graph.nodes[n]["label"] for n in cycle]
            for cycle in cycles
        ]
        is_dag = len(cycles) == 0

        # 2. Orphan concepts (degree 0 in prerequisite graph)
        concept_nodes = [
            n for n, d in self._graph.nodes(data=True) if d.get("node_type") == "concept"
        ]
        orphans: list[str] = []
        for cn in concept_nodes:
            if self._prereq_dag.in_degree(cn) == 0 and self._prereq_dag.out_degree(cn) == 0:
                orphans.append(self._graph.nodes[cn]["label"])

        # 3. Question mappings audit
        total_q = session.execute(select(func.count(Question.question_id))).scalar() or 0
        mapped_q = session.execute(
            select(func.count(func.distinct(QuestionMicroConcept.question_id)))
        ).scalar() or 0
        unmapped_q = total_q - mapped_q

        status = "healthy" if is_dag and len(orphans) < 15 else "review_recommended"

        return GraphValidationResponse(
            is_valid_dag=is_dag,
            cycles_detected=cycle_names,
            total_concepts=len(concept_nodes),
            orphan_concepts_count=len(orphans),
            orphan_concepts=sorted(orphans)[:20],  # sample first 20
            mapped_questions_count=mapped_q,
            unmapped_questions_count=unmapped_q,
            uncertain_mappings_flagged=unmapped_q,  # All unmapped questions are flagged for review
            validation_status=status,
        )

    def get_graph_overview(self, session: Session) -> KnowledgeGraphOverviewResponse:
        """Return headline topology metrics and schema summary."""
        g = self.build_graph(session)

        nodes_by_type: dict[str, int] = {}
        for _, d in g.nodes(data=True):
            nt = d.get("node_type", "unknown")
            nodes_by_type[nt] = nodes_by_type.get(nt, 0) + 1

        edges_by_type: dict[str, int] = {}
        for _, _, ed in g.edges(data=True):
            et = ed.get("relationship", "unknown")
            edges_by_type[et] = edges_by_type.get(et, 0) + 1

        density = round(nx.density(g), 5)
        # Undirected view for connected components count
        ug = g.to_undirected()
        components_cnt = nx.number_connected_components(ug)

        return KnowledgeGraphOverviewResponse(
            status="success",
            total_nodes=g.number_of_nodes(),
            total_edges=g.number_of_edges(),
            nodes_by_type=nodes_by_type,
            edges_by_type=edges_by_type,
            graph_density=density,
            connected_components_count=components_cnt,
        )
