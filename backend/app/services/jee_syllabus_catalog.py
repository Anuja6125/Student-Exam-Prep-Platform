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
    # --- Additional Physics deterministic signatures ---
    MicroConceptSignature(
        concept_name="SI Units and Dimensional Analysis",
        chapter_name="Physics and Measurement",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bdimensional\s+formula\b|\bdimensions\s+of\b", re.I),
            re.compile(r"\bfundamental\s+(?:quantities|units)\b|\bsi\s+unit\b", re.I),
        ),
        formula_patterns=(re.compile(r"\[M[^\]]*L[^\]]*T"),),
        option_patterns=(re.compile(r"\[M\s*[+-]?\d|ML\s*\^?-?\d", re.I),),
        reasoning_patterns=(re.compile(r"\bdimension(?:al|s)\b|\bprinciple\s+of\s+homogeneity\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Significant Figures and Error Analysis",
        chapter_name="Physics and Measurement",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bpercentage\s+error\b|\brelative\s+error\b|\bvernier\b|\bscrew\s+gauge\b", re.I),
            re.compile(r"\bleast\s+count\b|\bmain\s+scale\s+division\b|\bsignificant\s+figures\b", re.I),
        ),
        formula_patterns=(re.compile(r"Δ[A-Z]\s*/\s*[A-Z]"),),
        option_patterns=(re.compile(r"\bvernier\b|\bpercentage\s+error\b", re.I),),
        reasoning_patterns=(re.compile(r"\bvernier\b|\bfractional\s+error\b|\bleast\s+count\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Projectile Motion and Relative Velocity",
        chapter_name="Kinematics",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bprojectile\b|\bangle\s+of\s+projection\b|\bhorizontal\s+range\b", re.I),
            re.compile(r"\brelative\s+velocity\b|\bprojected\s+at\s+an\s+angle\b", re.I),
        ),
        formula_patterns=(re.compile(r"\bu\^?2\s*sin|\btan\s*θ\b"),),
        option_patterns=(re.compile(r"\brange\b|\btrajectory\b|\bm/s\b", re.I),),
        reasoning_patterns=(re.compile(r"\btime\s+of\s+flight\b|\bmaximum\s+height\b|\bhorizontal\s+component\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Motion in a Straight Line",
        chapter_name="Kinematics",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bstraight\s+line\b|\bstarts\s+from\s+rest\b|\buniform\s+acceleration\b", re.I),
            re.compile(r"\bdisplacement\b.*\bvelocity\b|\bacceleration\s+becomes\s+zero\b", re.I),
        ),
        formula_patterns=(re.compile(r"\bdx/dt\b|\bdv/dt\b|\bv\^?2\s*-\s*u\^?2\b"),),
        option_patterns=(re.compile(r"\bm/s\^?2?\b", re.I),),
        reasoning_patterns=(re.compile(r"\bkinematic\b|\baverage\s+velocity\b|\buniform\s+retardation\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Static and Kinetic Friction",
        chapter_name="Laws of Motion",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bcoefficient\s+of\s+(?:static|kinetic)?\s*friction\b|\binclined\s+plane\b", re.I),
            re.compile(r"\bnormal\s+reaction\b|\bslides\s+down\b|\brough\s+(?:horizontal|inclined)\b", re.I),
        ),
        formula_patterns=(re.compile(r"μ[sk]?\s*[mgN]|f_?s\s*≤|tan\s*θ"),),
        option_patterns=(re.compile(r"\bfriction\b", re.I),),
        reasoning_patterns=(re.compile(r"\bfrictional\s+force\b|\bnormal\s+force\b|\blimiting\s+friction\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Circular Motion Dynamics",
        chapter_name="Laws of Motion",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bcircular\s+(?:path|track|motion|loop)\b|\bbanked\s+road\b", re.I),
            re.compile(r"\bcentripetal\b|\bangular\s+(?:velocity|speed)\b|\btension\s+in\s+(?:the\s+)?string\b", re.I),
        ),
        formula_patterns=(re.compile(r"\bmv\^?2\s*/\s*r\b|\bmω\^?2\s*r\b"),),
        option_patterns=(re.compile(r"\brad/s\b", re.I),),
        reasoning_patterns=(re.compile(r"\bcentripetal\b|\bcircular\s+motion\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Elastic and Inelastic Collisions",
        chapter_name="Work, Energy and Power",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\belastic\s+collision\b|\binelastic\s+collision\b|\bhead-?on\s+collision\b", re.I),
            re.compile(r"\bcoefficient\s+of\s+restitution\b|\bcollides?\s+with\b", re.I),
        ),
        formula_patterns=(re.compile(r"\bm_1\s*u_1\s*\+\s*m_2\s*u_2\b"),),
        option_patterns=(re.compile(r"\bkinetic\s+energy\b|\bmomentum\b", re.I),),
        reasoning_patterns=(re.compile(r"\bconservation\s+of\s+(?:linear\s+)?momentum\b|\brestitution\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Work-Energy Theorem",
        chapter_name="Work, Energy and Power",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bwork\s+done\s+by\b|\bpotential\s+energy\b|\bspring\s+constant\b", re.I),
            re.compile(r"\bconservative\s+force\b|\bpower\s+(?:delivered|developed)\b", re.I),
        ),
        formula_patterns=(re.compile(r"\b1/2\s*kx\^?2\b|\bW\s*=\s*ΔK\b"),),
        option_patterns=(re.compile(r"\bJ\b|\bwatt\b", re.I),),
        reasoning_patterns=(re.compile(r"\bwork[- ]energy\s+theorem\b|\bconservation\s+of\s+mechanical\s+energy\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Moment of Inertia and Torque",
        chapter_name="Rotational Motion",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bmoment\s+of\s+inertia\b|\bangular\s+acceleration\b|\bradius\s+of\s+gyration\b", re.I),
            re.compile(r"\brolling\s+without\s+slipping\b|\btorque\b.*\baxis\b", re.I),
        ),
        formula_patterns=(re.compile(r"\bMR\^?2|\bI\s*α\b|\bI_0\s*\+\s*Md\^?2"),),
        option_patterns=(re.compile(r"\bkg\s*m\^?2\b|\bMR2\b", re.I),),
        reasoning_patterns=(re.compile(r"\bparallel\s+axis\b|\bperpendicular\s+axis\b|\bmoment\s+of\s+inertia\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Universal Law of Gravitation and Acceleration Due to Gravity",
        chapter_name="Gravitation",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bacceleration\s+due\s+to\s+gravity\b|\bgravitational\s+(?:field|potential|force)\b", re.I),
            re.compile(r"\bheight\s+above\s+the\s+surface\s+of\s+(?:the\s+)?earth\b|\bdepth\s+below\b", re.I),
        ),
        formula_patterns=(re.compile(r"\bGM\s*/\s*R\^?2\b|\bg\s*\(1\s*-"),),
        option_patterns=(re.compile(r"\bGM/R\b", re.I),),
        reasoning_patterns=(re.compile(r"\buniversal\s+gravitational\s+constant\b|\bvalue\s+of\s+g\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Kepler's Laws and Satellite Motion",
        chapter_name="Gravitation",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bescape\s+(?:velocity|speed)\b|\borbital\s+(?:velocity|speed)\b|\bsatellite\b", re.I),
            re.compile(r"\bkepler\b|\bgeostationary\b|\belliptical\s+orbit\b", re.I),
        ),
        formula_patterns=(re.compile(r"T\^?2\s*[∝=]\s*r\^?3|\b√\(2GM/R\)|√2gR"),),
        option_patterns=(re.compile(r"\bkm/s\b|\borbit\b", re.I),),
        reasoning_patterns=(re.compile(r"\bkepler\b|\bescape\s+velocity\b|\btime\s+period\s+of\s+satellite\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Fluid Pressure, Viscosity and Surface Tension",
        chapter_name="Properties of Solids and Liquids",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bsurface\s+tension\b|\bterminal\s+velocity\b|\bviscosity\b|\bcapillary\s+(?:tube|rise)\b", re.I),
            re.compile(r"\bbernoulli\b|\bexcess\s+pressure\b|\bsoap\s+bubble\b|\barchimedes\b", re.I),
        ),
        formula_patterns=(re.compile(r"4T/r|2T\s*cos|6πηrv"),),
        option_patterns=(re.compile(r"\bN/m\b|\bpoise\b", re.I),),
        reasoning_patterns=(re.compile(r"\bstokes'?\s+law\b|\bsurface\s+energy\b|\bviscous\s+drag\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="First Law of Thermodynamics and Thermodynamic Processes",
        chapter_name="Thermodynamics",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bisothermal\b|\badiabatic\b|\bisobaric\b|\bisochoric\b", re.I),
            re.compile(r"\bfirst\s+law\s+of\s+thermodynamics\b|\binternal\s+energy\b|\bmolar\s+heat\s+capacity\b", re.I),
        ),
        formula_patterns=(re.compile(r"ΔQ\s*=\s*ΔU\s*\+\s*ΔW|PV\^?γ"),),
        option_patterns=(re.compile(r"\badiabatic\b|\bisothermal\b", re.I),),
        reasoning_patterns=(re.compile(r"\bmayer'?s?\s+relation\b|\bfirst\s+law\b|\bthermodynamic\s+process\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Second Law of Thermodynamics and Carnot Engine",
        chapter_name="Thermodynamics",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bcarnot\s+engine\b|\brefrigerator\b|\bcoefficient\s+of\s+performance\b", re.I),
            re.compile(r"\befficiency\s+of\s+(?:a|an)?\s*heat\s+engine\b|\bsink\s+temperature\b", re.I),
        ),
        formula_patterns=(re.compile(r"η\s*=\s*1\s*-\s*T"),),
        option_patterns=(re.compile(r"%|\befficiency\b", re.I),),
        reasoning_patterns=(re.compile(r"\bcarnot\b|\bheat\s+engine\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Ideal Gas Equation and RMS Speed",
        chapter_name="Kinetic Theory of Gases",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\brms\s+speed\b|\broot\s+mean\s+square\s+speed\b|\bmean\s+free\s+path\b", re.I),
            re.compile(r"\bideal\s+gas\b|\btranslational\s+kinetic\s+energy\b", re.I),
        ),
        formula_patterns=(re.compile(r"√\(3RT/M\)|v_?rms|PV\s*=\s*nRT"),),
        option_patterns=(re.compile(r"\bdegrees?\s+of\s+freedom\b|\brms\b", re.I),),
        reasoning_patterns=(re.compile(r"\bkinetic\s+theory\b|\bv_?rms\b|\bdegrees\s+of\s+freedom\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Simple Harmonic Motion",
        chapter_name="Oscillations and Waves",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bsimple\s+harmonic\s+motion\b|\bSHM\b|\bsimple\s+pendulum\b"),
            re.compile(r"\brestoring\s+force\b|\btime\s+period\s+of\s+oscillation\b", re.I),
        ),
        formula_patterns=(re.compile(r"2π√\(l/g\)|a\s*=\s*-ω\^?2\s*x|\bx\s*=\s*A\s*sin"),),
        option_patterns=(re.compile(r"\bamplitude\b|\btime\s+period\b", re.I),),
        reasoning_patterns=(re.compile(r"\bSHM\b|\bsimple\s+harmonic\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Electric Potential and Capacitance",
        chapter_name="Electrostatics",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bparallel\s+plate\s+capacitor\b|\bequivalent\s+capacitance\b|\bdielectric\s+slab\b", re.I),
            re.compile(r"\belectric\s+potential\b|\bequipotential\b|\benergy\s+stored\s+in\s+(?:a|the)?\s*capacitor\b", re.I),
        ),
        formula_patterns=(re.compile(r"\b1/2\s*CV\^?2\b|\bε_?0\s*A\s*/\s*d\b"),),
        option_patterns=(re.compile(r"\bμF\b|\bpF\b|\bfarad\b", re.I),),
        reasoning_patterns=(re.compile(r"\bcapacitance\b|\bseries\s+and\s+parallel\b|\bcapacitor\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Ohm's Law and Kirchhoff's Rules",
        chapter_name="Current Electricity",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bkirchhoff\b|\bpotentiometer\b|\bgalvanometer\b|\bammeter\b|\bvoltmeter\b", re.I),
            re.compile(r"\binternal\s+resistance\b|\bterminal\s+potential\s+difference\b|\bshunt\b", re.I),
        ),
        formula_patterns=(re.compile(r"\bE\s*-\s*Ir\b|\bi_g\s*G\b"),),
        option_patterns=(re.compile(r"\bΩ\b|\bohm\b|\bmA\b", re.I),),
        reasoning_patterns=(re.compile(r"\bkirchhoff\b|\bpotential\s+drop\b|\bshunt\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Force on a Moving Charge and Current-Carrying Conductor",
        chapter_name="Magnetic Effects of Current and Magnetism",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\buniform\s+magnetic\s+field\b|\bmoving\s+charged?\s+particle\b|\blorentz\s+force\b", re.I),
            re.compile(r"\bhelical\s+path\b|\bcurrent[- ]carrying\s+(?:wire|conductor|solenoid|loop)\b", re.I),
        ),
        formula_patterns=(re.compile(r"\bqvB\b|\bBIL\b|\bmv\s*/\s*qB\b"),),
        option_patterns=(re.compile(r"\btesla\b|\bperpendicular\s+to\b", re.I),),
        reasoning_patterns=(re.compile(r"\bmagnetic\s+force\b|\bcyclotron\b|\blorentz\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Displacement Current and Characteristics of EM Waves",
        chapter_name="Electromagnetic Waves",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\belectromagnetic\s+wave\b|\bdisplacement\s+current\b|\bpoynting\b", re.I),
            re.compile(r"\belectric\s+field\b.*\bmagnetic\s+field\b|\bwave\s+propagates?\b|\bcos\s*ω", re.I),
        ),
        formula_patterns=(re.compile(r"E\s*/\s*B\s*=\s*c|E_0\s*/\s*B_0|μ_?0\s*ε_?0|cos\s*ω"),),
        option_patterns=(re.compile(r"\^i|\^j|\^k|\bT\b|\bV/m\b|\bcos\s*ω"),),
        reasoning_patterns=(
            re.compile(r"\belectromagnetic\s+wave\b|\bpoynting\b|\bdisplacement\s+current\b", re.I),
            re.compile(r"\bdirection\s+of\b.*\bwave\b|\bE\s*/\s*c\b|\bB\s*=\s*E", re.I),
        ),
    ),
    MicroConceptSignature(
        concept_name="Reflection and Refraction of Light",
        chapter_name="Optics",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bconvex\s+lens\b|\bconcave\s+(?:lens|mirror)\b|\bconvex\s+mirror\b|\bthin\s+lens\b", re.I),
            re.compile(r"\bfocal\s+length\b|\bmagnification\b|\bimage\s+(?:distance|formed)\b|\bsnell'?s?\s+law\b", re.I),
        ),
        formula_patterns=(re.compile(r"1/f\s*=\s*1/v|1/v\s*[-−+]\s*1/u|\(μ\s*-\s*1\)|u\s*/\s*v"),),
        option_patterns=(re.compile(r"\bcm\b|\bdioptre\b|\bD\b"),),
        reasoning_patterns=(
            re.compile(r"\blens\s+maker\b|\blens\s+formula\b|\bfocal\s+length\b", re.I),
            re.compile(r"\brefractive\s+index\b|\bmagnification\b|\bmirror\s+formula\b", re.I),
        ),
    ),
    MicroConceptSignature(
        concept_name="Moment of Inertia and Torque",
        chapter_name="Rotational Motion",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bmoment\s+of\s+inertia\b|\bangular\s+acceleration\b|\bradius\s+of\s+gyration\b|\bcentre\s+of\s+mass\b", re.I),
            re.compile(r"\brolling\s+without\s+slipping\b|\btorque\b|\buniform\s+(?:rod|disc|ring|sphere|cylinder)\b", re.I),
        ),
        formula_patterns=(re.compile(r"\bMR\^?2|\bI\s*α\b|\bML\^?2\s*/|\b2R\s*/\s*π"),),
        option_patterns=(re.compile(r"\bkg\s*m\^?2\b|\bMR2\b|\bMR\^2\b", re.I),),
        reasoning_patterns=(
            re.compile(r"\bmoment\s+of\s+inertia\b|\btorque\b|\bangular\s+momentum\b", re.I),
            re.compile(r"\bparallel\s+axis\b|\bperpendicular\s+axis\b|\bcentre\s+of\s+mass\b", re.I),
        ),
    ),
    MicroConceptSignature(
        concept_name="Biot-Savart Law and Ampere's Law",
        chapter_name="Magnetic Effects of Current and Magnetism",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bbiot[- ]?savart\b|\bampere(?:'s)?\s+(?:circuital\s+)?law\b|\blong\s+solenoid\b|\bsolenoid\b", re.I),
            re.compile(r"\bmagnetic\s+field\b|\bcircular\s+loop\b|\bturns\b.*\bcurrent\b|\bstraight\s+conductor\b", re.I),
        ),
        formula_patterns=(re.compile(r"μ_?0\s*[nI]|μ0\s*[nI]|B\s*=\s*μ0|B\s*=\s*\\mu_0"),),
        option_patterns=(re.compile(r"\bμ0I\b|\btesla\b|\bmT\b", re.I),),
        reasoning_patterns=(
            re.compile(r"\bbiot\b|\bampere\b|\bsolenoid\b", re.I),
            re.compile(r"\bmagnetic\s+field\b|\bnI\b", re.I),
        ),
    ),
    MicroConceptSignature(
        concept_name="Photoelectric Effect and Einstein's Photoelectric Equation",
        chapter_name="Dual Nature of Matter and Radiation",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bphotoelectric\b|\bstopping\s+potential\b|\bwork\s+function\b|\bthreshold\s+(?:frequency|wavelength)\b", re.I),
            re.compile(r"\bincident\s+photon\b|\bmaximum\s+kinetic\s+energy\b", re.I),
        ),
        formula_patterns=(re.compile(r"\bhν\s*[-−=]\s*ϕ|\beV_?0\b|\bhc\s*/\s*λ"),),
        option_patterns=(re.compile(r"\beV\b", re.I),),
        reasoning_patterns=(re.compile(r"\beinstein'?s?\s+photoelectric\b|\bstopping\s+potential\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Matter Waves and de Broglie Wavelength",
        chapter_name="Dual Nature of Matter and Radiation",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bde[- ]?broglie\s+wavelength\b|\bmatter\s+waves?\b", re.I),
            re.compile(r"\baccelerated\s+through\s+(?:a\s+)?potential\b|\bproton\s+and\s+(?:an\s+)?α\s*particle\b", re.I),
        ),
        formula_patterns=(re.compile(r"λ\s*=\s*h\s*/\s*(?:mv|p|√)"),),
        option_patterns=(re.compile(r"\bÅ\b|\bnm\b", re.I),),
        reasoning_patterns=(re.compile(r"\bde[- ]?broglie\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Nuclear Binding Energy and Radioactivity",
        chapter_name="Atoms and Nuclei",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bbinding\s+energy\b|\bnuclear\s+(?:fission|fusion|reaction)\b|\bmass\s+defect\b", re.I),
            re.compile(r"\bhalf[- ]?life\b|\bradioactive\s+decay\b|\bdisintegration\b|\bactivity\b", re.I),
        ),
        formula_patterns=(re.compile(r"\bT_?1/2\b|\bN\s*=\s*N_0\s*e|\bMeV\b"),),
        option_patterns=(re.compile(r"\bMeV\b|\bbq\b", re.I),),
        reasoning_patterns=(re.compile(r"\bbinding\s+energy\b|\bhalf\s+life\b|\bdecay\s+constant\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Semiconductor Diodes and I-V Characteristics",
        chapter_name="Electronic Devices",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\bzener\s+diode\b|\bp[- ]?n\s+junction\b|\bforward\s+biased?\b|\breverse\s+biased?\b", re.I),
            re.compile(r"\bbreakdown\s+voltage\b|\bdepletion\s+(?:layer|region)\b|\brectifier\b", re.I),
        ),
        formula_patterns=(re.compile(r"\bV_Z\b|\bI_Z\b"),),
        option_patterns=(re.compile(r"\bdiode\b|\bsemiconductor\b", re.I),),
        reasoning_patterns=(re.compile(r"\bzener\b|\bp-?n\s+junction\b|\bbiasing\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Logic Gates",
        chapter_name="Electronic Devices",
        subject_code="physics",
        stem_patterns=(
            re.compile(r"\blogic\s+gate\b|\btruth\s+table\b|\bboolean\s+expression\b", re.I),
            re.compile(r"\b(?:NAND|NOR|XOR|AND|OR)\s+gate\b", re.I),
        ),
        formula_patterns=(re.compile(r"\bA\s*\.\s*B\b|\boverline\{[AB]\}"),),
        option_patterns=(re.compile(r"\b(?:NAND|NOR|XOR|AND|OR)\b"),),
        reasoning_patterns=(re.compile(r"\btruth\s+table\b|\boutput\s+Y\b", re.I),),
    ),
    # --- Chemistry deterministic signatures ---
    MicroConceptSignature(
        concept_name="Mole Concept and Stoichiometry",
        chapter_name="Some Basic Concepts in Chemistry",
        subject_code="chemistry",
        stem_patterns=(
            re.compile(r"\bempirical\s+formula\b|\bmolecular\s+formula\b|\blimiting\s+reagent\b|\bmoles?\s+of\b", re.I),
            re.compile(r"\bmolar\s+mass\b|\bcombustion\s+of\b|\bnumber\s+of\s+atoms\b|\bstoichiometric\b", re.I),
        ),
        formula_patterns=(re.compile(r"\bN_A\b|6\.02[23]?\s*[×x]\s*10"),),
        option_patterns=(re.compile(r"\bg/mol\b|\bmoles?\b", re.I),),
        reasoning_patterns=(re.compile(r"\bmole\s+ratio\b|\bweight\s*/\s*mol|\bnumber\s+of\s+moles\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Concentration Terms",
        chapter_name="Some Basic Concepts in Chemistry",
        subject_code="chemistry",
        stem_patterns=(
            re.compile(r"\bmolarity\b|\bmolality\b|\bmole\s+fraction\b|\bmass\s+percentage\b", re.I),
            re.compile(r"\bdensity\s+of\s+(?:the\s+)?solution\b|\bnormality\b", re.I),
        ),
        formula_patterns=(re.compile(r"\bmol\s*kg|\bmol\s*L|\b[wM]\s*/\s*V"),),
        option_patterns=(re.compile(r"\bM\b|\bmolal\b", re.I),),
        reasoning_patterns=(re.compile(r"\bmolarity\b|\bmolality\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Bohr Model and Quantum Numbers",
        chapter_name="Atomic Structure",
        subject_code="chemistry",
        stem_patterns=(
            re.compile(r"\bquantum\s+number\b|\bazimuthal\b|\bprincipal\s+quantum\b|\bmagnetic\s+quantum\b", re.I),
            re.compile(r"\bradial\s+nodes?\b|\bangular\s+nodes?\b|\bschrodinger\b|\brydberg\b|\bbohr\b", re.I),
        ),
        formula_patterns=(re.compile(r"\bn\s*-\s*l\s*-\s*1\b|\b1/λ\s*=\s*R"),),
        option_patterns=(re.compile(r"\bn\s*=\s*\d.*l\s*=\s*\d", re.I),),
        reasoning_patterns=(re.compile(r"\bquantum\s+numbers?\b|\borbital\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Electronic Configuration of Atoms",
        chapter_name="Atomic Structure",
        subject_code="chemistry",
        stem_patterns=(
            re.compile(r"\belectronic\s+configuration\b|\bhund'?s?\s+rule\b|\bpauli\b|\baufbau\b", re.I),
            re.compile(r"\bisoelectronic\b|\bvalence\s+shell\b|\bunpaired\s+electrons?\b", re.I),
        ),
        formula_patterns=(re.compile(r"1s2\s*2s2|3d\d+"),),
        option_patterns=(re.compile(r"\[Ar\]|\[Kr\]|\[Ne\]"),),
        reasoning_patterns=(re.compile(r"\belectronic\s+configuration\b|\baufbau\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="VSEPR Theory and Hybridization",
        chapter_name="Chemical Bonding and Molecular Structure",
        subject_code="chemistry",
        stem_patterns=(
            re.compile(r"\bhybridi[sz]ation\b|\bVSEPR\b|\bshape\s+of\b|\bgeometry\s+of\b", re.I),
            re.compile(r"\blone\s+pairs?\b|\bbond\s+angle\b|\bdipole\s+moment\b", re.I),
        ),
        formula_patterns=(re.compile(r"\bsp\^?3d\^?\d?\b|\bsp\^?2\b|\bsp\^?3\b"),),
        option_patterns=(re.compile(r"\boctahedral\b|\btetrahedral\b|\bsquare\s+planar\b|\btrigonal\b", re.I),),
        reasoning_patterns=(re.compile(r"\bhybridi[sz]ation\b|\bsteric\s+number\b|\blone\s+pair\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Molecular Orbital Theory",
        chapter_name="Chemical Bonding and Molecular Structure",
        subject_code="chemistry",
        stem_patterns=(
            re.compile(r"\bmolecular\s+orbital\b|\bbond\s+order\b|\bparamagnetic\b|\bdiamagnetic\b", re.I),
            re.compile(r"\bbonding\s+and\s+antibonding\b|\bHOMO\b|\bLUMO\b", re.I),
        ),
        formula_patterns=(re.compile(r"σ1s|π\*?2p"),),
        option_patterns=(re.compile(r"\bparamagnetic\b|\bbond\s+order\b", re.I),),
        reasoning_patterns=(re.compile(r"\bMOT\b|\bbond\s+order\b|\bantibonding\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Enthalpy, Entropy and Gibbs Free Energy",
        chapter_name="Chemical Thermodynamics",
        subject_code="chemistry",
        stem_patterns=(
            re.compile(r"\bgibbs\s+(?:free\s+)?energy\b|\bentropy\b|\benthalpy\b|\bspontaneous\b", re.I),
            re.compile(r"\bΔG\b|\bΔH\b|\bΔS\b|\bstandard\s+enthalpy\b", re.I),
        ),
        formula_patterns=(re.compile(r"ΔG\s*=\s*ΔH\s*[-−]\s*TΔS|ΔH\s*[-−]\s*ΔU"),),
        option_patterns=(re.compile(r"\bkJ/mol\b|\bJ/K\b", re.I),),
        reasoning_patterns=(re.compile(r"\bthermodynamics\b|\bgibbs\b|\bentropy\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Colligative Properties and Raoult's Law",
        chapter_name="Solutions",
        subject_code="chemistry",
        stem_patterns=(
            re.compile(r"\bfreezing\s+point\b|\bboiling\s+point\b|\bosmotic\s+pressure\b|\braoult\b", re.I),
            re.compile(r"\bvapour\s+pressure\b|\bhenry'?s?\s+law\b|\bvan'?t\s+hoff\b|\bcolligative\b", re.I),
        ),
        formula_patterns=(re.compile(r"ΔT_?[fb]|π\s*=\s*iCRT|K_?[fb]\s*m"),),
        option_patterns=(re.compile(r"\bmmHg\b|\batm\b|\bvan'?t\s+hoff\b", re.I),),
        reasoning_patterns=(re.compile(r"\braoult\b|\bdepression\s+in\s+freezing\b|\belevation\s+in\s+boiling\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Ionic Equilibrium, pH and Buffer Solutions",
        chapter_name="Equilibrium",
        subject_code="chemistry",
        stem_patterns=(
            re.compile(r"\bbuffer\s+solution\b|\bsolubility\s+product\b|\bpH\s+of\b|\bpKa\b|\bconjugate\s+(?:acid|base)\b", re.I),
            re.compile(r"\bhenderson\b|\bweak\s+acid\b|\bweak\s+base\b|\bcommon\s+ion\b|\bbasic\s+strength\b|\bsolubility\b", re.I),
        ),
        formula_patterns=(re.compile(r"\bK_?sp\b|Ksp|K_?[ab]\b|\bpH\s*=|108\s*s\^?5|K_w"),),
        option_patterns=(re.compile(r"\bpH\b|\bbuffer\b|\bmol\s*L|\bNH4OH\b", re.I),),
        reasoning_patterns=(
            re.compile(r"\bionic\s+product\b|\bsolubility\s+product\b|\bpH\b", re.I),
            re.compile(r"\bacidic\s+strength\b|\bconjugate\b|\bcommon\s+ion\b", re.I),
        ),
    ),
    MicroConceptSignature(
        concept_name="Nernst Equation and EMF of Galvanic Cells",
        chapter_name="Redox Reactions and Electrochemistry",
        subject_code="chemistry",
        stem_patterns=(
            re.compile(r"\bnernst\s+equation\b|\belectrode\s+potential\b|\bEMF\s+(?:of|for)\b|\bgalvanic\s+cell\b|\bhydrogen\s+electrode\b|\bcalomel\b", re.I),
            re.compile(r"\bstandard\s+(?:reduction|electrode)\s+potential\b|\banode\b|\bcathode\b|\bpure\s+water\s+at\s+25", re.I),
        ),
        formula_patterns=(re.compile(r"0\.059|E°|E_?cell|ΔG°\s*=\s*-nFE"),),
        option_patterns=(re.compile(r"\bV\b|\bvolts?\b|\bbar\b|\batm\b", re.I),),
        reasoning_patterns=(
            re.compile(r"\bnernst\b|\bE°\b|\bcell\s+potential\b|\bhydrogen\s+electrode\b", re.I),
            re.compile(r"\boxidation\b.*\breduction\b|\belectrode\b|\bhalf\s+cell\b", re.I),
        ),
    ),
    MicroConceptSignature(
        concept_name="Crystal Field Theory and Isomerism",
        chapter_name="Coordination Compounds",
        subject_code="chemistry",
        stem_patterns=(
            re.compile(r"\bcoordination\s+(?:complex|compound|number|entity)\b|\bligands?\b|\bcrystal\s+field\b|\bunpaired\s+[\"']?d[\"']?\s*electrons?\b", re.I),
            re.compile(r"\bt_?2g\b|\be_?g\b|\bCFSE\b|\bfield\s+strength\b|\bspectrochemical\b|\bcomplexes\b", re.I),
        ),
        formula_patterns=(re.compile(r"\[[A-Z][a-z]?\([^\]]+\)\d*[+-]?\]|\[[A-Z][a-z]?\([A-Za-z0-9]+\)\d*\]"),),
        option_patterns=(re.compile(r"\bd\^?\d\b|\bt2g\b|\bIUPAC\b|\bCN\b|\ben\b", re.I),),
        reasoning_patterns=(
            re.compile(r"\bcrystal\s+field\b|\bspectrochemical\b|\bstrong\s+field\s+ligand\b", re.I),
            re.compile(r"\boxidation\s+state\b|\bunpaired\s+electrons\b|\bt2g\b", re.I),
        ),
    ),
    MicroConceptSignature(
        concept_name="Alkanes, Alkenes and Alkynes",
        chapter_name="Hydrocarbons",
        subject_code="chemistry",
        stem_patterns=(
            re.compile(r"\balkene\b|\balkyne\b|\bbutyne\b|\bpentyne\b|C\s*≡\s*C|\bozonolysis\b", re.I),
            re.compile(r"\bNa\s*/\s*(?:Liq\.?|Liquid)?\s*NH3\b|\bLindlar\b|\bmarkovnikov\b|\bmajor\s+product\b", re.I),
        ),
        formula_patterns=(re.compile(r"CH3-?C\s*≡\s*C|cis\s*[-−]\s*2|trans\s*[-−]\s*2"),),
        option_patterns=(re.compile(r"\bbutene\b|\bpentyne\b|\bpentane\b", re.I),),
        reasoning_patterns=(re.compile(r"\bbirch\b|\btrans\s*[-−]\s*alkene\b|\bozonolysis\b|\balkyne\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Aromatic Hydrocarbons and Electrophilic Substitution",
        chapter_name="Hydrocarbons",
        subject_code="chemistry",
        stem_patterns=(
            re.compile(r"\bmeta\s+directing\b|\bortho[- ]?para\s+directing\b|\bfriedel[- ]?crafts\b|\belectrophilic\s+substitution\b", re.I),
            re.compile(r"\bactivating\s+group\b|\bdeactivating\b|\bnitration\b|\bsulphonation\b|\bbenzene\b", re.I),
        ),
        formula_patterns=(re.compile(r"-NO2|-SO3H|-CN\b|-CHO\b"),),
        option_patterns=(re.compile(r"−NO2|−CN|−CHO"),),
        reasoning_patterns=(re.compile(r"\bmeta\s+directing\b|\bactivating\b|\bdeactivating\b|\bfriedel\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Hess's Law",
        chapter_name="Chemical Thermodynamics",
        subject_code="chemistry",
        stem_patterns=(
            re.compile(r"\benthalpies\s+of\s+combustion\b|\benthalpy\s+of\s+formation\b|\bhess'?s?\s+law\b", re.I),
            re.compile(r"\bbond\s+enthalpy\b|\batomisation\b|\bΔH°?\b", re.I),
        ),
        formula_patterns=(re.compile(r"Δf?H°?|C\s*\(graphite\)|kJ\s*mol"),),
        option_patterns=(re.compile(r"\bkJ\b"),),
        reasoning_patterns=(re.compile(r"\benthalpy\s+of\s+combustion\b|\bΔr?H\b|\bhess\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Rate Law, Order and Molecularity",
        chapter_name="Chemical Kinetics",
        subject_code="chemistry",
        stem_patterns=(
            re.compile(r"\bfirst\s+order\s+reaction\b|\bzero\s+order\b|\border\s+of\s+(?:the\s+)?reaction\b|\brate\s+constant\b", re.I),
            re.compile(r"\bhalf[- ]?life\b|\brate\s+law\b|\barrhenius\s+equation\b|\bactivation\s+energy\b|\bcompletion\s+of\s+\d+%", re.I),
        ),
        formula_patterns=(re.compile(r"2\.303|ln\s*2\s*/\s*k|k\s*=\s*A\s*e|t_?1/2|log\s*10"),),
        option_patterns=(re.compile(r"\bs\^?-1\b|\bmin\^?-1\b|\b3\.32\b"),),
        reasoning_patterns=(re.compile(r"\bfirst\s+order\b|\brate\s+of\s+reaction\b|\bactivation\s+energy\b|\bt90\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Crystal Field Theory and Isomerism",
        chapter_name="Coordination Compounds",
        subject_code="chemistry",
        stem_patterns=(
            re.compile(r"\bcoordination\s+(?:complex|compound|number|entity)\b|\bligand\b|\bcrystal\s+field\b", re.I),
            re.compile(r"\bt_?2g\b|\be_?g\b|\bCFSE\b|\bgeometrical\s+isomer|\boptical\s+isomer", re.I),
        ),
        formula_patterns=(re.compile(r"\[[A-Z][a-z]?\([^\]]+\)\d*[+-]?\]"),),
        option_patterns=(re.compile(r"\bd\^?\d\b|\bt2g\b|\bIUPAC\b", re.I),),
        reasoning_patterns=(re.compile(r"\bcrystal\s+field\b|\bspectrochemical\b|\boxidation\s+state\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Electronic Effects and Reaction Intermediates",
        chapter_name="Some Basic Principles of Organic Chemistry",
        subject_code="chemistry",
        stem_patterns=(
            re.compile(r"\bcarbocation\b|\bcarbanion\b|\binductive\s+effect\b|\bhyperconjugation\b|\bresonance\b", re.I),
            re.compile(r"\baromaticity\b|\bhuckel\b|\bacidic\s+strength\b|\bbasic\s+strength\b|\biupac\s+name\b", re.I),
        ),
        formula_patterns=(re.compile(r"\+\s*[MI]\b|-\s*[MI]\b"),),
        option_patterns=(re.compile(r"\bstability\b|\bhyperconjugation\b", re.I),),
        reasoning_patterns=(re.compile(r"\bcarbocation\b|\binductive\b|\bhyperconjugation\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Aldehydes, Ketones and Carboxylic Acids",
        chapter_name="Organic Compounds Containing Oxygen",
        subject_code="chemistry",
        stem_patterns=(
            re.compile(r"\baldol\b|\bcannizzaro\b|\btollens\b|\bfehling\b|\biodoform\b|\bgrignard\b", re.I),
            re.compile(r"\baldehyde\b|\bketone\b|\bcarboxylic\s+acid\b|\bether\b|\bphenol\b|\besterification\b", re.I),
        ),
        formula_patterns=(re.compile(r"-CHO\b|-COOH\b|CH3Mg[BrClI]"),),
        option_patterns=(re.compile(r"\bphenol\b|\bbenzaldehyde\b|\bacetone\b", re.I),),
        reasoning_patterns=(re.compile(r"\bnucleophilic\s+addition\b|\bcarbonyl\b|\baldol\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Amines and Diazonium Salts",
        chapter_name="Organic Compounds Containing Nitrogen",
        subject_code="chemistry",
        stem_patterns=(
            re.compile(r"\bdiazonium\b|\bhinsberg\b|\bcarbylamine\b|\bgabriel\s+phthalimide\b", re.I),
            re.compile(r"\bhofmann\s+bromamide\b|\baniline\b|\bprimary\s+amine\b|\bsandmeyer\b", re.I),
        ),
        formula_patterns=(re.compile(r"NaNO2\s*/\s*HCl|-NH2\b|N2\+?Cl"),),
        option_patterns=(re.compile(r"\baniline\b|\bamine\b", re.I),),
        reasoning_patterns=(re.compile(r"\bdiazotisation\b|\bhoffmann\b|\bamine\b", re.I),),
    ),
    # --- Mathematics deterministic signatures ---
    MicroConceptSignature(
        concept_name="Roots of Quadratic Equations",
        chapter_name="Complex Numbers and Quadratic Equations",
        subject_code="mathematics",
        stem_patterns=(
            re.compile(r"\broots?\s+of\s+(?:the\s+)?(?:quadratic\s+)?equation\b|\bdistinct\s+real\s+roots\b", re.I),
            re.compile(r"\bdiscriminant\b|\bα\s*\+\s*β\b|\bquadratic\s+equation\b", re.I),
        ),
        formula_patterns=(re.compile(r"ax\^?2\s*\+\s*bx\s*\+\s*c|b\^?2\s*[-−]\s*4ac"),),
        option_patterns=(re.compile(r"\breal\s+roots\b", re.I),),
        reasoning_patterns=(re.compile(r"\bsum\s+of\s+roots\b|\bproduct\s+of\s+roots\b|\bdiscriminant\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Algebra of Complex Numbers and Argand Plane",
        chapter_name="Complex Numbers and Quadratic Equations",
        subject_code="mathematics",
        stem_patterns=(
            re.compile(r"\bcomplex\s+number\b|\bargand\b|\bimaginary\s+part\b|\bmodulus\s+of\b", re.I),
            re.compile(r"\bconjugate\b|\bargument\s+of\b|\b(?:Re|Im)\(z\)", re.I),
        ),
        formula_patterns=(re.compile(r"\|z|\bz̄\b|e\^\{?iθ|i\s*=\s*√-1"),),
        option_patterns=(re.compile(r"\bpurely\s+imaginary\b|\blocus\b", re.I),),
        reasoning_patterns=(
            re.compile(r"\bcomplex\s+plane\b|\|z\||arg\(z\)", re.I),
            re.compile(r"\bimaginary\b|\bconjugate\b", re.I),
        ),
    ),
    MicroConceptSignature(
        concept_name="Properties of Determinants and System of Linear Equations",
        chapter_name="Matrices and Determinants",
        subject_code="mathematics",
        stem_patterns=(
            re.compile(r"\bsystem\s+of\s+(?:linear\s+)?equations\b|\badjoint\b|\binvertible\s+matrix\b", re.I),
            re.compile(r"\bnon-?trivial\s+solution\b|\bno\s+solution\b|\binfinitely\s+many\s+solutions\b|\bdeterminant\b|\bdet\(A\)", re.I),
        ),
        formula_patterns=(re.compile(r"\|A\||\badj\s*\(?A\)?|A\^?\{?-1\}?|Δ\s*=\s*0"),),
        option_patterns=(re.compile(r"\bunique\s+solution\b|\binfinitely\s+many\b|\bnon-?trivial\b", re.I),),
        reasoning_patterns=(
            re.compile(r"\bcramer\b|\bdet\s*\(?A\)?|\badjoint\b|\bdeterminant\b", re.I),
            re.compile(r"\bnon-?trivial\b|\bconsistent\b|\bsystem\s+of\s+equations\b", re.I),
        ),
    ),
    MicroConceptSignature(
        concept_name="Permutations and Combinations",
        chapter_name="Permutations and Combinations",
        subject_code="mathematics",
        stem_patterns=(
            re.compile(r"\bnumber\s+of\s+(?:ways|triangles|words|rectangles|squares)\b|\bwords\s+that\s+can\s+be\s+formed\b|\bdistinct\s+digits\b", re.I),
            re.compile(r"\bcommittee\b|\barranged\s+in\s+a\s+row\b|\bdictionary\s+order\b|\bdivisible\s+by\b|\bpoints\s+on\s+(?:the\s+)?sides?\b", re.I),
        ),
        formula_patterns=(re.compile(r"\b\d+C\d+\b|\b\d+P\d+\b|\bnCr\b|\bnPr\b|\b!|\bC\d+\b"),),
        option_patterns=(re.compile(r"\bways\b"),),
        reasoning_patterns=(
            re.compile(r"\bpermutation\b|\bcombination\b|\bnCr\b|\bmultinomial\b", re.I),
            re.compile(r"\bnumber\s+of\s+ways\b|\bnumber\s+of\s+triangles\b", re.I),
        ),
    ),
    MicroConceptSignature(
        concept_name="General and Middle Terms in Binomial Expansion",
        chapter_name="Binomial Theorem and Its Simple Applications",
        subject_code="mathematics",
        stem_patterns=(
            re.compile(r"\bbinomial\s+(?:theorem|expansion)\b|\bindependent\s+of\s+x\b|\bcoefficient\s+of\s+x\^", re.I),
            re.compile(r"\bmiddle\s+term\b|\bremainder\s+when\b.*\bis\s+divided\s+by\b|\bcoefficients?\s+of\s+x\b", re.I),
        ),
        formula_patterns=(re.compile(r"T_\{?r\+1\}?|\(1\s*\+\s*x\)\^?n|\b\d+C\d+"),),
        option_patterns=(re.compile(r"\bcoefficient\b", re.I),),
        reasoning_patterns=(
            re.compile(r"\bgeneral\s+term\b|\bbinomial\b", re.I),
            re.compile(r"\bmiddle\s+term\b|\bT_?r\b", re.I),
        ),
    ),
    MicroConceptSignature(
        concept_name="Arithmetic and Geometric Progressions",
        chapter_name="Sequence and Series",
        subject_code="mathematics",
        stem_patterns=(
            re.compile(r"\barithmetic\s+progression\b|\bgeometric\s+progression\b|\bcommon\s+(?:difference|ratio)\b", re.I),
            re.compile(r"\bsum\s+to\s+infinity\b|\bsum\s+of\s+(?:the\s+)?first\s+\d*\s*terms\b|\bA\.P\.\b|\bG\.P\.\b", re.I),
        ),
        formula_patterns=(re.compile(r"\bS_n\b|\ba_n\b|∑|ar\^"),),
        option_patterns=(re.compile(r"\bA\.P\.\b|\bG\.P\.\b"),),
        reasoning_patterns=(
            re.compile(r"\btelescoping\b|\bcommon\s+difference\b|\bcommon\s+ratio\b", re.I),
            re.compile(r"\bnth\s+term\b|\bsum\s+of\s+G\.P\b|\bA\.P\.\b", re.I),
        ),
    ),
    MicroConceptSignature(
        concept_name="Straight Lines and Circles",
        chapter_name="Coordinate Geometry",
        subject_code="mathematics",
        stem_patterns=(
            re.compile(r"\bcircle\b|\bequation\s+of\s+(?:the\s+)?line\b|\bvertices\s+of\s+(?:a\s+)?triangle\b|\bcircumcentre\b|\borthocentre\b", re.I),
            re.compile(r"\bradius\b.*\bcentre\b|\btangent\s+to\s+(?:the\s+)?circle\b|\bchord\b|\bincentre\b|\bperpendicular\s+distance\b", re.I),
        ),
        formula_patterns=(re.compile(r"x\^?2\s*\+\s*y\^?2|2gx\s*\+\s*2fy|\(x\s*-\s*h\)\^?2"),),
        option_patterns=(re.compile(r"\bcentre\b|\bradius\b|\bslope\b", re.I),),
        reasoning_patterns=(
            re.compile(r"\bcentre\b|\bradius\b|\bslope\b", re.I),
            re.compile(r"\bcircle\b|\bperpendicular\b|\btangent\b", re.I),
        ),
    ),
    MicroConceptSignature(
        concept_name="Limits and Continuity of Functions",
        chapter_name="Limit, Continuity and Differentiability",
        subject_code="mathematics",
        stem_patterns=(
            re.compile(r"\blim\b|\bcontinuous\s+at\b|\bdifferentiable\s+at\b|\bdiscontinuity\b|\bf\s+is\s+continuous\b", re.I),
            re.compile(r"\bl['’]?h[oô]pital\b|\bleft\s+hand\s+limit\b|\bright\s+hand\s+limit\b|\bRHL\b|\bLHL\b", re.I),
        ),
        formula_patterns=(re.compile(r"lim_?\{?x\s*→|x\s*→\s*0|x\s*→\s*∞|x\s*<\s*0.*x\s*>\s*0|1\s*[-−]\s*cos"),),
        option_patterns=(re.compile(r"\bcontinuous\b|\bdifferentiable\b", re.I),),
        reasoning_patterns=(
            re.compile(r"\blimit\b|\bcontinuity\b|\bdifferentiability\b", re.I),
            re.compile(r"\bLHL\b|\bRHL\b|\bl['’]?h[oô]pital\b", re.I),
        ),
    ),
    MicroConceptSignature(
        concept_name="Differentiation and Applications of Derivatives",
        chapter_name="Limit, Continuity and Differentiability",
        subject_code="mathematics",
        stem_patterns=(
            re.compile(r"\bmaximum\s+and\s+(?:the\s+)?minimum\b|\blocal\s+(?:maxima|minima)\b|\bstrictly\s+(?:increasing|decreasing)\b", re.I),
            re.compile(r"\btangent\s+to\s+(?:the\s+)?curve\b|\bnormal\s+to\s+(?:the\s+)?curve\b|\bf['′]\(x\)\b|\bmonotonic\b", re.I),
        ),
        formula_patterns=(re.compile(r"f['′]\(x\)|dy/dx\s*=\s*0|d\^?2y/dx\^?2"),),
        option_patterns=(re.compile(r"\bmaximum\b|\bminimum\b|\bincreasing\b|\bdecreasing\b", re.I),),
        reasoning_patterns=(
            re.compile(r"\bderivative\b|\bf['′]\(x\)\b|\bcritical\s+points?\b", re.I),
            re.compile(r"\bmaxima\b|\bminima\b|\bmonoton\b", re.I),
        ),
    ),
    MicroConceptSignature(
        concept_name="Indefinite and Definite Integrals",
        chapter_name="Integral Calculus",
        subject_code="mathematics",
        stem_patterns=(
            re.compile(r"\bintegral\b|\bevaluate\s+∫|\bvalue\s+of\s+∫|\bantiderivative\b", re.I),
            re.compile(r"\bdefinite\s+integral\b|\barea\s+(?:of\s+the\s+region|bounded|enclosed)\b", re.I),
        ),
        formula_patterns=(re.compile(r"∫|\bdx\b|\\int\b"),),
        option_patterns=(re.compile(r"\b\+\s*[Cc]\b|\blog\s*\||\barctan\b|\bsq\.\s*units\b"),),
        reasoning_patterns=(
            re.compile(r"\bintegration\s+by\s+parts\b|\bking(?:'s)?\s+property\b|\bsubstitute\b|\bintegrat", re.I),
            re.compile(r"\bupper\s+limit\b|\blower\s+limit\b|\bdefinite\b|\barea\s*=", re.I),
        ),
    ),
    MicroConceptSignature(
        concept_name="Order, Degree and Solution of Differential Equations",
        chapter_name="Differential Equations",
        subject_code="mathematics",
        stem_patterns=(
            re.compile(r"\bdifferential\s+equation\b|\bintegrating\s+factor\b|\binitial\s+value\s+problem\b", re.I),
            re.compile(r"\border\s+and\s+degree\b|\bsolution\s+curve\b|\bsolution\s+of\s+the\s+differential\b|\by\s*=\s*y\(x\)", re.I),
        ),
        formula_patterns=(re.compile(r"\bdy\s*/\s*dx\b|\bd\^2y\s*/\s*dx\^2\b|\\frac\{dy\}\{dx\}|\bdy\b.*\bdx\b"),),
        option_patterns=(re.compile(r"\bintegrating\s+factor\b|\bgeneral\s+solution\b", re.I),),
        reasoning_patterns=(
            re.compile(r"\bdifferential\s+equation\b|\bintegrating\s+factor\b|\bvariable\s+separable\b", re.I),
            re.compile(r"\bI\.F\.\b|\bdy/dx\b|\bc\s*="),
        ),
    ),
    MicroConceptSignature(
        concept_name="Conditional Probability and Bayes' Theorem",
        chapter_name="Statistics and Probability",
        subject_code="mathematics",
        stem_patterns=(
            re.compile(r"\bconditional\s+probability\b|\bbayes\b|\bbag\s+contains\b|\burn\b|\bdice\s+(?:is|are)\s+thrown\b", re.I),
            re.compile(r"\bbinomial\s+distribution\b|\bprobability\s+(?:that|of)\b|\brandomly\s+(?:selected|drawn|chosen)\b", re.I),
        ),
        formula_patterns=(re.compile(r"P\([A-Z]\s*\|\s*[A-Z]\)|P\([A-Z]\s*∩\s*[A-Z]\)|P\(E"),),
        option_patterns=(re.compile(r"\b\d+/\d+\b"),),
        reasoning_patterns=(
            re.compile(r"\bprobability\b|\bbayes\b|\bindependent\s+events\b", re.I),
            re.compile(r"\bfavourable\b|\btotal\s+probability\b|\bconditional\b", re.I),
        ),
    ),
    MicroConceptSignature(
        concept_name="Conic Sections: Parabola, Ellipse and Hyperbola",
        chapter_name="Coordinate Geometry",
        subject_code="mathematics",
        stem_patterns=(
            re.compile(r"\bparabola\b|\bellipse\b|\bhyperbola\b|\beccentricity\b|\blatus\s+rectum\b", re.I),
            re.compile(r"\bfocus\b|\bdirectrix\b|\bfocal\s+chord\b|\bconjugate\s+axis\b", re.I),
        ),
        formula_patterns=(re.compile(r"x\^?2/a\^?2\s*[+-]\s*y\^?2/b\^?2|y\^?2\s*=\s*4ax"),),
        option_patterns=(re.compile(r"\beccentricity\b|\blatus\s+rectum\b", re.I),),
        reasoning_patterns=(re.compile(r"\beccentricity\b|\bfoci\b|\bdirectrix\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Direction Cosines, Lines and Planes in 3D",
        chapter_name="Three Dimensional Geometry",
        subject_code="mathematics",
        stem_patterns=(
            re.compile(r"\bshortest\s+distance\s+between\s+(?:the\s+)?lines\b|\bfoot\s+of\s+(?:the\s+)?perpendicular\b", re.I),
            re.compile(r"\bdirection\s+(?:ratios|cosines)\b|\bskew\s+lines\b|\bimage\s+of\s+(?:the\s+)?point\b", re.I),
        ),
        formula_patterns=(re.compile(r"\(x\s*-\s*x_1\)/|\|\(a_2\s*-\s*a_1\)|l\^2\s*\+\s*m\^2\s*\+\s*n\^2"),),
        option_patterns=(re.compile(r"\bplane\b|\bskew\b", re.I),),
        reasoning_patterns=(re.compile(r"\bdirection\s+ratios\b|\bshortest\s+distance\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Scalar and Vector Products",
        chapter_name="Vector Algebra",
        subject_code="mathematics",
        stem_patterns=(
            re.compile(r"\bunit\s+vector\b|\bcoplanar\s+vectors?\b|\bprojection\s+of\s+vector\b", re.I),
            re.compile(r"\bscalar\s+triple\s+product\b|\bvector\s+triple\s+product\b|\bcross\s+product\b", re.I),
        ),
        formula_patterns=(re.compile(r"[a-c]→\s*[×·]\s*[a-c]→|\bî\s*.*\bĵ\s*.*\bk̂"),),
        option_patterns=(re.compile(r"\bî\b|\bĵ\b|\bk̂\b|\bperpendicular\b"),),
        reasoning_patterns=(re.compile(r"\bdot\s+product\b|\bcross\s+product\b|\bscalar\s+triple\b", re.I),),
    ),
    MicroConceptSignature(
        concept_name="Measures of Dispersion: Mean, Variance and Standard Deviation",
        chapter_name="Statistics and Probability",
        subject_code="mathematics",
        stem_patterns=(
            re.compile(r"\bvariance\b|\bstandard\s+deviation\b|\bmean\s+and\s+variance\b|\bobservations\b", re.I),
            re.compile(r"\bmean\s+deviation\b|\bmedian\b|\bfrequency\s+distribution\b|\bmean\s+of\b", re.I),
        ),
        formula_patterns=(re.compile(r"σ\^?2|∑x_?i\^?2|\bVar\b"),),
        option_patterns=(re.compile(r"\bvariance\b|\bstandard\s+deviation\b", re.I),),
        reasoning_patterns=(
            re.compile(r"\bvariance\b|\bmean\b", re.I),
            re.compile(r"\bstandard\s+deviation\b|\bsigma\b", re.I),
        ),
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
