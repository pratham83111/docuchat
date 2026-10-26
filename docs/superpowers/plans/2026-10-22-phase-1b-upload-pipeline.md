# Phase 1B: Upload Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Uploads are validated up front, the original PDF is kept in Supabase Storage, and a background worker turns it into searchable chunks. The user sees each document move from processing to ready (or to a clear failure).

**Architecture:**
- `/upload` checks the file before doing any work: size while streaming, PDF signature, encryption and page count. It stores the original under `documents/{owner_id}/{doc_id}.pdf` through an S3-compatible storage module (Supabase), records the document as `queued`, and returns 202.
- An ingestion worker thread inside the API process claims jobs from a Postgres `ingest_jobs` table with `FOR UPDATE SKIP LOCKED`. Claims are single-statement transactions, so they are safe behind Neon's transaction pooler. A claim whose lease expires is taken over by the next poll.
- For each job the worker reads the PDF from storage, chunks and embeds it with the existing functions, and commits the chunks together with the `ready` status. Temporary failures are retried with backoff; permanent ones (no extractable text) fail at once.
- The frontend polls the document list while anything is processing.

**Tech Stack:**
- FastAPI and psycopg 3; the existing `ingest.py` and `embed.py`.
- boto3 against Supabase Storage's S3 endpoint (path-style addressing, SigV4).
- Neon Postgres.
- Next.js 16 with vitest.

**Spec:** `C:\Users\HP\.claude\plans\so-i-am-aa-glittery-stonebraker.md`, Phase 1 items:
- **4, upload hardening:** streaming size limit, `%PDF` check, page limit (100), a clear error for scanned PDFs.
- **5, original PDF storage:** S3-compatible via `boto3`. The user chose Supabase Storage, bucket `documents` (private).
- **6, background ingestion:** a Postgres job table, `FOR UPDATE SKIP LOCKED`, a worker in the same container, statuses `queued`/`processing`/`ready`/`failed`, no Redis.

**Verified live on 2026-10-22:**
- The user's Supabase credentials in `backend/.env` (`STORAGE_ENDPOINT`, `STORAGE_REGION`, `STORAGE_BUCKET=documents`, `STORAGE_ACCESS_KEY_ID`, `STORAGE_SECRET_ACCESS_KEY`) work with boto3, using `Config(s3={"addressing_style": "path"}, signature_version="s3v4")`.
- `head_bucket`, `put_object`, `get_object` and `delete_object` all succeeded.

## Global Constraints

- All code, identifiers, UI copy, comments, commit messages and docs in English. UI copy is sentence case, plain words, no all-caps labels.
- Work on branch `feat/phase-1b-upload-pipeline` from `main` (`998514b`). Python runs from `backend/` as `./.venv/Scripts/python`.
- Neon sits behind a **transaction-mode pooler**: no session-level state. Use no `SET` without `LOCAL`, no session advisory locks and no `LISTEN`/`NOTIFY`. Row locks taken by `FOR UPDATE SKIP LOCKED` are transaction-scoped and allowed. The worker polls.
- Never print or log `STORAGE_*` values, `DATABASE_URL` or other secrets. The bucket stays private: no public URLs in this phase.
- Object key format: `documents/{owner_id}/{doc_id}.pdf`. Samples have no stored file (`storage_key` NULL) and stay `ready`.
- Limits:
  - upload size `settings.max_upload_mb` (10 MB)
  - pages `settings.max_pdf_pages` = 100
  - text PDFs only
- Quota: documents with status `failed` do not count toward `max_documents` (users cannot delete documents until Phase 2).
- Statuses:
  - documents: `queued` → `processing` → `ready` | `failed`
  - jobs: `queued` → `running` → `done` | `failed`
  - Existing rows become `ready`.
- Error copy stored on a failed document (shown to the user):
  - no text: "No extractable text found. Scanned PDFs are not supported yet."
  - out of retries: "Could not process this PDF."
