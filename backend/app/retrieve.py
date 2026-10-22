from . import store
from .config import settings
from .embed import embed_query


def rrf(rankings: list[list[dict]], k: int = 60) -> list[dict]:
    """Reciprocal rank fusion over several ranked lists of chunks (keyed by id)."""
    scores: dict[int, float] = {}
    items: dict[int, dict] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking):
            scores[item["id"]] = scores.get(item["id"], 0.0) + 1.0 / (k + rank + 1)
            items[item["id"]] = item
    ordered = sorted(scores, key=scores.get, reverse=True)
    return [items[i] for i in ordered]


def retrieve(query: str, doc_ids: list[str], top_k: int | None = None) -> list[dict]:
    top_k = top_k or settings.top_k
    pool = top_k * 4
    vec = store.vector_search(embed_query(query), doc_ids, pool)
    kw = store.keyword_search(query, doc_ids, pool)
    return rrf([vec, kw])[:top_k]
