import hashlib
import json

import httpx
import pytest

from scripts.seed_samples import SampleDoc, download, load_manifest, plan_seed

A = SampleDoc("a", "A.pdf", "https://example.test/a", "x")
B = SampleDoc("b", "B.pdf", "https://example.test/b", "y")
PAYLOAD = b"pdf-bytes"
PAYLOAD_SHA = hashlib.sha256(PAYLOAD).hexdigest()


def _client(calls: list):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, content=PAYLOAD)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_load_manifest_rejects_duplicate_ids(tmp_path):
    entry = {"id": "a", "name": "A.pdf", "url": "u", "sha256": "h"}
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps([entry, entry]), encoding="utf-8")
    with pytest.raises(ValueError):
        load_manifest(path)


def test_plan_seed_adds_only_missing():
    assert plan_seed([A, B], {"a"}, False) == ([B], [])


def test_plan_seed_reset_replaces_existing():
    assert plan_seed([A, B], {"a"}, True) == ([A, B], ["a"])


def test_plan_seed_never_deletes_ids_outside_manifest():
    _, to_delete = plan_seed([A, B], {"a", "user-1"}, True)
    assert to_delete == ["a"]


def test_download_verifies_sha256_and_caches(tmp_path):
    doc = SampleDoc("a", "A.pdf", "https://example.test/a", PAYLOAD_SHA)
    calls: list = []
    with _client(calls) as client:
        assert download(doc, tmp_path, client) == PAYLOAD
        assert (tmp_path / "a.pdf").read_bytes() == PAYLOAD
        assert download(doc, tmp_path, client) == PAYLOAD
    assert len(calls) == 1


def test_download_rejects_hash_mismatch(tmp_path):
    doc = SampleDoc("a", "A.pdf", "https://example.test/a", "0" * 64)
    with _client([]) as client, pytest.raises(ValueError):
        download(doc, tmp_path, client)
    assert not (tmp_path / "a.pdf").exists()


def test_download_rejects_unpinned_entry(tmp_path):
    doc = SampleDoc("a", "A.pdf", "https://example.test/a", "")
    with _client([]) as client, pytest.raises(ValueError):
        download(doc, tmp_path, client)


def _fake_store(monkeypatch, existing):
    from app import store

    calls = []
    monkeypatch.setattr(store, "init_schema", lambda: None)
    monkeypatch.setattr(store, "existing_document_ids", lambda: set(existing))
    monkeypatch.setattr(store, "replace_sample_document", lambda *a: calls.append(a))
    monkeypatch.setattr(store, "delete_sample_document", lambda *a: calls.append(("delete", *a)))
    monkeypatch.setattr(store, "pool", lambda: type("P", (), {"close": lambda self: None})())
    return calls


def _manifest(tmp_path):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps([
        {"id": "a", "name": "A.pdf", "url": "https://example.test/a", "sha256": "x"}]),
        encoding="utf-8")
    return path


def test_reset_with_failing_download_touches_no_rows(tmp_path, monkeypatch):
    import scripts.seed_samples as seed

    calls = _fake_store(monkeypatch, {"a"})

    def boom(*a, **k):
        raise ValueError("download failed")

    monkeypatch.setattr(seed, "download", boom)
    with pytest.raises(ValueError):
        seed.main(["--reset", "--manifest", str(_manifest(tmp_path)),
                   "--downloads", str(tmp_path)])
    assert calls == []


def test_reset_with_failing_embed_touches_no_rows(tmp_path, monkeypatch):
    import app.embed
    import app.ingest
    import scripts.seed_samples as seed

    calls = _fake_store(monkeypatch, {"a"})
    monkeypatch.setattr(seed, "download", lambda *a, **k: b"pdf")
    monkeypatch.setattr(app.ingest, "chunk_pdf",
                        lambda *a: [app.ingest.Chunk(page=1, text="t")])

    def boom(texts):
        raise RuntimeError("embed failed")

    monkeypatch.setattr(app.embed, "embed_texts", boom)
    with pytest.raises(RuntimeError):
        seed.main(["--reset", "--manifest", str(_manifest(tmp_path)),
                   "--downloads", str(tmp_path)])
    assert calls == []


def test_main_initialises_schema_before_any_pool_use(tmp_path, monkeypatch):
    from app import store
    import scripts.seed_samples as seed

    order = []
    monkeypatch.setattr(store, "init_schema", lambda: order.append("init_schema"))
    monkeypatch.setattr(store, "existing_document_ids",
                        lambda: order.append("existing") or {"a"})
    monkeypatch.setattr(store, "pool",
                        lambda: order.append("pool") or type("P", (), {"close": lambda self: None})())
    assert seed.main(["--manifest", str(_manifest(tmp_path)), "--downloads", str(tmp_path)]) == 0
    assert order[0] == "init_schema"


def test_pool_close_failure_does_not_mask_earlier_error(tmp_path, monkeypatch):
    import scripts.seed_samples as seed

    _fake_store(monkeypatch, {"a"})
    from app import store

    def bad_close(self):
        raise RuntimeError("close failed")

    monkeypatch.setattr(store, "pool", lambda: type("P", (), {"close": bad_close})())

    def boom(*a, **k):
        raise ValueError("download failed")

    monkeypatch.setattr(seed, "download", boom)
    with pytest.raises(ValueError, match="download failed"):
        seed.main(["--reset", "--manifest", str(_manifest(tmp_path)),
                   "--downloads", str(tmp_path)])
