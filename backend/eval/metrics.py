from collections.abc import Collection


def reciprocal_rank(retrieved: list[dict], doc_id: str, gold_pages: Collection[int]) -> float:
    """1/rank of the first retrieved item from doc_id on a gold page; 0.0 if none."""
    for rank, item in enumerate(retrieved, start=1):
        if item["doc_id"] == doc_id and item["page"] in gold_pages:
            return 1.0 / rank
    return 0.0


def summarize_retrieval(rrs: list[float], k: int) -> dict:
    if not rrs:
        raise ValueError("rrs must not be empty")
    n = len(rrs)
    return {
        "k": k,
        "hit_rate": sum(1 for r in rrs if r > 0) / n,
        "mrr": sum(rrs) / n,
    }