- Upload rejection copy:
  - not a PDF: "This file is not a PDF."
  - encrypted: "Password-protected PDFs are not supported."
  - unreadable: "Could not read this PDF."
  - too many pages: "This PDF has more than 100 pages. The limit is 100."
  - too large: "File larger than 10 MB" (existing)
  - storage missing: "File storage is not configured."
- Chat on a selected document that is not `ready` returns 409 "Some of the selected documents are not ready yet."
- Tests never touch production. Database tests use `TEST_DATABASE_URL` (`clean_db`), skip locally and run in CI. Storage tests use `botocore.stub.Stubber` or `MemoryStorage`, never the real bucket.
- The ingestion worker never runs in tests: an autouse fixture sets `settings.worker_enabled = False`.
- New dependency: backend `boto3`, pinned to the exact latest stable version.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

- **Worker crash:** a worker that dies mid-job must not leave the document stuck in processing forever. An expired lease (default 600 s) is reclaimed. Task 2 `test_claim_reclaims_expired_lease`.
- **Concurrent claims:** two workers or processes polling at once must never process the same job. Task 2 `test_concurrent_claims_never_share_a_job`.
- **Orphaned files:** when the file is stored but the database insert fails, the stored file must be deleted, not orphaned. Task 4 `test_upload_removes_stored_file_when_db_insert_fails`.
- **Oversized uploads:** a client sending a huge body must not make the API read it all. Reading stops just past the limit. Task 4 `test_upload_stops_reading_past_limit`.
- **Failed documents and quota:** a failed upload (for example a scanned PDF) must not use up a guest's 3-document quota for good. Task 2 `test_count_owned_documents_excludes_failed`.

## File Structure

```
backend/app/storage.py                       Storage protocol, S3Storage (boto3), MemoryStorage, get_storage, document_key
backend/app/jobs.py                          queued-document creation, job claim/complete/fail
backend/app/worker.py                        process_job, run_once, IngestWorker thread
backend/app/ingest.py                        + inspect_pdf (page count / encryption / readability)
backend/app/migrations/0005_ingest_jobs.sql  document status columns + ingest_jobs
backend/app/store.py                         list_documents adds status/error; document_statuses; quota count excludes failed
backend/app/main.py                          streaming upload, 202, 409 on not-ready docs, worker lifecycle
backend/tests/test_storage.py, test_jobs.py, test_worker.py, test_api_upload.py, test_ingest.py, conftest.py
frontend/lib/docs.ts (+ docs.test.ts)        isReady, needsPolling
frontend/lib/api.ts, frontend/components/DocuChat.tsx
README.md, .github/workflows/ci.yml
```

---

### Task 1: Storage module

**Files:**
- Create: `backend/app/storage.py`, `backend/tests/test_storage.py`
- Modify: `backend/app/config.py` (add `storage_endpoint`, `storage_region`, `storage_bucket`, `storage_access_key_id`, `storage_secret_access_key`, all `str = ""`), `backend/requirements.txt` (add `boto3==<latest>`), `backend/.env.example` (the five names, empty)

**Interfaces:**
- Produces:
  ```python
  class StorageError(Exception): ...
  class Storage(Protocol):
      def put(self, key: str, data: bytes, content_type: str) -> None: ...
      def get(self, key: str) -> bytes: ...
      def delete(self, key: str) -> None: ...
  class S3Storage:            # implements Storage; botocore ClientError/BotoCoreError -> StorageError
      def __init__(self, *, endpoint: str, region: str, bucket: str, access_key_id: str,
                   secret_access_key: str, client=None) -> None
  class MemoryStorage:        # implements Storage with a dict; get of a missing key raises StorageError
  def get_storage() -> Storage | None   # lru_cache; None unless all five settings are non-empty
  def document_key(owner_id: str, doc_id: str) -> str   # "documents/{owner_id}/{doc_id}.pdf"
  ```
