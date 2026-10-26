"""Run the retrieval and answer-quality evaluation and write eval/results.json.

Run from the backend directory: python -m eval.run_eval [--limit N]
Per-question details go to eval/results.details.json, written together with results.json.
--limit N is a smoke run: it writes eval/results.smoke.json (and its details file) and never
results.json.
"""
import argparse
import json
import os
import sys
import tempfile
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import groq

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
    details: list[dict] = []
    n_refusals = n_judged = n_failures = n_faithful = n_relevant = 0
    for i, q in enumerate(questions, start=1):
        chunks = retrieve_fn(q.question)
        rr = reciprocal_rank(chunks, q.doc_id, q.gold_pages)
        rrs.append(rr)
        answer = answer_fn(q.question, chunks)
        verdict = None
        refusal = is_refusal(answer)
        if refusal:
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
        details.append({
            "id": q.id,
            "doc_id": q.doc_id,
            "rr": rr,
            "retrieved": [{"doc_id": c["doc_id"], "page": c["page"]} for c in chunks],
            "answer": answer,
            "refusal": refusal,
            "verdict": None if verdict is None
            else {"faithful": verdict.faithful, "relevant": verdict.relevant},
        })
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
        "details": details,
    }


def run_retrieval(questions: list[Question], *, retrieve_fn: Callable[[str], list[dict]],
                  k: int) -> dict:
    """Score retrieval only: no answers, no judge, no LLM calls."""
    rrs = [reciprocal_rank(retrieve_fn(q.question), q.doc_id, q.gold_pages) for q in questions]
    return {"n_questions": len(questions), "retrieval": summarize_retrieval(rrs, k)}


def details_path_for(path: Path) -> Path:
    """results.json -> results.details.json; results.smoke.json -> results.smoke.details.json."""
    path = Path(path)
    return path.with_name(f"{path.stem}.details{path.suffix}")


def _write_temp(path: Path, data: dict) -> str:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
    except BaseException:
        os.unlink(tmp)
        raise
    return tmp


def write_results(path: Path, results: dict, details: dict | None = None) -> None:
    """Write results (and details, if given) to temp files, then replace the targets."""
    path = Path(path)
    pending = [(path, results)]
    if details is not None:
        pending.insert(0, (details_path_for(path), details))
    temps: list[tuple[str, Path]] = []
    try:
        for target, data in pending:
            temps.append((_write_temp(target, data), target))
        for tmp, target in temps:
            os.replace(tmp, target)
    finally:
        for tmp, _ in temps:
            if os.path.exists(tmp):
                os.unlink(tmp)


def run_and_write(path: Path, *, metadata: dict, **run_kwargs) -> dict:
    """Run, then write results (without details) and the details file, only after success."""
    outcome = run(**run_kwargs)
    details = {**metadata, "questions": outcome.pop("details")}
    results = {**outcome, **metadata}
    write_results(path, results, details)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the DocuChat evaluation.")
    parser.add_argument("--limit", type=int, default=None,
                        help="run only the first N questions; writes results.smoke.json")
    parser.add_argument("--retrieval-only", action="store_true",
                        help="score retrieval only (no LLM calls); prints metrics, writes nothing")
    args = parser.parse_args(argv)

    from app import generate, retrieve, store
    from app.config import settings
    from scripts.seed_samples import load_manifest

    questions = load_questions(QUESTIONS_PATH)
    if args.limit is not None:
        questions = questions[: args.limit]
    doc_ids = [d.id for d in load_manifest(MANIFEST_PATH)]

    def retrieve_fn(query: str) -> list[dict]:
        return retrieve.retrieve(query, doc_ids, settings.top_k)

    if args.retrieval_only:
        try:
            results = run_retrieval(questions, retrieve_fn=retrieve_fn, k=settings.top_k)
        finally:
            if store._pool is not None:
                store._pool.close()
        print(json.dumps(results, indent=2))
        return 0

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
            retrieve_fn=retrieve_fn,
            # answer() reports a rate-limited or unreachable model as ModelsUnavailable
            answer_fn=lambda question, chunks: with_retry(
                lambda: generate.answer(question, chunks),
                retry_on=(groq.RateLimitError, groq.APIConnectionError,
                          generate.ModelsUnavailable)),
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
    print(f"Wrote {out_path} and {details_path_for(out_path)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
