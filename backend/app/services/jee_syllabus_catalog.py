"""Canonical NTA JEE (Main) Syllabus Catalog for Physics, Chemistry, and Mathematics.

Source: National Testing Agency (NTA) JEE (Main) Official Syllabus
Version: NTA-JEE-MAIN-2024-2025
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re

SYLLABUS_SOURCE = "National Testing Agency (NTA) JEE (Main) Official Information Bulletin"
SYLLABUS_VERSION = "NTA-JEE-MAIN-2024-2025"


@dataclass(frozen=True)
class MicroConceptSignature:
    """Multi-signal deterministic rule signature for a canonical micro-concept."""

    concept_name: str
    chapter_name: str
    subject_code: str
    # Signal 1: Technical multi-word phrases or domain anchors in the stem
    stem_patterns: tuple[re.Pattern[str], ...] = field(default_factory=tuple)
    # Signal 2: Mathematical / LaTeX formula or symbol patterns in stem or options
    formula_patterns: tuple[re.Pattern[str], ...] = field(default_factory=tuple)
    # Signal 3: Supporting domain terms in MCQ options
    option_patterns: tuple[re.Pattern[str], ...] = field(default_factory=tuple)
    # Signal 4: Supporting domain terms in explanation or Critic reasoning
    reasoning_patterns: tuple[re.Pattern[str], ...] = field(default_factory=tuple)


# Canonical Subject -> Chapter -> Micro-Concepts hierarchy (Official NTA JEE Main units)
CANONICAL_JEE_SYLLABUS: dict[str, dict[str, tuple[str, ...]]] = {
    "Physics": {
        "Physics and Measurement": (
            "SI Units and Dimensional Analysis",
            "Significant Figures and Error Analysis",
        ),
        "Kinematics": (
            "Motion in a Straight Line",
            "Projectile Motion and Relative Velocity",
        ),
        "Laws of Motion": (
            "Newton's Laws and Conservation of Momentum",
            "Static and Kinetic Friction",
            "Circular Motion Dynamics",
        ),
        "Work, Energy and Power": (
            "Work-Energy Theorem",
            "Elastic and Inelastic Collisions",
        ),
        "Rotational Motion": (
            "Moment of Inertia and Torque",
            "Conservation of Angular Momentum",
        ),
        "Gravitation": (
            "Universal Law of Gravitation and Acceleration Due to Gravity",
            "Kepler's Laws and Satellite Motion",
        ),
        "Properties of Solids and Liquids": (
            "Elasticity and Hooke's Law",
            "Fluid Pressure, Viscosity and Surface Tension",
        ),
        "Thermodynamics": (
            "First Law of Thermodynamics and Thermodynamic Processes",
            "Second Law of Thermodynamics and Carnot Engine",
        ),
        "Kinetic Theory of Gases": (
            "Ideal Gas Equation and RMS Speed",
            "Degrees of Freedom and Law of Equipartition of Energy",
        ),
        "Oscillations and Waves": (
            "Simple Harmonic Motion",
            "Wave Motion and Superposition of Mechanical Waves",
        ),
        "Electrostatics": (
            "Coulomb's Law and Electric Field",
            "Electric Flux and Gauss's Law",
            "Electric Potential and Capacitance",
        ),
        "Current Electricity": (
            "Electrical Resistance and Resistivity",
            "Ohm's Law and Kirchhoff's Rules",
            "Wheatstone Bridge and Equivalent Resistance",
        ),
        "Magnetic Effects of Current and Magnetism": (
            "Biot-Savart Law and Ampere's Law",
            "Force on a Moving Charge and Current-Carrying Conductor",
            "Magnetic Properties of Materials",
        ),
        "Electromagnetic Induction and Alternating Currents": (
            "Faraday's Law and Lenz's Law",
            "Self and Mutual Inductance",
            "AC Circuits, Impedance and Phasor Diagrams",
            "Resonance in LCR Circuits and Power Factor",
        ),
        "Electromagnetic Waves": (
            "Displacement Current and Characteristics of EM Waves",
            "Electromagnetic Spectrum",
        ),
        "Optics": (
            "Reflection and Refraction of Light",
            "Total Internal Reflection and Critical Angle",
            "Refraction and Dispersion Through a Prism",
            "Interference and Superposition of Light Waves",
            "Diffraction and Polarization of Light",
        ),
        "Dual Nature of Matter and Radiation": (
            "Photoelectric Effect and Einstein's Photoelectric Equation",
            "Matter Waves and de Broglie Wavelength",
        ),
        "Atoms and Nuclei": (
            "Bohr Model and Atomic Spectral Transitions",
            "Nuclear Binding Energy and Radioactivity",
        ),
        "Electronic Devices": (
            "Semiconductor Diodes and I-V Characteristics",
            "Logic Gates",
        ),
    },
    "Chemistry": {
        "Some Basic Concepts in Chemistry": (
            "Mole Concept and Stoichiometry",
            "Concentration Terms",
        ),
        "Atomic Structure": (
            "Bohr Model and Quantum Numbers",
            "Electronic Configuration of Atoms",
        ),
        "Chemical Bonding and Molecular Structure": (
            "VSEPR Theory and Hybridization",
            "Molecular Orbital Theory",
        ),
        "Chemical Thermodynamics": (
            "Enthalpy, Entropy and Gibbs Free Energy",
            "Hess's Law",
        ),
        "Solutions": (
            "Colligative Properties and Raoult's Law",
            "Van't Hoff Factor",
        ),
        "Equilibrium": (
            "Chemical Equilibrium and Le Chatelier's Principle",
            "Ionic Equilibrium, pH and Buffer Solutions",
        ),
        "Redox Reactions and Electrochemistry": (
            "Nernst Equation and EMF of Galvanic Cells",
            "Electrolytic Conductance and Faraday's Laws",
        ),
        "Chemical Kinetics": (
            "Rate Law, Order and Molecularity",
            "Arrhenius Equation and Activation Energy",
        ),
        "Coordination Compounds": (
            "Werner's Theory and IUPAC Nomenclature",
            "Crystal Field Theory and Isomerism",
        ),
        "Some Basic Principles of Organic Chemistry": (
            "Electronic Effects and Reaction Intermediates",
            "Stereoisomerism and Conformations",
        ),
        "Hydrocarbons": (
            "Alkanes, Alkenes and Alkynes",
            "Aromatic Hydrocarbons and Electrophilic Substitution",
        ),
        "Organic Compounds Containing Oxygen": (
            "Alcohols, Phenols and Ethers",
            "Aldehydes, Ketones and Carboxylic Acids",
        ),
        "Organic Compounds Containing Nitrogen": (
            "Amines and Diazonium Salts",
        ),
    },
    "Mathematics": {
        "Sets, Relations and Functions": (
            "Types of Relations and Functions",
            "Composition of Functions and Invertible Functions",
        ),
        "Complex Numbers and Quadratic Equations": (
            "Algebra of Complex Numbers and Argand Plane",
            "Roots of Quadratic Equations",
        ),
        "Matrices and Determinants": (
            "Matrix Operations and Inverse of a Matrix",
            "Properties of Determinants and System of Linear Equations",
        ),
        "Permutations and Combinations": (
            "Fundamental Principle of Counting",
            "Permutations and Combinations",
        ),
        "Binomial Theorem and Its Simple Applications": (
            "General and Middle Terms in Binomial Expansion",
        ),
        "Sequence and Series": (
            "Arithmetic and Geometric Progressions",
        ),
        "Limit, Continuity and Differentiability": (
            "Limits and Continuity of Functions",
            "Differentiation and Applications of Derivatives",
        ),
        "Integral Calculus": (
            "Indefinite and Definite Integrals",
            "Area Under Curves",
        ),
        "Differential Equations": (
            "Order, Degree and Solution of Differential Equations",
        ),
        "Coordinate Geometry": (
            "Straight Lines and Circles",
            "Conic Sections: Parabola, Ellipse and Hyperbola",
        ),
        "Three Dimensional Geometry": (
            "Direction Cosines, Lines and Planes in 3D",
        ),
        "Vector Algebra": (
            "Scalar and Vector Products",
        ),
        "Statistics and Probability": (
            "Measures of Dispersion: Mean, Variance and Standard Deviation",
            "Conditional Probability and Bayes' Theorem",
        ),
        "Trigonometry": (
            "Trigonometric Identities and Inverse Trigonometric Functions",
        ),
    },
}


# Multi-signal deterministic rule signatures
DETERMINISTIC_SIGNATURES: tuple[MicroConceptSignature, ...] = (
    MicroConceptSignature(
        concept_name="Electrical Resistance and Resistivity",
        chapter_name="Current Electricity",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bresistivity\b", re.I),
            re.compile(r"\btotal\s+resistance\b|\bcopper\s+wire\b", re.I),
        ),
        formula_patterns=(
            re.compile(r"\\rho\b"),
            re.compile(r"\\frac\{\d+\\rho\s*ND\}\{d\^2\}"),
        ),
        option_patterns=(re.compile(r"\\rho\s*ND", re.I),),
        reasoning_patterns=(re.compile(r"R\s*=\s*(?:\\rho|\\frac\{\\rho)", re.I),),
    ),
    MicroConceptSignature(
        concept_name="AC Circuits, Impedance and Phasor Diagrams",
        chapter_name="Electromagnetic Induction and Alternating Currents",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bphasor\s+diagram\b", re.I),
            re.compile(r"\bAC\s+supply\b|\bAC\s+source\b", re.I),
        ),
        formula_patterns=(),
        option_patterns=(
            re.compile(r"\bimpedance\b", re.I),
            re.compile(r"\bfrequency\s+of\s+the\s+AC\s+source\b|\bDC\s+source\b", re.I),
        ),
        reasoning_patterns=(re.compile(r"\bphasor\b|\binductor\b|\bcapacitor\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Electromagnetic Spectrum",
        chapter_name="Electromagnetic Waves",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bradio\s+waves\b", re.I),
            re.compile(r"\bgamma\s+rays\b", re.I),
        ),
        formula_patterns=(re.compile(r"E\s*=\s*h\s*\*?\s*f", re.I),),
        option_patterns=(
            re.compile(r"\benergy\s+of\s+(?:gamma\s+rays|radio\s+waves)\b", re.I),
            re.compile(r"\bfrequency\s+of\s+the\s+radio\s+waves\b", re.I),
        ),
        reasoning_patterns=(re.compile(r"\belectromagnetic\s+spectrum\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Refraction and Dispersion Through a Prism",
        chapter_name="Optics",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bglass\s+prism\b|\bprism\s+has\s+internal\s+angles\b", re.I),
            re.compile(r"\bcritical\s+angle\b.*\bray\s+diagrams?\b", re.I),
        ),
        formula_patterns=(re.compile(r"45°|45\^\\circ"),),
        option_patterns=(re.compile(r"\[Diagram\s+[A-D]\]", re.I),),
        reasoning_patterns=(re.compile(r"\bray\s+diagram\b.*\bprism\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Total Internal Reflection and Critical Angle",
        chapter_name="Optics",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bcritical\s+angle\s+of\s+the\s+given\s+medium\b", re.I),
            re.compile(r"\bspeed\s+of\s+light\s+in\s+the\s+given\s+medium\b", re.I),
        ),
        formula_patterns=(
            re.compile(r"\\theta\b"),
            re.compile(r"c\s*\\sin\s*\\theta"),
        ),
        option_patterns=(re.compile(r"\\sin\s*\\theta"),),
        reasoning_patterns=(re.compile(r"\brefractive\s+index\b|\bsin\(theta\)\s*=\s*1/n\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Interference and Superposition of Light Waves",
        chapter_name="Optics",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bsuperposition\s+of\s+two\s+waves\b", re.I),
            re.compile(r"\bredistribution\s+of\s+energy\b", re.I),
        ),
        formula_patterns=(),
        option_patterns=(
            re.compile(r"\binterference\b", re.I),
            re.compile(r"\bdiffraction\b", re.I),
        ),
        reasoning_patterns=(re.compile(r"\bsuperimpose\b.*\bredistribution\s+of\s+energy\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Bohr Model and Atomic Spectral Transitions",
        chapter_name="Atoms and Nuclei",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\btransitions\s+corresponds\s+to\s+the\s+emission\b", re.I),
            re.compile(r"\bmaximum\s+wavelength\b|\b\d+(?:st|nd|rd|th)\s+orbit\b", re.I),
        ),
        formula_patterns=(re.compile(r"1/\d\*\*2|\b1/2\^2\b|\\Delta\s*E"),),
        option_patterns=(re.compile(r"\b(?:I|II|III|IV|V|VI)\b"),),
        reasoning_patterns=(
            re.compile(r"\benergy\s+level\b|\bemission\s+transitions\b", re.I),
        ),
    ),
    MicroConceptSignature(
        concept_name="Electric Flux and Gauss's Law",
        chapter_name="Electrostatics",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\belectric\s+flux\b", re.I),
            re.compile(r"\bclosed\s+surface\b|\bgauss(?:'s)?\s+law\b", re.I),
        ),
        formula_patterns=(re.compile(r"\\Phi\b|\\varepsilon_0\b"),),
        option_patterns=(re.compile(r"\bflux\b|\bcharge\b", re.I),),
        reasoning_patterns=(re.compile(r"\bgauss\b", re.I),),
    ),
)


def is_canonical_chapter(subject_name: str, chapter_name: str | None) -> bool:
    if not chapter_name:
        return False
    chapters = CANONICAL_JEE_SYLLABUS.get(subject_name, {})
    return chapter_name in chapters


def is_canonical_micro_concept(
    subject_name: str, chapter_name: str | None, concept_name: str | None
) -> bool:
    if not chapter_name or not concept_name:
        return False
    concepts = CANONICAL_JEE_SYLLABUS.get(subject_name, {}).get(chapter_name, ())
    return concept_name in concepts
