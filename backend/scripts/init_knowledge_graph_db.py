"""Database schema initialization and seed script for the Syllabus Knowledge Graph."""

from __future__ import annotations

import sys
from pathlib import Path

# Add backend directory to path
backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from decimal import Decimal
import uuid
from sqlalchemy import text
from app.db.session import get_engine

DDL_SQL = """
-- 1. Topics table (Chapter CONTAINS Topic, Topic CONTAINS Concept)
CREATE TABLE IF NOT EXISTS exam_data.topics (
    topic_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    chapter_id UUID NOT NULL REFERENCES exam_data.chapters(chapter_id) ON DELETE RESTRICT,
    name TEXT NOT NULL,
    display_order SMALLINT NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_topics_chapter_name UNIQUE (chapter_id, name)
);

CREATE INDEX IF NOT EXISTS idx_topics_chapter ON exam_data.topics(chapter_id);

-- Optional topic_id on micro_concepts if not present
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'exam_data' AND table_name = 'micro_concepts' AND column_name = 'topic_id'
    ) THEN
        ALTER TABLE exam_data.micro_concepts
        ADD COLUMN topic_id UUID NULL REFERENCES exam_data.topics(topic_id) ON DELETE SET NULL;
        CREATE INDEX idx_micro_concepts_topic ON exam_data.micro_concepts(topic_id);
    END IF;
END $$;

-- 2. Concept Relationships (Concept PREREQUISITE_OF Concept, Concept RELATED_TO Concept)
CREATE TABLE IF NOT EXISTS exam_data.concept_relationships (
    relationship_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_concept_id UUID NOT NULL REFERENCES exam_data.micro_concepts(micro_concept_id) ON DELETE CASCADE,
    target_concept_id UUID NOT NULL REFERENCES exam_data.micro_concepts(micro_concept_id) ON DELETE CASCADE,
    relationship_type VARCHAR(32) NOT NULL, -- 'prerequisite_of', 'related_to'
    weight NUMERIC(3, 2) NOT NULL DEFAULT 1.00,
    description TEXT NULL,
    is_cross_chapter BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT chk_no_self_rel CHECK (source_concept_id <> target_concept_id),
    CONSTRAINT uq_concept_relationships_edge UNIQUE (source_concept_id, target_concept_id, relationship_type)
);

CREATE INDEX IF NOT EXISTS idx_concept_rel_source ON exam_data.concept_relationships(source_concept_id);
CREATE INDEX IF NOT EXISTS idx_concept_rel_target ON exam_data.concept_relationships(target_concept_id);

-- 3. Topic / Chapter Interconnection Relationships (Chapter INTERCONNECTED_WITH Chapter)
CREATE TABLE IF NOT EXISTS exam_data.topic_relationships (
    relationship_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_chapter_id UUID NOT NULL REFERENCES exam_data.chapters(chapter_id) ON DELETE CASCADE,
    target_chapter_id UUID NOT NULL REFERENCES exam_data.chapters(chapter_id) ON DELETE CASCADE,
    relationship_type VARCHAR(32) NOT NULL DEFAULT 'depends_on', -- 'depends_on', 'connected_to'
    description TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT chk_no_self_topic_rel CHECK (source_chapter_id <> target_chapter_id),
    CONSTRAINT uq_topic_relationships_edge UNIQUE (source_chapter_id, target_chapter_id, relationship_type)
);

CREATE INDEX IF NOT EXISTS idx_topic_rel_source ON exam_data.topic_relationships(source_chapter_id);
CREATE INDEX IF NOT EXISTS idx_topic_rel_target ON exam_data.topic_relationships(target_chapter_id);
"""