- The boto3 client uses `Config(s3={"addressing_style": "path"}, signature_version="s3v4")`.

- [ ] **Step 1: Create the branch** `feat/phase-1b-upload-pipeline` from `main`, then install and pin `boto3`.
- [ ] **Step 2: Write failing tests** with `botocore.stub.Stubber` on a real `boto3.client("s3", ...)` passed as `client=`:
  - `test_put_sends_bucket_key_body_and_content_type`
  - `test_get_returns_object_bytes`
  - `test_missing_object_raises_storage_error` (stub `NoSuchKey`)
  - `test_delete_calls_delete_object`
  - `test_get_storage_is_none_until_fully_configured`
  - `test_document_key_format` (`document_key("u1", "d1") == "documents/u1/d1.pdf"`)
  - `test_memory_storage_round_trip`
- [ ] **Step 3: Run `pytest tests/test_storage.py -v`.** Expected: FAIL (module missing).
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run the file, then the full suite.** Expected: pass.
- [ ] **Step 6: Live check against the real bucket.**
  - Using `get_storage()` with the user's `backend/.env`, `put` a 20-byte object under `healthcheck/<uuid>.txt`, `get` it back, then `delete` it.
  - Print only `ok`/`failed` and the error code. Expected: `ok` for all three, and no object left under `healthcheck/`.
- [ ] **Step 7: Commit** `feat(storage): add S3-compatible storage for original PDFs`.

### Task 2: Job table and queue functions

**Files:**
- Create: `backend/app/migrations/0005_ingest_jobs.sql`, `backend/app/jobs.py`, `backend/tests/test_jobs.py`
- Modify: `backend/app/store.py`:
  - `list_documents` also returns `status` and `error`.
  - Add `document_statuses`.
  - `count_owned_documents` ignores `failed`.

**Interfaces:**
- `0005` SQL:
  ```sql
  ALTER TABLE documents ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'ready'
      CHECK (status IN ('queued', 'processing', 'ready', 'failed'));
  ALTER TABLE documents ADD COLUMN IF NOT EXISTS error TEXT;
  ALTER TABLE documents ADD COLUMN IF NOT EXISTS storage_key TEXT;
  ALTER TABLE documents ADD COLUMN IF NOT EXISTS page_count INT;
  CREATE TABLE IF NOT EXISTS ingest_jobs (
      id BIGSERIAL PRIMARY KEY,
      document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
      status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed')),
      attempts INT NOT NULL DEFAULT 0,
      last_error TEXT,
      run_after TIMESTAMPTZ NOT NULL DEFAULT now(),
      locked_at TIMESTAMPTZ,
      created_at TIMESTAMPTZ NOT NULL DEFAULT now()
  );
  CREATE INDEX IF NOT EXISTS ingest_jobs_pending_idx ON ingest_jobs (run_after) WHERE status IN ('queued', 'running');
  ```
- Produces:
  ```python
  # jobs.py
  @dataclass(frozen=True)
  class Job: id: int; document_id: str; storage_key: str; attempts: int
  def create_queued_document(doc_id: str, name: str, owner_id: str, storage_key: str, page_count: int) -> None
      # one transaction: documents row (status 'queued') + ingest_jobs row
  def claim_next_job(lease_seconds: int = 600) -> Job | None
  def complete_job(job: Job, chunks: list[tuple[int, str, list[float]]]) -> None
      # one transaction: insert chunks, document -> ready (error NULL), job -> done
  def fail_job(job: Job, error: str, *, permanent: bool = False, max_attempts: int = 3,
               retry_delay_seconds: int = 30) -> None
  # store.py
  def document_statuses(owner_id: str, doc_ids: list[str]) -> dict[str, str]   # visible docs only
  ```
