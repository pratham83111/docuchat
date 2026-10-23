from io import BytesIO

import pytest
from pypdf import PdfWriter

from app.ingest import PdfRejected, inspect_pdf, split_text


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


def _pdf(pages: int, password: str | None = None) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=72, height=72)
    if password:
        writer.encrypt(password)
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_inspect_pdf_counts_pages():
    assert inspect_pdf(_pdf(3), 100) == 3


def test_inspect_pdf_rejects_encrypted():
    with pytest.raises(PdfRejected, match="Password-protected PDFs are not supported."):
        inspect_pdf(_pdf(1, password="secret"), 100)


def test_inspect_pdf_rejects_too_many_pages():
    with pytest.raises(PdfRejected) as e:
        inspect_pdf(_pdf(101), 100)
    assert str(e.value) == "This PDF has more than 100 pages. The limit is 100."


@pytest.mark.parametrize("data", [b"not a pdf", b"%PDF-1.4\n1 0 obj\ntruncated", _pdf(2)[:80]])
def test_inspect_pdf_rejects_garbage(data):
    with pytest.raises(PdfRejected, match="Could not read this PDF."):
        inspect_pdf(data, 100)
