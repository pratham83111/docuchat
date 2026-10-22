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
