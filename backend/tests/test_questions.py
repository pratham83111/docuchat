import json
import re
from pathlib import Path

import pytest

from app.ingest import extract_pages
from eval.questions import load_questions

BACKEND_ROOT = Path(__file__).resolve().parent.parent
QUESTIONS_PATH = BACKEND_ROOT / "eval" / "questions.json"
MANIFEST_PATH = BACKEND_ROOT / "samples" / "manifest.json"
DOWNLOADS = BACKEND_ROOT / "samples" / "downloads"


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _entry(**overrides):
    entry = {
        "id": "q1",
        "doc_id": "sample-bert",
        "question": "What is asked?",
        "gold_pages": [1],
        "evidence": "some words on the page",
        "reference": "An answer.",
    }
    entry.update(overrides)
    return entry


def test_load_questions_rejects_empty_gold_pages(tmp_path):
    path = tmp_path / "questions.json"
    path.write_text(json.dumps([_entry(gold_pages=[])]), encoding="utf-8")
    with pytest.raises(ValueError):
        load_questions(path)


def test_question_set_shape():
    questions = load_questions(QUESTIONS_PATH)
    assert len(questions) == 30
    assert len({q.id for q in questions}) == 30
    manifest_ids = [d["id"] for d in json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))]
    for doc_id in manifest_ids:
        assert sum(q.doc_id == doc_id for q in questions) == 10
    assert {q.doc_id for q in questions} == set(manifest_ids)


def test_evidence_appears_on_gold_page():
    questions = load_questions(QUESTIONS_PATH)
    pages_by_doc = {}
    for q in questions:
        if q.doc_id not in pages_by_doc:
            pdf = DOWNLOADS / f"{q.doc_id}.pdf"
            if not pdf.exists():
                pytest.skip("run scripts.seed_samples first")
            pages_by_doc[q.doc_id] = {n: _norm(t) for n, t in extract_pages(pdf.read_bytes())}
        pages = pages_by_doc[q.doc_id]
        evidence = _norm(q.evidence)
        assert any(evidence in pages.get(p, "") for p in q.gold_pages), q.id


def test_evidence_not_copied_into_question():
    for q in load_questions(QUESTIONS_PATH):
        assert _norm(q.evidence).lower() not in q.question.lower(), q.id
