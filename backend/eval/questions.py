"""Hand-written evaluation questions over the sample papers."""
import json
from dataclasses import dataclass
from pathlib import Path

_TEXT_FIELDS = ("id", "doc_id", "question", "evidence", "reference")


@dataclass(frozen=True)
class Question:
    id: str
    doc_id: str
    question: str
    gold_pages: frozenset[int]
    evidence: str
    reference: str


def load_questions(path: Path) -> list[Question]:
    """Load questions.json; ValueError on duplicate id, empty gold_pages, or any empty field."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    questions, seen = [], set()
    for entry in raw:
        for field in _TEXT_FIELDS:
            value = entry.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"question {entry.get('id')!r}: empty field {field!r}")
        gold = entry.get("gold_pages") or []
        if not gold:
            raise ValueError(f"question {entry['id']!r}: empty gold_pages")
        if entry["id"] in seen:
            raise ValueError(f"duplicate question id {entry['id']!r}")
        seen.add(entry["id"])
        questions.append(Question(
            id=entry["id"],
            doc_id=entry["doc_id"],
            question=entry["question"],
            gold_pages=frozenset(int(p) for p in gold),
            evidence=entry["evidence"],
            reference=entry["reference"],
        ))
    return questions
