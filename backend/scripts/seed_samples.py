"""Seed the pinned public sample papers into the database.

Run from the backend directory: python -m scripts.seed_samples [--reset]
Only rows listed in samples/manifest.json are ever added or deleted.
"""
import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import httpx

BACKEND_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = BACKEND_ROOT / "samples" / "manifest.json"
DEFAULT_DOWNLOADS = BACKEND_ROOT / "samples" / "downloads"
USER_AGENT = "docuchat-seed"


@dataclass(frozen=True)
class SampleDoc:
    id: str
    name: str
    url: str
    sha256: str


def load_manifest(path: Path) -> list[SampleDoc]:
    entries = json.loads(path.read_text(encoding="utf-8"))
    docs = [SampleDoc(e["id"], e["name"], e["url"], e.get("sha256", "")) for e in entries]
    ids = [d.id for d in docs]
    if len(set(ids)) != len(ids):
        raise ValueError("manifest contains duplicate ids")
    return docs


def plan_seed(docs: list[SampleDoc], existing: set[str],
              reset: bool) -> tuple[list[SampleDoc], list[str]]:
    """Return (documents to add, ids to delete); deletions never leave the manifest."""
    if reset:
        return list(docs), [d.id for d in docs if d.id in existing]
    return [d for d in docs if d.id not in existing], []


def download(doc: SampleDoc, dest_dir: Path, client: httpx.Client) -> bytes:
    if not doc.sha256:
        raise ValueError(f"{doc.id}: manifest entry has no pinned sha256")
    cache = dest_dir / f"{doc.id}.pdf"
    if cache.exists():
        cached = cache.read_bytes()
        if hashlib.sha256(cached).hexdigest() == doc.sha256:
            return cached
    response = client.get(doc.url, follow_redirects=True)
    response.raise_for_status()
    data = response.content
    actual = hashlib.sha256(data).hexdigest()
    if actual != doc.sha256:
        raise ValueError(f"{doc.id}: sha256 mismatch (expected {doc.sha256}, got {actual})")
    dest_dir.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(data)
    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed the sample documents.")
    parser.add_argument("--reset", action="store_true",
                        help="delete and re-ingest the manifest's sample documents")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--downloads", type=Path, default=DEFAULT_DOWNLOADS)
    args = parser.parse_args(argv)

    # heavy imports (model, database) stay out of module import so tests run offline
    from app import store
    from app.config import settings
    from app.embed import embed_texts
    from app.ingest import chunk_pdf

    # creates the pgvector extension and tables if missing (idempotent); must run before any
    # pool use, because the pool registers the vector type on every new connection
    store.init_schema()
    error: BaseException | None = None
    try:
        docs = load_manifest(args.manifest)
        to_add, _ = plan_seed(docs, store.existing_document_ids(), args.reset)
        if not to_add:
            print("Nothing to add.")
            return 0
        # download and embed everything first: a failure here must not touch the database
        prepared = []
        with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=60) as client:
            for doc in to_add:
                data = download(doc, args.downloads, client)
                chunks = chunk_pdf(data, settings.chunk_chars, settings.chunk_overlap)
                vectors = embed_texts([c.text for c in chunks])
                prepared.append((doc, [(c.page, c.text, v) for c, v in zip(chunks, vectors)]))
        # replacing is atomic per document: delete (sample rows only) and insert share a transaction
        for doc, rows in prepared:
            store.replace_sample_document(doc.id, doc.name, rows)
            print(f"{doc.name}: {len(rows)} chunks")
    except BaseException as exc:
        error = exc
        raise
    finally:
        try:
            store.pool().close()
        except Exception:
            # a failure while closing must not hide the error that got us here
            if error is None:
                raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
