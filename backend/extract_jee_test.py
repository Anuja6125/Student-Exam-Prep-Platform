import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND_DIR))

from app.ingestion.extraction.local_jee_extractor import LocalJEEExtractor

downloads_dir = Path("sample_data/crawler_downloads")
jee_pdf = downloads_dir / "2026_jee-main_ba8b525653_B_Tech_2nd_Apr_2026_Shift_1.pdf"

extractor = LocalJEEExtractor()
manifest = {
    "year": 2026,
    "shift": "shift-1",
    "local_path": str(jee_pdf),
    "content_format": "native_digital_text_questions",
}

print(f"Extracting {jee_pdf.name}...")
bundles = extractor.extract_pdf(jee_pdf, manifest_entry=manifest, use_ocr=False)
print(f"Total Question Bundles extracted: {len(bundles)}")
total_q = sum(len(b.questions) for b in bundles)
print(f"Total Questions: {total_q}")
for b in bundles:
    print(f"Subject: {b.subject} | Questions: {len(b.questions)}")
    if b.questions:
        q0 = b.questions[0]
        q_num = q0.get("question_number")
        stem = q0.get("content", {}).get("stem", "")[:100].replace("\n", " ")
        opts = [o.get("label") for o in q0.get("options", [])]
        ans = q0.get("answer", {})
        print(f"  Sample Q {q_num}: {stem}...")
        print(f"  Options: {opts} | Answer: {ans}")
