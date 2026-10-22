import pytest

from eval.metrics import reciprocal_rank, summarize_retrieval


def _r(doc_id, page):
    return {"doc_id": doc_id, "page": page}


def test_match_at_rank_two():
    retrieved = [_r("a", 1), _r("a", 3), _r("a", 5)]
    assert reciprocal_rank(retrieved, "a", {3}) == 0.5


def test_same_page_different_doc_not_credited():
    retrieved = [_r("b", 3), _r("c", 3)]
    assert reciprocal_rank(retrieved, "a", {3}) == 0.0


def test_no_gold_page_returns_zero():
    retrieved = [_r("a", 1), _r("a", 2)]
    assert reciprocal_rank(retrieved, "a", {7}) == 0.0


def test_earliest_gold_match_wins():
    retrieved = [_r("a", 1), _r("a", 9), _r("a", 4)]
    assert reciprocal_rank(retrieved, "a", [4, 9]) == 0.5


def test_summarize_retrieval():
    assert summarize_retrieval([1.0, 0.5, 0.0], 5) == {
        "k": 5,
        "hit_rate": 2 / 3,
        "mrr": 0.5,
    }


def test_summarize_empty_raises():
    with pytest.raises(ValueError):
        summarize_retrieval([], 5)
