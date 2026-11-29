import json
from pathlib import Path
from collections import defaultdict
import psycopg
from app.core.config import get_settings

def audit_historical_coverage():
    # 1. Inspect manifest for JEE Main historical papers
    manifest_path = Path("sample_data/jee_main_papers/source_manifest.json")
    jee_by_year = defaultdict(lambda: {"discovered": 0, "downloaded": 0})
    if manifest_path.exists():
        with open(manifest_path) as f:
            m = json.load(f)
            for p in m.get("verified_pdfs", []):
                yr = int(p.get("year", 0))
                jee_by_year[yr]["discovered"] += 1
                if Path(p.get("local_path", "")).exists():
                    jee_by_year[yr]["downloaded"] += 1

    # 2. Inspect crawler downloads directory for NEET, UPSC, and CBSE
    downloads_dir = Path("sample_data/crawler_downloads")
    downloads = list(downloads_dir.glob("*.pdf"))

    # 3. Inspect Supabase for extracted and verified questions by exam and year
    settings = get_settings()
    db_url = str(settings.sqlalchemy_database_uri).replace("postgresql+psycopg://", "postgresql://")
    
    questions_by_exam_year = defaultdict(lambda: {"total": 0, "verified": 0})
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT e.code, s.exam_year, q.validation_status, count(*)
                FROM exam_data.questions q
                JOIN exam_data.paper_questions pq ON q.question_id = pq.question_id
                JOIN exam_data.exam_papers p ON pq.paper_id = p.paper_id
                JOIN exam_data.exam_sessions s ON p.session_id = s.session_id
                JOIN exam_data.exams e ON s.exam_id = e.exam_id
                GROUP BY e.code, s.exam_year, q.validation_status;
            """)
            for code, yr, status, count in cur.fetchall():
                key = (code, yr)
                questions_by_exam_year[key]["total"] += count
                if status == "verified":
                    questions_by_exam_year[key]["verified"] += count

    print("=== HISTORICAL COVERAGE AUDIT DATA ===")
    print("JEE by Year (Manifest & Local Files):")
    for yr in sorted(jee_by_year.keys(), reverse=True):
        print(f"  Year {yr}: Discovered={jee_by_year[yr]['discovered']}, Downloaded={jee_by_year[yr]['downloaded']}")

    print("\nDatabase Persisted Questions by Exam & Year:")
    for (code, yr), counts in sorted(questions_by_exam_year.items()):
        print(f"  Exam: {code} ({yr}) -> Total Extracted={counts['total']}, Verified={counts['verified']}")

if __name__ == "__main__":
    audit_historical_coverage()
