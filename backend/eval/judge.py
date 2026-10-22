import json
import re
from dataclasses import dataclass

from groq import Groq

from app.config import settings
from app.generate import build_context

from .retry import with_retry

_REFUSAL = re.compile(r"(could not|couldn't|cannot|can't|unable to) find", re.IGNORECASE)

JUDGE_PROMPT = """You are grading an answer produced by a document question-answering system.

Definitions:
- faithful: every factual claim in the answer is supported by the passages below. The answer must not rely on outside knowledge.
- relevant: the answer addresses the question and agrees with the reference answer in substance. An answer that says it could not find the information is not relevant.

Question:
{question}

Reference answer:
{reference}

Passages:
{passages}

Answer to grade:
{answer}

Respond with only this JSON object and nothing else: {{"faithful": true or false, "relevant": true or false}}"""


@dataclass(frozen=True)
class Verdict:
    faithful: bool
    relevant: bool


def is_refusal(answer: str) -> bool:
    return _REFUSAL.search(answer) is not None


def parse_verdict(text: str) -> Verdict | None:
    decoder = json.JSONDecoder()
    last = None
    for m in re.finditer(r"\{", text):
        try:
            obj, _ = decoder.raw_decode(text, m.start())
        except ValueError:
            continue
        if isinstance(obj, dict):
            last = obj
    if last is None:
        return None
    faithful, relevant = last.get("faithful"), last.get("relevant")
    if isinstance(faithful, bool) and isinstance(relevant, bool):
        return Verdict(faithful, relevant)
    return None


def build_judge_prompt(question: str, reference: str, answer: str, passages: list[dict]) -> str:
    return JUDGE_PROMPT.format(
        question=question, reference=reference, passages=build_context(passages), answer=answer
    )


def judge_answer(
    question: str,
    reference: str,
    answer: str,
    passages: list[dict],
    *,
    client: Groq | None = None,
) -> Verdict | None:
    client = client or Groq(api_key=settings.groq_api_key)
    prompt = build_judge_prompt(question, reference, answer, passages)
    for _ in range(2):
        resp = with_retry(
            lambda: client.chat.completions.create(
                model=settings.judge_model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0,
                max_tokens=2048,
            )
        )
        verdict = parse_verdict(resp.choices[0].message.content or "")
        if verdict is not None:
            return verdict
    return None
