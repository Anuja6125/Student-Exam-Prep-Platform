"""Independent official answer-key extraction from source PDFs."""

from __future__ import annotations

import json
import re
import uuid

import fitz
from sqlalchemy import text
from sqlalchemy.orm import Session


_KEY_PAIR_RE = re.compile(
    r"(?:^|\s)(?:Q\.?\s*)?(\d{1,3})\s*[\.\):\-]\s*[\(\[]?([A-D1-4]|-?\d+(?:\.\d+)?)[\)\]]?(?=\s|$)",
    re.MULTILINE,
)
_NTA_KEY_RE = re.compile(r"(\d{7,12})\s+([A-D]|\d{7,12}|-?\d+(?:\.\d+)?)\b")


class AnswerKeyExtractor:
    """Extracts official answer keys from PDF pages without using AI-generated answers."""

    def extract_from_pdf(self, doc: fitz.Document) -> dict[int, str]:
        """Return mapping of question_number -> official answer string ('A'-'D' or numerical)."""
        answers: dict[int, str] = {}
        label_map = {"1": "A", "2": "B", "3": "C", "4": "D"}

        for page_idx in range(len(doc)):
            txt = doc[page_idx].get_text("text") or ""
            if not re.search(r"(?:Answer\s*Key|Correct\s*Answer|Ans\.?\s*Key)", txt, re.IGNORECASE):
                continue
            for m in _KEY_PAIR_RE.finditer(txt):
                q_num = int(m.group(1))
                raw_token = m.group(0)
                val = m.group(2).strip()
                if val in label_map and ("(" in raw_token or "[" in raw_token):
                    val = label_map[val]
                elif val.isalpha():
                    val = val.upper()
                if q_num not in answers:
                    answers[q_num] = val
        return answers

    def apply_to_questions(
        self,
        db: Session,
        *,
        raw_file_id: uuid.UUID,
        answers: dict[int, str],
        dry_run: bool = True,
    ) -> dict[str, int]:
        """Persist official answer keys to unpopulated questions without overwriting existing keys."""
        if not answers:
            return {"matched": 0, "updated": 0, "skipped_existing": 0}

        rows = db.execute(
            text("""
                SELECT q.question_id, q.question_type, q.format_data, q.answer_payload
                FROM exam_data.questions q
                WHERE q.raw_file_id = :fid
            """),
            {"fid": raw_file_id},
        ).fetchall()

        matched = 0
        updated = 0
        skipped_existing = 0

        for r in rows:
            fd = r.format_data if isinstance(r.format_data, dict) else {}
            skey = fd.get("source_question_key", "")
            m = re.search(r":q(\d+)$", str(skey))
            if not m:
                continue
            q_num = int(m.group(1))
            if q_num not in answers:
                continue
            matched += 1
            ans_val = answers[q_num]

            existing_payload = r.answer_payload if isinstance(r.answer_payload, dict) else {}
            if existing_payload:
                skipped_existing += 1
                continue

            if not dry_run:
                if r.question_type == "mcq_single" and ans_val in ("A", "B", "C", "D"):
                    db.execute(
                        text("""
                            UPDATE exam_data.question_options
                            SET is_correct = (option_label = :lbl)
                            WHERE question_id = :qid
                        """),
                        {"lbl": ans_val, "qid": r.question_id},
                    )
                    db.execute(
                        text("""
                            UPDATE exam_data.questions
                            SET answer_payload = CAST(:ap AS jsonb)
                            WHERE question_id = :qid
                        """),
                        {"ap": json.dumps({"correct_option_labels": [ans_val]}), "qid": r.question_id},
                    )
                else:
                    db.execute(
                        text("""
                            UPDATE exam_data.questions
                            SET answer_payload = CAST(:ap AS jsonb)
                            WHERE question_id = :qid
                        """),
                        {"ap": json.dumps({"numerical_answer": ans_val}), "qid": r.question_id},
                    )
            updated += 1

        if not dry_run and updated > 0:
            db.commit()
        return {"matched": matched, "updated": updated, "skipped_existing": skipped_existing}
