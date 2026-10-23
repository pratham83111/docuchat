import logging
import threading
from collections.abc import Callable

from .config import settings
from .embed import embed_texts
from .ingest import chunk_pdf
from .jobs import Job, LeaseLost, claim_next_job, complete_job, fail_job
from .storage import Storage

log = logging.getLogger(__name__)

NO_TEXT_ERROR = "No extractable text found. Scanned PDFs are not supported yet."


def _drop_original(job: Job, storage: Storage) -> None:
    # best effort: a failed document never needs its PDF again
    try:
        storage.delete(job.storage_key)
    except Exception as e:
        log.warning("job %s: could not delete original: %s", job.id, type(e).__name__)


def process_job(job: Job, storage: Storage, *,
                embed: Callable[[list[str]], list[list[float]]] | None = None) -> None:
    # log only ids and exception class names: storage errors can carry the endpoint URL
    try:
        try:
            data = storage.get(job.storage_key)
            chunks = chunk_pdf(data, settings.chunk_chars, settings.chunk_overlap)
            if not chunks:
                if fail_job(job, NO_TEXT_ERROR, permanent=True):
                    _drop_original(job, storage)
                return
            embeddings = (embed or embed_texts)([c.text for c in chunks])
            rows = [(c.page, c.text, e) for c, e in zip(chunks, embeddings, strict=True)]
            complete_job(job, rows)
        except LeaseLost:
            raise
        except Exception as e:
            log.warning("job %s failed: %s", job.id, type(e).__name__)
            if fail_job(job, type(e).__name__):
                _drop_original(job, storage)
    except LeaseLost:
        log.warning("job %s lease lost; result discarded", job.id)


def run_once(storage: Storage) -> bool:
    job = claim_next_job()
    if job is None:
        return False
    process_job(job, storage)
    return True


class IngestWorker:
    def __init__(self, storage: Storage, poll_seconds: float) -> None:
        self._storage = storage
        self._poll_seconds = poll_seconds
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="ingest-worker", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        self._thread.join(timeout)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                busy = run_once(self._storage)
            except Exception as e:
                log.error("worker iteration failed: %s", type(e).__name__)
                busy = False
            if not busy:
                self._stop.wait(self._poll_seconds)