# Prerequisite definitions: (source_concept_name, target_concept_name, is_cross_chapter, description)
PREREQUISITES_SEED = [
    # Physics
    ("SI Units and Dimensional Analysis", "Motion in a Straight Line", False, "Kinematics units and dimensional checks"),
    ("Motion in a Straight Line", "Projectile Motion and Relative Velocity", False, "1D kinematics foundation for 2D vectors"),
    ("Projectile Motion and Relative Velocity", "Newton's Laws and Conservation of Momentum", True, "Acceleration and kinematics required for Newton's laws"),
    ("Newton's Laws and Conservation of Momentum", "Static and Kinetic Friction", False, "Friction as a contact force in Newton's equations"),
    ("Static and Kinetic Friction", "Circular Motion Dynamics", False, "Centripetal force analysis requires friction models"),
    ("Newton's Laws and Conservation of Momentum", "Work-Energy Theorem", True, "Force integration to derive kinetic energy"),
    ("Work-Energy Theorem", "Elastic and Inelastic Collisions", False, "Conservation of momentum and kinetic energy"),
    ("Work-Energy Theorem", "Moment of Inertia and Torque", True, "Rotational kinetic energy and work in rotation"),
    ("Moment of Inertia and Torque", "Conservation of Angular Momentum", False, "Rotational dynamics conservation laws"),
    ("Work-Energy Theorem", "Universal Law of Gravitation and Acceleration Due to Gravity", True, "Gravitational potential energy derivation"),
    ("Universal Law of Gravitation and Acceleration Due to Gravity", "Kepler's Laws and Satellite Motion", False, "Orbital mechanics and centripetal gravitational equilibrium"),
    ("Ideal Gas Equation and RMS Speed", "Degrees of Freedom and Law of Equipartition of Energy", False, "Equipartition theorem built on kinetic theory of gases"),
    ("Degrees of Freedom and Law of Equipartition of Energy", "First Law of Thermodynamics and Thermodynamic Processes", True, "Internal energy calculation requires degrees of freedom"),
    ("First Law of Thermodynamics and Thermodynamic Processes", "Second Law of Thermodynamics and Carnot Engine", False, "Heat engines and entropy built on first law heat-work equivalence"),
    ("Simple Harmonic Motion", "Wave Motion and Superposition of Mechanical Waves", False, "Wave motion as spatial propagation of SHM"),
    ("Coulomb's Law and Electric Field", "Electric Flux and Gauss's Law", False, "Gauss's law as integral form of Coulomb's field"),
    ("Coulomb's Law and Electric Field", "Electric Potential and Capacitance", False, "Potential as path integral of electric field"),
    ("Electric Potential and Capacitance", "Ohm's Law and Kirchhoff's Rules", True, "Potential difference drives electric current"),
    ("Ohm's Law and Kirchhoff's Rules", "Electrical Resistance and Resistivity", False, "Microscopic Ohm's law and resistivity formula"),
    ("Electrical Resistance and Resistivity", "Wheatstone Bridge and Equivalent Resistance", False, "Bridge network analysis using resistor combinations"),
    ("Ohm's Law and Kirchhoff's Rules", "Biot-Savart Law and Ampere's Law", True, "Current flowing through conductors creates magnetic field"),
    ("Biot-Savart Law and Ampere's Law", "Force on a Moving Charge and Current-Carrying Conductor", False, "Lorentz force and magnetic interaction"),
    ("Force on a Moving Charge and Current-Carrying Conductor", "Magnetic Properties of Materials", False, "Microscopic magnetic dipoles and hysteresis"),
    ("Biot-Savart Law and Ampere's Law", "Faraday's Law and Lenz's Law", True, "Changing magnetic flux induces EMF"),
    ("Faraday's Law and Lenz's Law", "Self and Mutual Inductance", False, "Inductance as geometric constant in Faraday's law"),
    ("Self and Mutual Inductance", "AC Circuits, Impedance and Phasor Diagrams", False, "Inductive reactance in alternating current"),
    ("AC Circuits, Impedance and Phasor Diagrams", "Resonance in LCR Circuits and Power Factor", False, "LCR impedance minimization at resonance"),
    ("Faraday's Law and Lenz's Law", "Displacement Current and Characteristics of EM Waves", True, "Maxwell-Ampere law and electromagnetic wave propagation"),
    ("Displacement Current and Characteristics of EM Waves", "Electromagnetic Spectrum", False, "Frequency and wavelength distribution of EM waves"),
    ("Reflection and Refraction of Light", "Total Internal Reflection and Critical Angle", False, "Snell's law at boundary for critical angle"),
    ("Reflection and Refraction of Light", "Refraction and Dispersion Through a Prism", False, "Refractive index and prism angle deviations"),
    ("Wave Motion and Superposition of Mechanical Waves", "Interference and Superposition of Light Waves", True, "Superposition principle generalized to optical wavefronts"),
    ("Interference and Superposition of Light Waves", "Diffraction and Polarization of Light", False, "Wave nature of light and Huygens principle"),
    ("Displacement Current and Characteristics of EM Waves", "Photoelectric Effect and Einstein's Photoelectric Equation", True, "Photon energy and radiation quantum nature"),
    ("Photoelectric Effect and Einstein's Photoelectric Equation", "Matter Waves and de Broglie Wavelength", False, "Wave-particle duality extended to matter"),
    ("Matter Waves and de Broglie Wavelength", "Bohr Model and Atomic Spectral Transitions", False, "Bohr quantization condition explained by de Broglie standing waves"),
    ("Bohr Model and Atomic Spectral Transitions", "Nuclear Binding Energy and Radioactivity", False, "Nuclear structure following atomic energy level concepts"),
    ("Bohr Model and Atomic Spectral Transitions", "Semiconductor Diodes and I-V Characteristics", True, "Band theory of solids derived from atomic energy levels"),
    ("Semiconductor Diodes and I-V Characteristics", "Logic Gates", False, "Binary logic switches implemented using diode and transistor gates"),

    # Mathematics
    ("Types of Relations and Functions", "Composition of Functions and Invertible Functions", False, "Bijective relations required for function inversion"),
    ("Composition of Functions and Invertible Functions", "Limits and Continuity of Functions", True, "Function evaluation and neighborhoods for limits"),
    ("Limits and Continuity of Functions", "Differentiation and Applications of Derivatives", False, "Derivative defined as limit of difference quotient"),
    ("Differentiation and Applications of Derivatives", "Indefinite and Definite Integrals", True, "Fundamental Theorem of Calculus: integration as reverse differentiation"),
    ("Indefinite and Definite Integrals", "Area Under Curves", False, "Definite integral as Riemann sum area"),
    ("Indefinite and Definite Integrals", "Order, Degree and Solution of Differential Equations", True, "Solving differential equations requires integration techniques"),
    ("Algebra of Complex Numbers and Argand Plane", "Roots of Quadratic Equations", False, "Complex conjugates and imaginary roots of negative discriminant quadratics"),
    ("Fundamental Principle of Counting", "Permutations and Combinations", False, "Product rule forms basis of nPr and nCr formulas"),
    ("Permutations and Combinations", "General and Middle Terms in Binomial Expansion", True, "Binomial coefficients defined as nCr"),
    ("Permutations and Combinations", "Conditional Probability and Bayes' Theorem", True, "Sample space counting using combinatorial choices"),
    ("Arithmetic and Geometric Progressions", "Indefinite and Definite Integrals", True, "Infinite series sums and Riemann integration bounds"),
    ("Straight Lines and Circles", "Conic Sections: Parabola, Ellipse and Hyperbola", False, "Focus-directrix locus extends circle definition"),
    ("Scalar and Vector Products", "Direction Cosines, Lines and Planes in 3D", True, "Dot and cross products define normal vectors to 3D planes"),
    ("Matrix Operations and Inverse of a Matrix", "Properties of Determinants and System of Linear Equations", False, "Cramer's rule and matrix inversion for linear systems"),

    # Chemistry
    ("Mole Concept and Stoichiometry", "Concentration Terms", False, "Molarity and molality defined via moles and volume/mass"),
    ("Concentration Terms", "Colligative Properties and Raoult's Law", True, "Vapour pressure lowering directly proportional to mole fraction"),
    ("Colligative Properties and Raoult's Law", "Van't Hoff Factor", False, "Correction factor for association and dissociation in colligative equations"),
    ("Bohr Model and Quantum Numbers", "Electronic Configuration of Atoms", False, "Aufbau and Pauli principles based on quantum numbers"),
    ("Electronic Configuration of Atoms", "VSEPR Theory and Hybridization", True, "Valence shell electrons determine molecular geometry"),
    ("VSEPR Theory and Hybridization", "Molecular Orbital Theory", False, "LCAO molecular orbital overlaps follow hybridization geometries"),
    ("Hess's Law", "Enthalpy, Entropy and Gibbs Free Energy", False, "Enthalpy of reaction summation leads to free energy criteria"),
    ("Enthalpy, Entropy and Gibbs Free Energy", "Chemical Equilibrium and Le Chatelier's Principle", True, "Delta G = -RT ln K relationship between thermodynamics and equilibrium"),
    ("Chemical Equilibrium and Le Chatelier's Principle", "Ionic Equilibrium, pH and Buffer Solutions", False, "Equilibrium constant applied to weak acid/base dissociation"),
    ("Rate Law, Order and Molecularity", "Arrhenius Equation and Activation Energy", False, "Rate constant temperature dependence"),
    ("Electrolytic Conductance and Faraday's Laws", "Nernst Equation and EMF of Galvanic Cells", False, "Cell potential and non-standard conditions"),
    ("Electronic Effects and Reaction Intermediates", "Stereoisomerism and Conformations", False, "Steric hindrance and optical activity of carbon centers"),
    ("Electronic Effects and Reaction Intermediates", "Alkanes, Alkenes and Alkynes", True, "Electrophilic addition driven by carbocation stability"),
    ("Alkanes, Alkenes and Alkynes", "Aromatic Hydrocarbons and Electrophilic Substitution", False, "Aromatic resonance stability and electrophilic aromatic attack"),
    ("Alkanes, Alkenes and Alkynes", "Alcohols, Phenols and Ethers", True, "Hydration of alkenes to synthesize alcohols"),
    ("Alcohols, Phenols and Ethers", "Aldehydes, Ketones and Carboxylic Acids", False, "Oxidation of primary/secondary alcohols"),
    ("Aldehydes, Ketones and Carboxylic Acids", "Amines and Diazonium Salts", True, "Reductive amination and Hoffmann bromamide synthesis"),
    ("VSEPR Theory and Hybridization", "Werner's Theory and IUPAC Nomenclature", True, "Coordination geometry and ligand hybridization"),
    ("Werner's Theory and IUPAC Nomenclature", "Crystal Field Theory and Isomerism", False, "d-orbital splitting and geometric/optical isomerism in complexes"),
]

