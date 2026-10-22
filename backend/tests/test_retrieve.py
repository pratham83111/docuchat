from app.retrieve import rrf


def chunk(i):
    return {"id": i, "text": f"chunk {i}"}


def test_rrf_prefers_items_ranked_high_in_both_lists():
    vec = [chunk(1), chunk(2), chunk(3)]
    kw = [chunk(2), chunk(4)]
    fused = rrf([vec, kw])
    assert fused[0]["id"] == 2


def test_rrf_dedupes_and_keeps_all():
    fused = rrf([[chunk(1), chunk(2)], [chunk(2), chunk(3)]])
    assert sorted(c["id"] for c in fused) == [1, 2, 3]


def test_rrf_handles_empty_lists():
    assert rrf([[], []]) == []