- `claim_next_job` is a single statement, so it is pooler-safe:
  ```sql
  UPDATE ingest_jobs SET status = 'running', locked_at = now(), attempts = attempts + 1
  WHERE id = (SELECT id FROM ingest_jobs
              WHERE (status = 'queued' AND run_after <= now())
                 OR (status = 'running' AND locked_at < now() - make_interval(secs => %s))
              ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1)
  RETURNING id, document_id, attempts
  ```
  In the same transaction it then sets the document to `processing` and reads `storage_key`.
- `fail_job`:
  - When `permanent` or `job.attempts >= max_attempts`: the job becomes `failed`, and the document becomes `failed` with `error`. The stored `error` is the given text when `permanent`, otherwise "Could not process this PDF."
  - Otherwise: the job goes back to `queued` with `run_after = now() + retry_delay_seconds * attempts` seconds and `last_error = error`, and the document goes back to `queued`.

- [ ] **Step 1: Write failing database tests** (`test_jobs.py`, using `clean_db`; skip locally, run in CI):
  - `test_create_queued_document_creates_document_and_job`
  - `test_claim_returns_oldest_job_and_marks_processing`
  - `test_claim_returns_none_when_nothing_is_due`
  - `test_concurrent_claims_never_share_a_job`: 5 jobs, 5 threads with separate connections, gives 5 distinct ids
  - `test_claim_reclaims_expired_lease`: a job left `running` with `locked_at` 20 minutes ago is reclaimed and `attempts` increases
  - `test_complete_job_stores_chunks_and_marks_ready`
  - `test_fail_job_retries_then_fails_permanently`: attempts 1 and 2 requeue with a later `run_after`; attempt 3 marks both job and document failed with "Could not process this PDF."
  - `test_permanent_failure_keeps_given_message`
  - `test_count_owned_documents_excludes_failed`
  - `test_list_documents_includes_status_and_error`
  - `test_document_statuses_only_returns_visible_documents`
- [ ] **Step 2: Run the file.** Expected: skips locally (no pgvector database), and the module import fails until it is created. Make the import fail first: RED.
- [ ] **Step 3: Implement** the migration, `jobs.py` and the store changes.
- [ ] **Step 4: Run the full suite.** Expected: everything passes, with database tests skipped locally.
- [ ] **Step 5: Commit** `feat(jobs): add ingestion job queue on Postgres`.

### Task 3: Ingestion worker

**Files:**
- Create: `backend/app/worker.py`, `backend/tests/test_worker.py`
- Modify: `backend/app/config.py` (`worker_enabled: bool = True`, `worker_poll_seconds: float = 2.0`), `backend/tests/conftest.py` (autouse fixture setting `settings.worker_enabled = False`)

**Interfaces:**
- Consumes: `Storage`, `StorageError` (Task 1); `Job`, `claim_next_job`, `complete_job`, `fail_job` (Task 2); `ingest.chunk_pdf`, `embed.embed_texts`.
- Produces:
  ```python
  NO_TEXT_ERROR = "No extractable text found. Scanned PDFs are not supported yet."
  def process_job(job: Job, storage: Storage, *, embed: Callable[[list[str]], list[list[float]]] = embed_texts) -> None
  def run_once(storage: Storage) -> bool            # claim one job and process it; False when none was due
  class IngestWorker:
      def __init__(self, storage: Storage, poll_seconds: float) -> None
      def start(self) -> None                       # daemon thread
      def stop(self, timeout: float = 10.0) -> None
  ```
- Behaviour:
  - No chunks gives `fail_job(job, NO_TEXT_ERROR, permanent=True)`.
  - `StorageError` or any other exception gives `fail_job(job, <exception class name>)`, which is retryable.
  - Success gives `complete_job(job, [(page, text, embedding), ...])`.
  - The thread loop logs and continues on any exception from `run_once`, sleeps `poll_seconds` only when idle, and exits promptly on `stop()`.