# Thematic RELATED_TO associations: (concept_1, concept_2, description)
RELATED_TO_SEED = [
    ("Photoelectric Effect and Einstein's Photoelectric Equation", "Bohr Model and Quantum Numbers", "Quantum nature of light and discrete atomic photon absorption"),
    ("Newton's Laws and Conservation of Momentum", "Conservation of Angular Momentum", "Linear and angular momentum conservation parallels"),
    ("Biot-Savart Law and Ampere's Law", "Coulomb's Law and Electric Field", "Inverse-square fields of stationary charges vs moving currents"),
    ("Chemical Equilibrium and Le Chatelier's Principle", "Nernst Equation and EMF of Galvanic Cells", "Equilibrium constant K and standard reduction potential E0"),
    ("First Law of Thermodynamics and Thermodynamic Processes", "Chemical Thermodynamics", "Physical vs chemical heat-work balance"),
    ("Scalar and Vector Products", "Force on a Moving Charge and Current-Carrying Conductor", "Cross product v x B determining Lorentz force direction"),
]


def init_and_seed_knowledge_graph() -> None:
    """Run DDL and seed syllabus edges into PostgreSQL."""
    engine = get_engine()
    with engine.begin() as conn:
        print("Executing Knowledge Graph DDL...")
        conn.execute(text(DDL_SQL))
        print("DDL executed successfully.")

        # Seed topics for chapters that don't have topics yet
        chap_rows = conn.execute(text("SELECT chapter_id, name FROM exam_data.chapters")).fetchall()
        print(f"Auditing topics across {len(chap_rows)} chapters...")
        for chap_id, chap_name in chap_rows:
            conn.execute(
                text(
                    """
                    INSERT INTO exam_data.topics (topic_id, chapter_id, name, display_order)
                    VALUES (:tid, :cid, :name, 1)
                    ON CONFLICT (chapter_id, name) DO NOTHING
                    """
                ),
                {"tid": str(uuid.uuid4()), "cid": str(chap_id), "name": f"Core {chap_name}"},
            )

        # Map micro_concepts to topics if topic_id is NULL
        conn.execute(
            text(
                """
                UPDATE exam_data.micro_concepts mc
                SET topic_id = t.topic_id
                FROM exam_data.topics t
                WHERE mc.chapter_id = t.chapter_id AND mc.topic_id IS NULL
                """
            )
        )

        # Lookup micro_concept_ids by name
        mc_map = {}
        for r in conn.execute(text("SELECT micro_concept_id, name FROM exam_data.micro_concepts")).fetchall():
            mc_map[r[1].strip().lower()] = r[0]

        print(f"Loaded {len(mc_map)} concept IDs for edge generation.")

        # Seed PREREQUISITE_OF edges
        prereq_inserted = 0
        for src_name, tgt_name, is_cross, desc in PREREQUISITES_SEED:
            s_id = mc_map.get(src_name.strip().lower())
            t_id = mc_map.get(tgt_name.strip().lower())
            if s_id and t_id:
                conn.execute(
                    text(
                        """
                        INSERT INTO exam_data.concept_relationships
                            (relationship_id, source_concept_id, target_concept_id, relationship_type, weight, description, is_cross_chapter)
                        VALUES
                            (:rid, :sid, :tid, 'prerequisite_of', 1.00, :desc, :is_cross)
                        ON CONFLICT (source_concept_id, target_concept_id, relationship_type) DO UPDATE
                            SET description = EXCLUDED.description, is_cross_chapter = EXCLUDED.is_cross_chapter
                        """
                    ),
                    {
                        "rid": str(uuid.uuid4()),
                        "sid": str(s_id),
                        "tid": str(t_id),
                        "desc": desc,
                        "is_cross": is_cross,
                    },
                )
                prereq_inserted += 1
            else:
                missing = []
                if not s_id:
                    missing.append(f"source '{src_name}'")
                if not t_id:
                    missing.append(f"target '{tgt_name}'")
                print(f"Notice: skipped prerequisite edge: missing {', '.join(missing)}")

        print(f"Inserted/updated {prereq_inserted} PREREQUISITE_OF edges.")

        # Seed RELATED_TO edges (bi-directional)
        rel_inserted = 0
        for c1_name, c2_name, desc in RELATED_TO_SEED:
            id1 = mc_map.get(c1_name.strip().lower())
            id2 = mc_map.get(c2_name.strip().lower())
            if id1 and id2:
                # Add edge id1 -> id2
                conn.execute(
                    text(
                        """
                        INSERT INTO exam_data.concept_relationships
                            (relationship_id, source_concept_id, target_concept_id, relationship_type, weight, description, is_cross_chapter)
                        VALUES
                            (:rid, :sid, :tid, 'related_to', 0.80, :desc, TRUE)
                        ON CONFLICT (source_concept_id, target_concept_id, relationship_type) DO NOTHING
                        """
                    ),
                    {"rid": str(uuid.uuid4()), "sid": str(id1), "tid": str(id2), "desc": desc},
                )
                # Add symmetric edge id2 -> id1
                conn.execute(
                    text(
                        """
                        INSERT INTO exam_data.concept_relationships
                            (relationship_id, source_concept_id, target_concept_id, relationship_type, weight, description, is_cross_chapter)
                        VALUES
                            (:rid, :sid, :tid, 'related_to', 0.80, :desc, TRUE)
                        ON CONFLICT (source_concept_id, target_concept_id, relationship_type) DO NOTHING
                        """
                    ),
                    {"rid": str(uuid.uuid4()), "sid": str(id2), "tid": str(id1), "desc": desc},
                )
                rel_inserted += 2

        print(f"Inserted/updated {rel_inserted} RELATED_TO edges.")

        # Seed topic / chapter interconnections based on cross-chapter concept edges
        conn.execute(
            text(
                """
                INSERT INTO exam_data.topic_relationships (relationship_id, source_chapter_id, target_chapter_id, relationship_type, description)
                SELECT
                    gen_random_uuid(),
                    mc_src.chapter_id,
                    mc_tgt.chapter_id,
                    'depends_on',
                    'Cross-chapter concept prerequisite linkage'
                FROM exam_data.concept_relationships cr
                JOIN exam_data.micro_concepts mc_src ON mc_src.micro_concept_id = cr.source_concept_id
                JOIN exam_data.micro_concepts mc_tgt ON mc_tgt.micro_concept_id = cr.target_concept_id
                WHERE cr.relationship_type = 'prerequisite_of' AND mc_src.chapter_id <> mc_tgt.chapter_id
                ON CONFLICT (source_chapter_id, target_chapter_id, relationship_type) DO NOTHING
                """
            )
        )

        edge_cnt = conn.execute(text("SELECT count(*) FROM exam_data.concept_relationships")).scalar()
        topic_rel_cnt = conn.execute(text("SELECT count(*) FROM exam_data.topic_relationships")).scalar()
        topic_cnt = conn.execute(text("SELECT count(*) FROM exam_data.topics")).scalar()
        print(f"Database Knowledge Graph Ready: {topic_cnt} Topics, {edge_cnt} Concept Edges, {topic_rel_cnt} Topic Bridges.")


if __name__ == "__main__":
    init_and_seed_knowledge_graph()
