import logging
import time

import pytest

from app import embed as embed_module
from app import worker
from app.jobs import Job, LeaseLost
from app.storage import MemoryStorage, StorageError


def make_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode() if text else b""
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return out


JOB = Job(id=1, document_id="d1", storage_key="k1", attempts=1)


@pytest.fixture(autouse=True)
def no_real_model(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("real embedding model touched")

    monkeypatch.setattr(embed_module, "_model", boom)


@pytest.fixture
def calls(monkeypatch):
    rec = {"complete": [], "fail": [], "terminal": True}
    monkeypatch.setattr(worker, "complete_job", lambda job, chunks: rec["complete"].append((job, chunks)))
    monkeypatch.setattr(
        worker, "fail_job",
        lambda job, error, permanent=False: rec["fail"].append((job, error, permanent))
        or rec["terminal"],
    )
    return rec


def fake_embed(texts):
    return [[float(len(t))] for t in texts]


def test_process_job_completes_with_embedded_chunks(calls):
    storage = MemoryStorage()
    storage.put("k1", make_pdf("Hello worker world"), "application/pdf")
    worker.process_job(JOB, storage, embed=fake_embed)
    assert calls["fail"] == []
    (job, chunks), = calls["complete"]
    assert job == JOB
    (page, text, emb), = chunks
    assert page == 1 and "Hello worker world" in text
    assert emb == [float(len(text))]


def test_process_job_fails_permanently_without_text(calls):
    storage = MemoryStorage()
    storage.put("k1", make_pdf(""), "application/pdf")
    worker.process_job(JOB, storage, embed=fake_embed)
    assert calls["complete"] == []
    assert calls["fail"] == [(JOB, worker.NO_TEXT_ERROR, True)]


def test_process_job_retries_on_storage_error(calls):
    calls["terminal"] = False
    worker.process_job(JOB, MemoryStorage(), embed=fake_embed)
    assert calls["complete"] == []
    assert calls["fail"] == [(JOB, "StorageError", False)]


def test_terminal_failure_deletes_original(calls):
    storage = MemoryStorage()
    storage.put("k1", make_pdf(""), "application/pdf")
    worker.process_job(JOB, storage, embed=fake_embed)
    assert "k1" not in storage.objects


def test_retryable_failure_keeps_original(calls):
    calls["terminal"] = False
    storage = MemoryStorage()
    storage.put("k1", make_pdf("Hello"), "application/pdf")

    def bad_embed(texts):
        raise RuntimeError("x")

    worker.process_job(JOB, storage, embed=bad_embed)
    assert calls["fail"] == [(JOB, "RuntimeError", False)]
    assert "k1" in storage.objects


def test_failing_delete_does_not_mask_failure(calls, caplog):
    class BadDelete(MemoryStorage):
        def delete(self, key):
            raise StorageError("https://secret.example/endpoint")

    storage = BadDelete()
    storage.put("k1", make_pdf(""), "application/pdf")
    with caplog.at_level(logging.WARNING):
        worker.process_job(JOB, storage, embed=fake_embed)
    assert calls["fail"] == [(JOB, worker.NO_TEXT_ERROR, True)]
    assert "secret" not in caplog.text


def test_lost_lease_on_fail_keeps_original(monkeypatch):
    def lost(job, error, permanent=False):
        raise LeaseLost

    monkeypatch.setattr(worker, "fail_job", lost)
    storage = MemoryStorage()
    storage.put("k1", make_pdf(""), "application/pdf")
    worker.process_job(JOB, storage, embed=fake_embed)
    assert "k1" in storage.objects


def test_embedding_count_mismatch_fails_attempt(calls):
    calls["terminal"] = False
    storage = MemoryStorage()
    storage.put("k1", make_pdf("Hello"), "application/pdf")
    worker.process_job(JOB, storage, embed=lambda texts: [])
    assert calls["complete"] == []
    assert calls["fail"] == [(JOB, "ValueError", False)]


def test_process_job_ignores_lost_lease(monkeypatch, calls):
    def lost(job, chunks):
        raise LeaseLost

    monkeypatch.setattr(worker, "complete_job", lost)
    storage = MemoryStorage()
    storage.put("k1", make_pdf("Hello"), "application/pdf")
    worker.process_job(JOB, storage, embed=fake_embed)
    assert calls["fail"] == []


def test_process_job_ignores_lost_lease_on_fail(monkeypatch):
    def lost(job, error, permanent=False):
        raise LeaseLost

    monkeypatch.setattr(worker, "fail_job", lost)
    worker.process_job(JOB, MemoryStorage(), embed=fake_embed)


def test_run_once_returns_false_when_no_job(monkeypatch):
    monkeypatch.setattr(worker, "claim_next_job", lambda: None)
    assert worker.run_once(MemoryStorage()) is False


def test_run_once_processes_claimed_job(monkeypatch, calls):
    storage = MemoryStorage()
    storage.put("k1", make_pdf("Hello"), "application/pdf")
    monkeypatch.setattr(worker, "claim_next_job", lambda: JOB)
    seen = []
    monkeypatch.setattr(worker, "embed_texts", lambda t: seen.append(t) or fake_embed(t))
    assert worker.run_once(storage) is True
    assert seen and len(calls["complete"]) == 1


def test_worker_survives_errors_and_stops(monkeypatch, caplog):
    n = {"calls": 0}

    def flaky():
        n["calls"] += 1
        raise RuntimeError("postgres://secret@host")

    monkeypatch.setattr(worker, "claim_next_job", flaky)
    w = worker.IngestWorker(MemoryStorage(), poll_seconds=0.001)
    with caplog.at_level(logging.WARNING):
        w.start()
        deadline = time.time() + 2
        while n["calls"] < 2 and time.time() < deadline:
            time.sleep(0.002)
        w.stop(timeout=2)
    assert n["calls"] >= 2
    assert not w._thread.is_alive()
    assert "RuntimeError" in caplog.text
    assert "secret" not in caplog.text
