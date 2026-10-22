import json

import pytest

from eval.judge import Verdict
from eval.questions import Question
from eval.run_eval import run, run_and_write, run_retrieval, write_results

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


def test_run_retrieval_computes_metrics():
    retrieve_fn = retrieve_by_index({0: [1, 2], 1: [2, 1], 2: [3, 4]})
    result = run_retrieval(make_questions(3), retrieve_fn=retrieve_fn, k=2)
    assert result == {
        "n_questions": 3,
        "retrieval": {"k": 2, "hit_rate": pytest.approx(2 / 3), "mrr": pytest.approx(0.5)},
    }


def test_retrieval_only_writes_nothing(tmp_path, monkeypatch, capsys):
    from app import generate, retrieve
    from eval import run_eval

    monkeypatch.setattr(run_eval, "RESULTS_PATH", tmp_path / "results.json")
    monkeypatch.setattr(run_eval, "SMOKE_PATH", tmp_path / "results.smoke.json")
    monkeypatch.setattr(retrieve, "retrieve", lambda query, doc_ids, top_k: [])

    def no_llm(*args, **kwargs):
        raise AssertionError("retrieval-only mode must not call the LLM")

    monkeypatch.setattr(generate, "answer", no_llm)

    assert run_eval.main(["--retrieval-only"]) == 0

    assert list(tmp_path.iterdir()) == []
    printed = json.loads(capsys.readouterr().out)
    assert printed["n_questions"] == 30
    assert printed["retrieval"]["hit_rate"] == 0.0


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


def test_run_returns_per_question_details():
    questions = make_questions(3)

    def answer_fn(question, chunks):
        return REFUSAL if question == "question 1" else GOOD

    def judge_fn(q, answer, chunks):
        return None if q.id == "q2" else Verdict(True, False)

    result = run(questions, retrieve_fn=retrieve_by_index({0: [2, 1], 1: [3], 2: [1]}),
                 answer_fn=answer_fn, judge_fn=judge_fn, k=2, max_judge_failure_rate=0.5)
    assert result["details"] == [
        {"id": "q0", "doc_id": "d", "rr": 0.5,
         "retrieved": [{"doc_id": "d", "page": 2}, {"doc_id": "d", "page": 1}],
         "answer": GOOD, "refusal": False,
         "verdict": {"faithful": True, "relevant": False}},
        {"id": "q1", "doc_id": "d", "rr": 0.0, "retrieved": [{"doc_id": "d", "page": 3}],
         "answer": REFUSAL, "refusal": True, "verdict": None},
        {"id": "q2", "doc_id": "d", "rr": 1.0, "retrieved": [{"doc_id": "d", "page": 1}],
         "answer": GOOD, "refusal": False, "verdict": None},
    ]


def test_run_and_write_writes_details_next_to_results(tmp_path):
    path = tmp_path / "results.json"
    result = run_and_write(path, metadata={"answer_model": "m"}, questions=make_questions(2),
                           retrieve_fn=lambda q: [chunk(1)], answer_fn=answer_good,
                           judge_fn=judge_ok, k=1)
    written = json.loads(path.read_text(encoding="utf-8"))
    assert "details" not in written
    assert "details" not in result
    details = json.loads((tmp_path / "results.details.json").read_text(encoding="utf-8"))
    assert [d["id"] for d in details["questions"]] == ["q0", "q1"]
    assert details["answer_model"] == "m"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["results.details.json", "results.json"]


def test_failed_run_leaves_results_and_details_untouched(tmp_path):
    path = tmp_path / "results.json"
    details_path = tmp_path / "results.details.json"
    path.write_text('{"old": true}', encoding="utf-8")
    details_path.write_text('{"old details": true}', encoding="utf-8")
    with pytest.raises(RuntimeError):
        run_and_write(path, metadata={}, questions=make_questions(3),
                      retrieve_fn=lambda q: [chunk(1)], answer_fn=answer_good,
                      judge_fn=lambda q, a, c: None, k=1)
    assert path.read_text(encoding="utf-8") == '{"old": true}'
    assert details_path.read_text(encoding="utf-8") == '{"old details": true}'
    assert list(tmp_path.glob("*.tmp")) == []


def test_smoke_run_never_touches_real_files(tmp_path, monkeypatch):
    import eval.run_eval as run_eval

    real = tmp_path / "results.json"
    real_details = tmp_path / "results.details.json"
    real.write_text('{"real": true}', encoding="utf-8")
    real_details.write_text('{"real details": true}', encoding="utf-8")
    monkeypatch.setattr(run_eval, "RESULTS_PATH", real)
    monkeypatch.setattr(run_eval, "SMOKE_PATH", tmp_path / "results.smoke.json")
    assert run_eval.details_path_for(run_eval.SMOKE_PATH) == tmp_path / "results.smoke.details.json"
    assert run_eval.details_path_for(run_eval.RESULTS_PATH) == real_details
    run_and_write(run_eval.SMOKE_PATH, metadata={}, questions=make_questions(1),
                  retrieve_fn=lambda q: [chunk(1)], answer_fn=answer_good, judge_fn=judge_ok, k=1)
    assert real.read_text(encoding="utf-8") == '{"real": true}'
    assert real_details.read_text(encoding="utf-8") == '{"real details": true}'
    assert (tmp_path / "results.smoke.details.json").exists()