- [ ] **Step 1: Write failing tests** (offline; monkeypatch `worker.complete_job`, `worker.fail_job` and `worker.claim_next_job` with recorders; `MemoryStorage` holds a real text PDF built in the test):
  - `test_process_job_completes_with_embedded_chunks`
  - `test_process_job_fails_permanently_without_text`
  - `test_process_job_retries_on_storage_error`
  - `test_run_once_returns_false_when_no_job`
  - `test_worker_survives_errors_and_stops`
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the file and the full suite.** Expected: pass.
- [ ] **Step 5: Commit** `feat(worker): process queued PDFs in a background thread`.

### Task 4: Hardened upload, statuses in the API, worker lifecycle

**Files:**
- Modify: `backend/app/main.py`, `backend/app/ingest.py`, `backend/app/config.py` (`max_pdf_pages: int = 100`), `backend/tests/test_ingest.py`
- Create: `backend/tests/test_api_upload.py`

**Interfaces:**
- Consumes: Tasks 1-3.
- Produces:
  ```python
  # ingest.py
  class PdfRejected(Exception): ...                 # str(e) is the user-facing message
  def inspect_pdf(data: bytes, max_pages: int) -> int   # page count; raises PdfRejected with the copy in Global Constraints
  # main.py
  async def read_limited(file: UploadFile, max_bytes: int, chunk_size: int = 1024 * 1024) -> bytes   # raises HTTPException(413) once more than max_bytes were read
  ```
- `/upload`, in this order:
  1. auth and burst limit (unchanged)
  2. document quota (now ignoring failed)
  3. `.pdf` name
  4. `read_limited`
  5. `data.startswith(b"%PDF-")`, else 400 "This file is not a PDF."
  6. `inspect_pdf`, else 400 with its message
  7. `get_storage()`, else 503 "File storage is not configured."
  8. `doc_id`, then `storage.put(document_key(user.id, doc_id), data, "application/pdf")`
  9. `jobs.create_queued_document(...)`; if it raises, `storage.delete(key)` (best effort) and re-raise
  10. return 202 `{"id", "name", "status": "queued"}`

  There is no chunking or embedding in the request any more.
- `/docs-list` passes through `status` and `error`.
- `/chat`, after the 404 check: if any selected document's status is not `ready`, return 409 with the copy from Global Constraints, before `record_question`.
- Lifespan: after `init_schema()`, start `IngestWorker(get_storage(), settings.worker_poll_seconds)` when `settings.worker_enabled` and storage is configured; stop it on shutdown.

- [ ] **Step 1: Write failing tests.**
  - `test_ingest.py`:
    - `test_inspect_pdf_counts_pages`
    - `test_inspect_pdf_rejects_encrypted` (pypdf `PdfWriter.encrypt`)
    - `test_inspect_pdf_rejects_too_many_pages` (101 blank pages)
    - `test_inspect_pdf_rejects_garbage`
  - `test_api_upload.py` (TestClient, `current_user` override, `MemoryStorage` via monkeypatched `get_storage`, recorders for `jobs.create_queued_document`):
    - `test_upload_returns_202_queued_and_stores_original` (key `documents/<user>/<id>.pdf`)
    - `test_upload_rejects_non_pdf_bytes`
    - `test_upload_rejects_encrypted_pdf`
    - `test_upload_rejects_too_many_pages`
    - `test_upload_stops_reading_past_limit`: a fake `UploadFile`-like object counts bytes read; an 11 MB body with `max_upload_mb=1` gives 413 and at most 2 MB read
    - `test_upload_returns_503_without_storage`
    - `test_upload_removes_stored_file_when_db_insert_fails`
    - `test_chat_returns_409_for_documents_not_ready` (and `record_question` not called)
    - `test_docs_list_includes_status`
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Update existing API tests that assumed synchronous chunking.
- [ ] **Step 4: Run the full suite.** Expected: pass.
- [ ] **Step 5: Commit** `feat(api): validate uploads, store originals and queue ingestion`.

### Task 5: Processing state in the frontend

