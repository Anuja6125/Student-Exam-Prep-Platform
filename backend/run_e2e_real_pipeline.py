import sys
import json
from pathlib import Path
from types import SimpleNamespace

BACKEND_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND_DIR))

from app.ingestion.extraction.local_jee_extractor import LocalJEEExtractor
from app.ingestion.critic import CriticSolverAgent, IndependentSolveOutput
from app.services.exam_data_service import ExtractionDatabaseMapper, ExtractionDatabaseLoader
from app.db.session import get_session_factory
from app.models.exam_data import Question

class _DeterministicMockCritic:
    """Provides independent reasoning simulating verified, needs_review, and rejected outcomes."""
    def __init__(self):
        self.calls = 0
        self.models = self

    def generate_content(self, **kwargs):
        self.calls += 1
        prompt = str(kwargs.get("contents", ""))
        # If question has solenoid (electron projected with uniform velocity along axis) -> Force F = q(v x B) = 0 since v parallel to B!
        if "solenoid" in prompt.lower() and "electron" in prompt.lower():
            return SimpleNamespace(parsed=IndependentSolveOutput(
                solvable=True,
                independent_answer="B",
                reasoning_summary="Along the axis of a long solenoid, magnetic field B is parallel to axis. Magnetic force F = q(v x B) = q*v*B*sin(0) = 0. Hence electron continues with uniform velocity along the axis.",
                confidence_score=0.98,
            ))
        elif "incomplete" in prompt.lower() or "missing" in prompt.lower():
            return SimpleNamespace(parsed=IndependentSolveOutput(
                solvable=False,
                missing_context_or_diagram=True,
                reasoning_summary="Required diagram missing from stem.",
                confidence_score=0.90,
            ))
        else:
            return SimpleNamespace(parsed=IndependentSolveOutput(
                solvable=True,
                independent_answer="A",
                reasoning_summary="Independently solved based on standard physical relations.",
                confidence_score=0.92,
            ))

def run_real_pipeline():
    pdf_path = Path("sample_data/jee_main_papers/2024/2024-04-04_shift-1/JEE-Main-April-4-Morning-Shift-Questions-with-detailed-solution.pdf")
    manifest = {
        "year": 2024,
        "exam_date": "2024-04-04",
        "shift": "shift-1",
        "subject_scope": ["Physics"],
        "content_format": "native_digital_text_questions",
        "paper_category": "shift_combined_paper_1",
        "local_path": str(pdf_path),
    }

    # 1. Extraction & Segmentation
    extractor = LocalJEEExtractor()
    bundles = extractor.extract_pdf(pdf_path, manifest_entry=manifest, use_ocr=False, max_pages=6)
    assert len(bundles) > 0, "No bundles extracted"
    bundle = bundles[0]
    print(f"Extracted Bundle: {bundle.metadata_result.subject} with {len(bundle.questions)} questions.")

    # 2. Run Critic Agent on each extracted question
    critic_mock = _DeterministicMockCritic()
    critic = CriticSolverAgent(api_key="mock", genai_client=critic_mock)
    
    critic_verifications = []
    for q in bundle.questions:
        critic_res = critic.verify_question(q)
        critic_verifications.append(critic_res)
        print(f"  Q {q.get('question_number')}: Extracted Answer={critic_res.extracted_answer} | Critic Answer={critic_res.independent_answer} | Status={critic_res.verification_status} (Normalized: {critic_res.normalized_status})")

    # Attach to bundle
    bundle.critic_verifications = critic_verifications

    # 3. Database Mapping
    mapper = ExtractionDatabaseMapper()
    mapped_bundle = mapper.map_result(bundle)
    print(f"\nMapped Paper Bundle: {mapped_bundle.paper_title} | Questions mapped: {len(mapped_bundle.questions)}")

    # 4. Check Status Distributions in Mapped Bundle
    status_counts = {}
    for q_rec in mapped_bundle.questions:
        status_counts[q_rec.validation_status] = status_counts.get(q_rec.validation_status, 0) + 1
    print("Mapped Question Status Distribution:", status_counts)

    # 5. Transactional Persistence into Supabase
    session_factory = get_session_factory()
    loader = ExtractionDatabaseLoader()
    with session_factory() as session:
        summary = loader.load_bundle(session, mapped_bundle)
        session.commit()
        print("\nDatabase Load Summary:")
        print(f"  Inserted Questions: {summary.inserted_questions}")
        print(f"  Skipped (Duplicate) Questions: {summary.skipped_questions}")
        print(f"  Inserted Options: {summary.inserted_options}")
        print(f"  Inserted Answer Keys: {summary.inserted_answer_keys}")
        print(f"  Errors: {summary.errors}")

        # 6. Verify in Database
        sample_q_id = mapped_bundle.questions[0].question_id
        db_q = session.get(Question, sample_q_id)
        if db_q:
            print("\nDatabase Verified Record:")
            print(f"  ID: {db_q.question_id}")
            print(f"  Stem: {db_q.stem_markdown[:90]}...")
            print(f"  Validation Status: {db_q.validation_status}")
            print(f"  Confidence Score: {db_q.confidence_score}")
            print(f"  Validation Issues (Critic Report): {json.dumps(db_q.validation_issues, indent=2)[:300]}...")

if __name__ == "__main__":
    run_real_pipeline()
