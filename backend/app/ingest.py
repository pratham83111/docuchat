from dataclasses import dataclass
from io import BytesIO

from pypdf import PdfReader


@dataclass
class Chunk:
    page: int
    text: str


def extract_pages(data: bytes) -> list[tuple[int, str]]:
    reader = PdfReader(BytesIO(data))
    pages = []
    for i, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            pages.append((i, text))
    return pages


def split_text(text: str, size: int, overlap: int) -> list[str]:
    if size <= overlap:
        raise ValueError("chunk size must be larger than overlap")
    if len(text) <= size:
        return [text]
    chunks, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            # prefer to break on a sentence or line boundary near the end
            cut = max(text.rfind(". ", start, end), text.rfind("\n", start, end))
            if cut > start + size // 2:
                end = cut + 1
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        start = end - overlap
    return [c for c in chunks if c]


def chunk_pdf(data: bytes, size: int, overlap: int) -> list[Chunk]:
    out = []
    for page, text in extract_pages(data):
        for piece in split_text(text, size, overlap):
            out.append(Chunk(page=page, text=piece))
    return out
