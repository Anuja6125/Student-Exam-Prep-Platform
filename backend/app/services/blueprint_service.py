"""Official and Configurable Exam Blueprints for SEPP Dynamic Mock Generation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class BlueprintSection:
    """Specification for one section in an exam blueprint."""

    section_id: str
    section_name: str
    subject: str
    question_count: int
    allowed_question_types: tuple[str, ...] = ("mcq_single",)
    positive_marks: float = 4.0
    negative_marks: float = 1.0
    difficulty_distribution: dict[str, float] = field(
        default_factory=lambda: {"easy": 0.30, "medium": 0.50, "hard": 0.20}
    )
    attempt_limit: int | None = None
    is_compulsory: bool = True
    chapter_filter: str | None = None


@dataclass(frozen=True)
class ExamBlueprint:
    """Full blueprint specification for an authentic or custom examination."""

    blueprint_id: str
    display_name: str
    exam_code: str
    total_questions: int
    total_marks: float
    duration_minutes: int
    negative_marking_enabled: bool
    sections: tuple[BlueprintSection, ...]
    is_authentic: bool = True
    conducting_body: str = "NTA"
    blueprint_notes: str | None = None


# Official JEE Main Full Blueprint (NTA Pattern: 3 subjects x [20 MCQ + 5 Numerical] = 75 Qs, 300 Marks, 180 Min)
JEE_MAIN_FULL_BLUEPRINT = ExamBlueprint(
    blueprint_id="jee_main_full",
    display_name="JEE Main Official Paper-1 (B.E./B.Tech)",
    exam_code="jee_main",
    total_questions=75,
    total_marks=300.0,
    duration_minutes=180,
    negative_marking_enabled=True,
    conducting_body="NTA",
    blueprint_notes="Standard NTA pattern: 20 MCQs and 5 Numerical questions per subject (+4/-1).",
    sections=(
        BlueprintSection(
            section_id="phys_sec_a",
            section_name="Physics - Section A (MCQs)",
            subject="Physics",
            question_count=20,
            allowed_question_types=("mcq_single", "assertion_reason", "match_following", "multi_statement"),
            positive_marks=4.0,
            negative_marks=1.0,
            difficulty_distribution={"easy": 0.30, "medium": 0.50, "hard": 0.20},
        ),
        BlueprintSection(
            section_id="phys_sec_b",
            section_name="Physics - Section B (Numerical)",
            subject="Physics",
            question_count=5,
            allowed_question_types=("numerical",),
            positive_marks=4.0,
            negative_marks=1.0,
            difficulty_distribution={"easy": 0.20, "medium": 0.60, "hard": 0.20},
        ),
        BlueprintSection(
            section_id="chem_sec_a",
            section_name="Chemistry - Section A (MCQs)",
            subject="Chemistry",
            question_count=20,
            allowed_question_types=("mcq_single", "assertion_reason", "match_following", "multi_statement"),
            positive_marks=4.0,
            negative_marks=1.0,
            difficulty_distribution={"easy": 0.35, "medium": 0.45, "hard": 0.20},
        ),
        BlueprintSection(
            section_id="chem_sec_b",
            section_name="Chemistry - Section B (Numerical)",
            subject="Chemistry",
            question_count=5,
            allowed_question_types=("numerical",),
            positive_marks=4.0,
            negative_marks=1.0,
            difficulty_distribution={"easy": 0.20, "medium": 0.60, "hard": 0.20},
        ),
        BlueprintSection(
            section_id="math_sec_a",
            section_name="Mathematics - Section A (MCQs)",
            subject="Mathematics",
            question_count=20,
            allowed_question_types=("mcq_single", "assertion_reason", "match_following", "multi_statement"),
            positive_marks=4.0,
            negative_marks=1.0,
            difficulty_distribution={"easy": 0.25, "medium": 0.50, "hard": 0.25},
        ),
        BlueprintSection(
            section_id="math_sec_b",
            section_name="Mathematics - Section B (Numerical)",
            subject="Mathematics",
            question_count=5,
            allowed_question_types=("numerical",),
            positive_marks=4.0,
            negative_marks=1.0,
            difficulty_distribution={"easy": 0.20, "medium": 0.60, "hard": 0.20},
        ),
    ),
)

# JEE Main Subject-Level Mock (25 Qs: 20 MCQ + 5 Numerical, 100 Marks, 60 Min)
def make_jee_subject_blueprint(subject: str) -> ExamBlueprint:
    clean_subj = subject.strip().capitalize()
    return ExamBlueprint(
        blueprint_id=f"jee_main_{clean_subj.lower()}",
        display_name=f"JEE Main {clean_subj} Section Mock",
        exam_code="jee_main",
        total_questions=25,
        total_marks=100.0,
        duration_minutes=60,
        negative_marking_enabled=True,
        conducting_body="NTA",
        blueprint_notes=f"Single-subject 25-question JEE mock for {clean_subj} (20 MCQs + 5 Numerical).",
        sections=(
            BlueprintSection(
                section_id=f"{clean_subj.lower()}_sec_a",
                section_name=f"{clean_subj} - Section A (MCQs)",
                subject=clean_subj,
                question_count=20,
                allowed_question_types=("mcq_single", "assertion_reason", "match_following", "multi_statement"),
                positive_marks=4.0,
                negative_marks=1.0,
            ),
            BlueprintSection(
                section_id=f"{clean_subj.lower()}_sec_b",
                section_name=f"{clean_subj} - Section B (Numerical)",
                subject=clean_subj,
                question_count=5,
                allowed_question_types=("numerical",),
                positive_marks=4.0,
                negative_marks=1.0,
            ),
        ),
    )

# Chapter/Topic Diagnostic Quiz (5 to 25 Qs, 100% focused on chapter)
def make_chapter_diagnostic_blueprint(
    subject: str,
    chapter: str,
    question_count: int = 10,
    duration_minutes: int = 30,
) -> ExamBlueprint:
    clean_subj = subject.strip().capitalize()
    clean_chap = chapter.strip()
    return ExamBlueprint(
        blueprint_id=f"chapter_quiz_{clean_subj.lower()}_{clean_chap.lower().replace(' ', '_')[:30]}",
        display_name=f"{clean_chap} Topic Mastery Quiz",
        exam_code="jee_main",
        total_questions=question_count,
        total_marks=float(question_count * 4),
        duration_minutes=duration_minutes,
        negative_marking_enabled=True,
        conducting_body="SEPP",
        blueprint_notes=f"Topic-level diagnostic quiz on {clean_chap} ({clean_subj}).",
        sections=(
            BlueprintSection(
                section_id="diagnostic_section",
                section_name=f"{clean_chap} Core Evaluation",
                subject=clean_subj,
                question_count=question_count,
                allowed_question_types=("mcq_single", "numerical", "assertion_reason", "multi_statement"),
                positive_marks=4.0,
                negative_marks=1.0,
                chapter_filter=clean_chap,
            ),
        ),
    )

# NEET UG Full Mock Blueprint (NTA Pattern: 180 questions, 720 Marks, 200 Min)
NEET_UG_FULL_BLUEPRINT = ExamBlueprint(
    blueprint_id="neet_ug_full",
    display_name="NEET (UG) Full Examination Mock",
    exam_code="neet",
    total_questions=180,
    total_marks=720.0,
    duration_minutes=200,
    negative_marking_enabled=True,
    conducting_body="NTA",
    blueprint_notes="Standard NEET pattern: Physics (45), Chemistry (45), Biology (90).",
    sections=(
        BlueprintSection(
            section_id="neet_phys",
            section_name="Physics",
            subject="Physics",
            question_count=45,
            positive_marks=4.0,
            negative_marks=1.0,
        ),
        BlueprintSection(
            section_id="neet_chem",
            section_name="Chemistry",
            subject="Chemistry",
            question_count=45,
            positive_marks=4.0,
            negative_marks=1.0,
        ),
        BlueprintSection(
            section_id="neet_bio",
            section_name="Biology",
            subject="Biology",
            question_count=90,
            positive_marks=4.0,
            negative_marks=1.0,
        ),
    ),
)


AUTHENTIC_BLUEPRINTS: dict[str, ExamBlueprint] = {
    "jee_main_full": JEE_MAIN_FULL_BLUEPRINT,
    "jee_main_physics": make_jee_subject_blueprint("Physics"),
    "jee_main_chemistry": make_jee_subject_blueprint("Chemistry"),
    "jee_main_mathematics": make_jee_subject_blueprint("Mathematics"),
    "neet_ug_full": NEET_UG_FULL_BLUEPRINT,
}


def get_blueprint(blueprint_id: str) -> ExamBlueprint | None:
    """Retrieve an authentic blueprint by identifier."""
    clean = blueprint_id.strip().lower()
    if clean.startswith("jee_main_subject_"):
        clean = clean.replace("jee_main_subject_", "jee_main_")
    return AUTHENTIC_BLUEPRINTS.get(clean)


def list_available_blueprints() -> list[dict[str, Any]]:
    """Enumerate all available official and standardized blueprints."""
    out = []
    for bp in AUTHENTIC_BLUEPRINTS.values():
        out.append(
            {
                "blueprint_id": bp.blueprint_id,
                "display_name": bp.display_name,
                "exam_code": bp.exam_code,
                "total_questions": bp.total_questions,
                "total_marks": bp.total_marks,
                "duration_minutes": bp.duration_minutes,
                "negative_marking_enabled": bp.negative_marking_enabled,
                "conducting_body": bp.conducting_body,
                "sections_count": len(bp.sections),
                "blueprint_notes": bp.blueprint_notes,
            }
        )
    return out
