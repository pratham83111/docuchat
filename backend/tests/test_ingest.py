import pytest

from app.ingest import split_text


def test_short_text_is_one_chunk():
    assert split_text("hello world", 100, 10) == ["hello world"]


def test_long_text_splits_with_overlap():
    text = ". ".join(f"Sentence number {i}" for i in range(200))
    chunks = split_text(text, 300, 50)
    assert len(chunks) > 1
    assert all(len(c) <= 300 for c in chunks)
    # nothing is lost: every sentence appears in at least one chunk
    for i in range(200):
        assert any(f"Sentence number {i}" in c for c in chunks)


def test_overlap_must_be_smaller_than_size():
    with pytest.raises(ValueError):
        split_text("x" * 500, 100, 100)
