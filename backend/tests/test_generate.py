from app.generate import build_context


def test_build_context_numbers_passages_with_source_and_page():
    ctx = build_context([
        {"doc_name": "a.pdf", "page": 3, "text": "alpha"},
        {"doc_name": "b.pdf", "page": 1, "text": "beta"},
    ])
    assert "[1] (a.pdf, page 3)\nalpha" in ctx
    assert "[2] (b.pdf, page 1)\nbeta" in ctx
