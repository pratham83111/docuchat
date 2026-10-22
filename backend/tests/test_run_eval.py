import json

import pytest

from eval.judge import Verdict
from eval.questions import Question
from eval.run_eval import run, run_and_write, write_results

GOOD = "The answer is stated in the paper [1]."
REFUSAL = "I could not find that in the documents."


def make_questions(n):
    return [
        Question(id=f"q{i}", doc_id="d", question=f"question {i}",
                 gold_pages=frozenset({1}), evidence="e", reference="r")
        for i in range(n)
    ]


def chunk(page):
    return {"id": 1, "doc_id": "d", "doc_name": "D", "page": page, "text": "t"}


def retrieve_by_index(pages_per_question):
    def retrieve_fn(query):
        return [chunk(p) for p in pages_per_question[int(query.split()[-1])]]
    return retrieve_fn


def answer_good(question, chunks):
    return GOOD


def judge_ok(question, answer, chunks):
    return Verdict(True, True)


def test_run_computes_metrics():
    retrieve_fn = retrieve_by_index({0: [1, 2], 1: [2, 1], 2: [3, 4]})
    result = run(make_questions(3), retrieve_fn=retrieve_fn, answer_fn=answer_good,
                 judge_fn=judge_ok, k=2)
    assert result["n_questions"] == 3
    assert result["retrieval"]["k"] == 2
    assert result["retrieval"]["hit_rate"] == pytest.approx(2 / 3)
    assert result["retrieval"]["mrr"] == pytest.approx(0.5)


def test_refusal_excluded_from_faithfulness_and_not_relevant():
    questions = make_questions(2)
    judged = []

    def answer_fn(question, chunks):
        return REFUSAL if question == "question 0" else GOOD

    def judge_fn(q, answer, chunks):
        judged.append(q.id)
        return Verdict(True, True)

    result = run(questions, retrieve_fn=lambda q: [chunk(1)], answer_fn=answer_fn,
                 judge_fn=judge_fn, k=1)
    assert judged == ["q1"]
    a = result["answers"]
    assert a["refusal_rate"] == 0.5
    assert a["faithfulness"] == 1.0
    assert a["relevance"] == 0.5
    assert a["n_judged"] == 1
    assert a["n_judge_failures"] == 0


def test_judge_failures_counted_and_excluded():
    def judge_fn(q, answer, chunks):
        if q.id == "q0":
            return None
        return Verdict(faithful=q.id != "q1", relevant=True)

    result = run(make_questions(4), retrieve_fn=lambda q: [chunk(1)], answer_fn=answer_good,
                 judge_fn=judge_fn, k=1, max_judge_failure_rate=0.5)
    a = result["answers"]
    assert a["n_judge_failures"] == 1
    assert a["n_judged"] == 3
    assert a["faithfulness"] == pytest.approx(2 / 3)
    assert a["relevance"] == 1.0


def test_run_raises_when_failures_exceed_rate():
    with pytest.raises(RuntimeError):
        run(make_questions(4), retrieve_fn=lambda q: [chunk(1)], answer_fn=answer_good,
            judge_fn=lambda q, a, c: None, k=1)
    with pytest.raises(RuntimeError):
        run(make_questions(10), retrieve_fn=lambda q: [chunk(1)], answer_fn=answer_good,
            judge_fn=lambda q, a, c: None if q.id in ("q0", "q1") else Verdict(True, True),
            k=1, max_judge_failure_rate=0.1)


def test_run_raises_when_nothing_judged():
    with pytest.raises(RuntimeError):
        run(make_questions(2), retrieve_fn=lambda q: [chunk(1)],
            answer_fn=lambda q, c: REFUSAL, judge_fn=judge_ok, k=1)


def test_failed_run_leaves_existing_results_untouched(tmp_path):
    path = tmp_path / "results.json"
    path.write_text('{"old": true}', encoding="utf-8")
    with pytest.raises(RuntimeError):
        run_and_write(path, metadata={"answer_model": "m"}, questions=make_questions(3),
                      retrieve_fn=lambda q: [chunk(1)], answer_fn=answer_good,
                      judge_fn=lambda q, a, c: None, k=1)
    assert path.read_text(encoding="utf-8") == '{"old": true}'
    assert list(tmp_path.glob("*.tmp")) == []


def test_run_and_write_merges_metadata(tmp_path):
    path = tmp_path / "results.json"
    result = run_and_write(path, metadata={"answer_model": "m"}, questions=make_questions(2),
                           retrieve_fn=lambda q: [chunk(1)], answer_fn=answer_good,
                           judge_fn=judge_ok, k=1)
    assert json.loads(path.read_text(encoding="utf-8")) == result
    assert result["answer_model"] == "m"
    assert result["n_questions"] == 2


def test_write_results_replaces_file_atomically(tmp_path):
    path = tmp_path / "results.json"
    path.write_text('{"old": true}', encoding="utf-8")
    write_results(path, {"new": 1})
    assert json.loads(path.read_text(encoding="utf-8")) == {"new": 1}
    assert list(tmp_path.glob("*.tmp")) == []
    assert [p.name for p in tmp_path.iterdir()] == ["results.json"]
