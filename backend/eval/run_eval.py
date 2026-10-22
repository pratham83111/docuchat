"""Run the retrieval and answer-quality evaluation and write eval/results.json.

Run from the backend directory: python -m eval.run_eval [--limit N]
--limit N is a smoke run: it writes eval/results.smoke.json and never results.json.
"""
import argparse
import json
import os
import sys
import tempfile
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from .judge import Verdict, is_refusal, judge_answer
from .metrics import reciprocal_rank, summarize_retrieval
from .questions import Question, load_questions
from .retry import with_retry

BACKEND_ROOT = Path(__file__).resolve().parent.parent
QUESTIONS_PATH = BACKEND_ROOT / "eval" / "questions.json"
RESULTS_PATH = BACKEND_ROOT / "eval" / "results.json"
SMOKE_PATH = BACKEND_ROOT / "eval" / "results.smoke.json"
MANIFEST_PATH = BACKEND_ROOT / "samples" / "manifest.json"


def run(
    questions: list[Question],
    *,
    retrieve_fn: Callable[[str], list[dict]],
    answer_fn: Callable[[str, list[dict]], str],
    judge_fn: Callable[[Question, str, list[dict]], Verdict | None],
    k: int,
    max_judge_failure_rate: float = 0.1,
    progress: Callable[[str], None] | None = None,
) -> dict:
    rrs: list[float] = []
    n_refusals = n_judged = n_failures = n_faithful = n_relevant = 0
    for i, q in enumerate(questions, start=1):
        chunks = retrieve_fn(q.question)
        rr = reciprocal_rank(chunks, q.doc_id, q.gold_pages)
        rrs.append(rr)
        answer = answer_fn(q.question, chunks)
        if is_refusal(answer):
            n_refusals += 1
            outcome = "refusal"
        else:
            verdict = judge_fn(q, answer, chunks)
            if verdict is None:
                n_failures += 1
                outcome = "judge-failure"
            else:
                n_judged += 1
                n_faithful += verdict.faithful
                n_relevant += verdict.relevant
                outcome = f"faithful={verdict.faithful} relevant={verdict.relevant}"
        if progress:
            progress(f"[{i}/{len(questions)}] {q.id} rr={rr:.2f} {outcome}")

    n = len(questions)
    if n_failures > max_judge_failure_rate * n:
        raise RuntimeError(
            f"{n_failures} of {n} judge calls failed (limit {max_judge_failure_rate:.0%}); "
            "aborting without writing results"
        )
    if n_judged == 0:
        raise RuntimeError("no answers were judged; aborting without writing results")
    return {
        "n_questions": n,
        "retrieval": summarize_retrieval(rrs, k),
        "answers": {
            "faithfulness": n_faithful / n_judged,
            "relevance": n_relevant / (n_judged + n_refusals),
            "refusal_rate": n_refusals / n,
            "n_judged": n_judged,
            "n_judge_failures": n_failures,
        },
    }


def write_results(path: Path, results: dict) -> None:
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def run_and_write(path: Path, *, metadata: dict, **run_kwargs) -> dict:
    results = {**run(**run_kwargs), **metadata}
    write_results(path, results)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the DocuChat evaluation.")
    parser.add_argument("--limit", type=int, default=None,
                        help="run only the first N questions; writes results.smoke.json")
    args = parser.parse_args(argv)

    from app import generate, retrieve, store
    from app.config import settings
    from scripts.seed_samples import load_manifest

    questions = load_questions(QUESTIONS_PATH)
    if args.limit is not None:
        questions = questions[: args.limit]
    doc_ids = [d.id for d in load_manifest(MANIFEST_PATH)]
    out_path = SMOKE_PATH if args.limit is not None else RESULTS_PATH
    metadata = {
        "answer_model": settings.groq_model,
        "judge_model": settings.judge_model,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    try:
        results = run_and_write(
            out_path,
            metadata=metadata,
            questions=questions,
            retrieve_fn=lambda query: retrieve.retrieve(query, doc_ids, settings.top_k),
            answer_fn=lambda question, chunks: with_retry(
                lambda: generate.answer(question, chunks)),
            judge_fn=lambda q, answer, chunks: judge_answer(
                q.question, q.reference, answer, chunks),
            k=settings.top_k,
            progress=lambda line: print(line, flush=True),
        )
    except RuntimeError as exc:
        print(f"Eval failed: {exc}", file=sys.stderr)
        return 1
    finally:
        if store._pool is not None:
            store._pool.close()
    print(json.dumps(results, indent=2))
    print(f"Wrote {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