**Files:**
- Create: `frontend/lib/docs.ts`, `frontend/lib/docs.test.ts`
- Modify: `frontend/lib/api.ts` (`Doc` gains `status: "queued" | "processing" | "ready" | "failed"` and `error: string | null`; `uploadDoc` returns `{ id, name, status }`), `frontend/components/DocuChat.tsx`

**Interfaces:**
- Produces:
  ```ts
  export function isReady(doc: Doc): boolean
  export function needsPolling(docs: Doc[]): boolean   // any queued or processing
  ```
- UI (DocuChat sidebar):
  - A document that is not ready shows its name plus "Processing…" (queued or processing) or "Could not process: {error}" (failed). Its checkbox is disabled.
  - While `needsPolling(docs)`, the list refreshes every 3 seconds. Clear the interval on unmount and when polling is no longer needed.
  - After upload, the new document appears at once as processing. It is auto-selected the first time it becomes ready.
  - The upload label shows "Uploading…" during the request; this replaces "Reading your PDF…".
  - No other layout or style changes.

- [ ] **Step 1: Write failing vitest tests:** `isReady` for each status; `needsPolling` true for queued/processing and false for ready/failed and for an empty list.
- [ ] **Step 2: Run `npm test`.** Expected: FAIL.
- [ ] **Step 3: Implement** `docs.ts`, the type changes and the DocuChat behaviour.
- [ ] **Step 4: Run** `npm test`, `npm run typecheck`, `npm run lint` and the build with dummy env (`BETTER_AUTH_SECRET=<32+ chars> BETTER_AUTH_URL=http://localhost:3000 DATABASE_URL=postgresql://unused:unused@localhost:1/unused`). Expected: all clean.
- [ ] **Step 5: Commit** `feat(web): show document processing status and poll until ready`.

### Task 6: Live end-to-end check, docs and CI

**Files:** Modify `README.md`, `.github/workflows/ci.yml` (only if needed), `docker-compose.yml` (only if needed)

- [ ] **Step 1: Migrate production.** Apply `0005` to Neon with `python -m app.migrate`, or confirm the running dev server already did. Confirm the 6 existing documents are now `ready` (count only).
- [ ] **Step 2: Live end-to-end** with the backend (worker enabled) and the frontend dev server, using a Playwright script in the scratchpad (`channel: "msedge"`), as one guest:
  - (a) Uploading a 2-page text PDF shows "Processing…", then becomes selectable within 60 s.
  - (b) The object exists at `documents/<user>/<doc>.pdf` (`storage.get` succeeds; print only the byte length).
  - (c) A `.pdf` that is really a text file gets "This file is not a PDF."
  - (d) An image-only PDF (one page with no text operators) ends as failed with the no-text message and does not count toward the quota (a 3rd and 4th text upload still succeed up to the limit of 3 non-failed documents).
  - No LLM calls.
  - Cleanup by captured ids: documents (cascade chunks and jobs), storage objects by key, the Better Auth user. Show before/after counts and that no `documents/<that user>/` objects remain.
- [ ] **Step 3: README.**
  - Update "Run it locally" with the storage setup: Supabase project, private bucket `documents`, an S3 access key, and the five `STORAGE_*` env vars (names only).
  - Upload limits: 10 MB, 100 pages, text PDFs.
  - The processing flow.
  - Note that Docker compose starts without storage, so uploads return 503 until `STORAGE_*` are provided in `backend/.env`.
- [ ] **Step 4: CI.** Confirm the backend job needs nothing new: the worker is off in tests, and storage tests are stubbed. Run the backend suite and `npm test` once more.
- [ ] **Step 5: Commit** `docs: storage setup and upload processing`, then push the branch. The controller asks the user to open the PR.

---

## Out of scope (Phase 2 and later)
Document delete and the upload progress bar (Phase 2 document management), the PDF viewer and presigned URLs (Phase 2), the guest-rotation rate limits and orphan cleanup (before deploy), OCR for scanned PDFs.
