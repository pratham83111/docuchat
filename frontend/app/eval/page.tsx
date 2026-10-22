"use client";

import { useEffect, useState } from "react";
import { EvalResults, getEval } from "@/lib/api";

const pct = (x: number) => `${(x * 100).toFixed(1)}%`;

function Row({
  title,
  value,
  fill,
  children,
}: {
  title: string;
  value: string;
  // omit for measures where higher is worse, so the value is not drawn as a score bar
  fill?: number;
  children: React.ReactNode;
}) {
  return (
    <div className="grid gap-x-8 gap-y-2 border-t border-rule py-6 sm:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
      <div>
        <h2 className="text-base font-semibold">{title}</h2>
        <p className="mt-1 max-w-[44ch] font-serif text-[0.9375rem] leading-relaxed text-ink-soft">
          {children}
        </p>
      </div>
      <div className="self-center">
        <p className="mb-2 font-serif text-3xl font-semibold tabular-nums">{value}</p>
        {fill !== undefined && (
          <div
            className="h-2 rounded-full bg-rule/60"
            role="meter"
            aria-label={title}
            aria-valuemin={0}
            aria-valuemax={1}
            aria-valuenow={fill}
          >
            <div className="h-full rounded-full bg-highlighter" style={{ width: `${Math.min(fill, 1) * 100}%` }} />
          </div>
        )}
      </div>
    </div>
  );
}

export default function EvalPage() {
  const [results, setResults] = useState<EvalResults | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getEval()
      .then(setResults)
      .catch((e) => setError(e.message));
  }, []);

  return (
    <main className="mx-auto w-full max-w-6xl flex-1 px-5 pb-16 pt-10">
      <h1 className="font-serif text-4xl font-semibold leading-tight tracking-tight text-balance">
        How well the answers hold up
      </h1>
      <p className="mt-3 max-w-[56ch] text-ink-soft">
        A fixed set of hand-written questions is run against the sample documents. Retrieval is checked
        against the page that holds the answer, and an LLM judge grades the written answers.
      </p>

      <div className="mt-10">
        {error && (
          <p role="alert" className="text-sm text-danger">
            {error}
          </p>
        )}
        {results === undefined && !error && <p className="text-sm text-ink-soft">Loading results…</p>}
        {results === null && (
          <p className="border-t border-rule pt-6 text-ink-soft">
            No results yet. Run the evaluation script in the backend to generate them.
          </p>
        )}
        {results && (
          <>
            <Row
              title={`Right page in the top ${results.retrieval.k}`}
              value={pct(results.retrieval.hit_rate)}
              fill={results.retrieval.hit_rate}
            >
              How often the page holding the answer was among the passages handed to the model.
            </Row>
            <Row
              title="Right page ranked early"
              value={results.retrieval.mrr.toFixed(3)}
              fill={results.retrieval.mrr}
            >
              Mean reciprocal rank. A score of 1 means the correct page was always the first result.
            </Row>
            <Row
              title="Answers backed by the sources"
              value={pct(results.answers.faithfulness)}
              fill={results.answers.faithfulness}
            >
              Share of answers whose claims are supported by the passages the model was given.
            </Row>
            <Row
              title="Answers that address the question"
              value={pct(results.answers.relevance)}
              fill={results.answers.relevance}
            >
              Share of answers that respond to what was asked.
            </Row>
            {results.answers.refusal_rate !== undefined && (
              <Row
                title="Questions left unanswered"
                value={pct(results.answers.refusal_rate)}
              >
                Share of questions where the model said the documents did not contain the answer. Counted as
                not relevant and left out of the faithfulness score.
              </Row>
            )}
            <p className="border-t border-rule pt-4 text-sm text-ink-soft">
              {results.n_questions} questions, run on {new Date(results.generated_at).toLocaleDateString()}.
              {results.answer_model && results.judge_model && (
                <> Answers by {results.answer_model}, judged by {results.judge_model}.</>
              )}
            </p>
          </>
        )}
      </div>
    </main>
  );
}
