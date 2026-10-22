from collections.abc import Iterator

from groq import Groq

from .config import settings

SYSTEM_PROMPT = (
    "You answer questions using only the numbered context passages provided. "
    "Cite the passages you used with plain ASCII square brackets like [1] or [2][3] right "
    "after the claim they support. Write plain prose without markdown formatting. If the passages do not contain the answer, say you could "
    "not find it in the documents. Do not invent facts or citations."
)


def build_context(chunks: list[dict]) -> str:
    return "\n\n".join(
        f"[{i}] ({c['doc_name']}, page {c['page']})\n{c['text']}"
        for i, c in enumerate(chunks, start=1)
    )


def stream_answer(question: str, chunks: list[dict]) -> Iterator[str]:
    client = Groq(api_key=settings.groq_api_key)
    stream = client.chat.completions.create(
        model=settings.groq_model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Context:\n{build_context(chunks)}\n\nQuestion: {question}"},
        ],
        temperature=0.1,
        stream=True,
    )
    for event in stream:
        delta = event.choices[0].delta.content
        if delta:
            yield delta


def answer(question: str, chunks: list[dict]) -> str:
    return "".join(stream_answer(question, chunks))
