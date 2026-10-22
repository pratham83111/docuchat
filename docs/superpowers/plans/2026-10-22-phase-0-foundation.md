# Phase 0: Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give DocuChat a real database migration system with a vector index, a Docker setup, and GitHub Actions CI, so every later phase lands on a tested, reproducible base.

**Architecture:**
- Numbered SQL files in `backend/app/migrations/` are applied by a small runner (`app/migrate.py`) under a Postgres advisory lock and recorded in `schema_migrations` with checksums. `store.init_schema()` keeps its name and now delegates to the runner, so the API startup and the seed script need no changes.
- A second migration adds an HNSW index, and every pooled connection enables pgvector's iterative index scan, so filtered vector search stays correct.
- Docker and compose are verified in CI, because Docker is not installed on the developer machine.

**Tech Stack:** Python 3.13, psycopg 3 + psycopg_pool, pgvector 0.8 (Neon runs 0.8.6 on Postgres 18.6), pytest, Docker / docker compose, GitHub Actions, Dependabot, Next.js 16 (frontend build only).

**Spec:** `C:\Users\HP\.claude\plans\so-i-am-aa-glittery-stonebraker.md`, section "Phase 0: Foundation", items 3-5. Items 1 (merge, push) are done. Item 2 (eval rerun) waits for Groq quota and is out of scope.

## Global Constraints

- All code, comments, identifiers, docs and commit messages in English.
- Work on branch `feat/phase-0-foundation` from `main` (currently `ad07753`) in `D:\calude_code\docuchat`. Python runs from `backend/` as `./.venv/Scripts/python`.
- Tests never touch the production database. Database tests use only `TEST_DATABASE_URL`. A guard refuses to run if it is unset (skip locally, fail in CI) or if it equals `settings.database_url`.
- The only intended change to the production Neon database is applying the migrations in Task 2's verification step: adopting the existing schema and adding the HNSW index. No data changes.
- Do not add runtime dependencies. Move `pytest` to a new `backend/requirements-dev.txt`; `httpx` stays in `requirements.txt` because the seed script uses it at runtime.
- Postgres image for compose and CI: `pgvector/pgvector:pg18`, matching Neon's major version. Verify the tag exists on Docker Hub; fall back to `pg17` only if it does not, and record why.
- Container port 7860 (Hugging Face Spaces convention) and a non-root user with uid 1000.
- Never print `DATABASE_URL`, `GROQ_API_KEY` or any secret.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

- **Line endings:** a Windows checkout (CRLF) and a Linux checkout (LF) of the same migration must produce the same checksum. Otherwise CI or the container refuses to start. Task 1 test `test_checksum_ignores_line_endings`.
- **Legacy adoption:** the production database already has `documents` and `chunks` but no `schema_migrations`. Applying `0001` must succeed, keep existing rows and record the version. Task 1 integration test `test_adopts_legacy_schema_without_data_loss`.
- **Concurrent startup:** two processes (API startup and the seed script) can migrate at the same time. Each version must be applied exactly once and neither may crash. Task 1 integration test `test_concurrent_apply_is_safe`.
- **Filtered HNSW recall:** with an HNSW index, filtering by `doc_id` on a small document in a large table can return too few rows. Iterative scan must keep the full result. Task 2 integration test `test_filtered_vector_search_returns_all_rows_of_small_doc`.
- **Test safety:** tests must never run destructive setup against the real database. Task 1 tests `test_guard_refuses_production_url` and `test_guard_skips_or_fails_without_test_url`.

## File Structure

```
backend/app/migrate.py                       migration loader, planner, runner, CLI
backend/app/migrations/0001_initial.sql      today's schema, idempotent (adopts the existing DB)
backend/app/migrations/0002_chunks_embedding_hnsw.sql
backend/app/store.py                         init_schema delegates to migrate; pool enables iterative scan
backend/eval/run_eval.py                     + --retrieval-only mode (no LLM, writes nothing)
backend/tests/conftest.py                    TEST_DATABASE_URL guard + clean-schema fixture
backend/tests/test_migrate.py                unit + integration tests
backend/tests/test_store_vector.py           filtered HNSW recall test
backend/requirements-dev.txt                 -r requirements.txt + pytest
backend/Dockerfile, backend/.dockerignore
docker-compose.yml                           db (pgvector) + backend
.github/workflows/ci.yml, .github/dependabot.yml
README.md                                    Docker and migration sections
```

---

### Task 1: Migration runner and initial migration

**Files:**
- Create: `backend/app/migrate.py`, `backend/app/migrations/0001_initial.sql`, `backend/tests/conftest.py`, `backend/tests/test_migrate.py`
- Modify: `backend/app/store.py` (remove the `SCHEMA` string; `init_schema()` calls `migrate.apply_migrations(settings.database_url)`)

**Interfaces:**
- Produces:
  ```python
  MIGRATIONS_DIR: Path   # Path(__file__).parent / "migrations"
  @dataclass(frozen=True)
  class Migration: version: str; sql: str; checksum: str   # version = file stem, e.g. "0001_initial"
  def load_migrations(directory: Path = MIGRATIONS_DIR) -> list[Migration]
  def plan_migrations(available: list[Migration], applied: dict[str, str]) -> list[Migration]
  def apply_migrations(conninfo: str, directory: Path = MIGRATIONS_DIR) -> list[str]
  def main(argv: list[str] | None = None) -> int   # python -m app.migrate
  # tests/conftest.py
  def require_test_database_url() -> str           # fixture helper used by integration tests
  @pytest.fixture def clean_db(): ...              # yields TEST_DATABASE_URL after DROP SCHEMA public CASCADE; CREATE SCHEMA public
  ```
- Behaviour:
  - `load_migrations` sorts by version. It raises `ValueError` for a file name not matching `^\d{4}_[a-z0-9_]+\.sql$` or a duplicate 4-digit prefix.
  - `checksum` is SHA-256 of the file text after converting CRLF to LF.
  - `plan_migrations` returns the not-yet-applied migrations in order. It raises `ValueError` naming the version if an applied version is missing from `available` or its checksum differs.
  - `apply_migrations` takes `pg_advisory_lock(<fixed bigint constant>)` on one connection and creates `schema_migrations(version TEXT PRIMARY KEY, checksum TEXT NOT NULL, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())` if missing. It then runs each planned migration and inserts its row in the same transaction, unlocks, and returns the applied versions.
  - `main` prints each applied version, or `Database is up to date.`
  - `0001_initial.sql` is the current `store.SCHEMA` text, unchanged: it is already all `IF NOT EXISTS`, which is what makes legacy adoption work.
  - `require_test_database_url` returns `TEST_DATABASE_URL`. If it is unset it calls `pytest.skip("set TEST_DATABASE_URL to run database tests")`, or `pytest.fail` when `REQUIRE_DB_TESTS=1`. If it equals `settings.database_url` it calls `pytest.fail("TEST_DATABASE_URL must not be the application database")`.

- [ ] **Step 1: Create branch** `feat/phase-0-foundation` from `main`.
- [ ] **Step 2: Write failing unit tests** in `tests/test_migrate.py`, using temporary directories and no database:
  - `test_load_sorts_by_version`
  - `test_load_rejects_bad_file_name` (`1_x.sql`)
  - `test_load_rejects_duplicate_prefix` (`0001_a.sql` and `0001_b.sql`)
  - `test_checksum_ignores_line_endings` (same SQL with `\r\n` and `\n` gives equal checksums)
  - `test_plan_returns_only_pending`
  - `test_plan_rejects_changed_checksum` (ValueError mentions the version)
  - `test_plan_rejects_unknown_applied_version`
  - `test_guard_refuses_production_url`: monkeypatch both env values equal and expect a failure
  - `test_guard_skips_or_fails_without_test_url`: unset gives a skip; with `REQUIRE_DB_TESTS=1` it gives a failure
- [ ] **Step 3: Write failing integration tests** that use `clean_db`:
  - `test_applies_all_on_empty_db`: tables, `schema_migrations` rows and return value `["0001_initial", ...]`
  - `test_second_apply_is_noop`: returns `[]`
  - `test_adopts_legacy_schema_without_data_loss`: create the legacy schema by executing `0001_initial.sql` text directly, insert one document, then `apply_migrations` records `0001_initial` and the document is still there
  - `test_concurrent_apply_is_safe`: two threads call `apply_migrations`; both succeed and `schema_migrations` has exactly one row per version
- [ ] **Step 4: Run `./.venv/Scripts/python -m pytest tests/test_migrate.py -v`.** Expected: unit tests FAIL (module missing). Integration tests skip unless `TEST_DATABASE_URL` is set; note in the report whether you could run them locally.
- [ ] **Step 5: Implement** `app/migrate.py`, `0001_initial.sql`, the conftest helpers, and the `store.init_schema` delegation.
- [ ] **Step 6: Run the full suite.** Expected: all previous 49 tests still pass, plus the new unit tests. Existing tests that monkeypatch `store.init_schema` keep working.
- [ ] **Step 7: Commit** `feat(db): add SQL migration runner and initial migration`.

### Task 2: HNSW index, iterative scan, and retrieval-only eval

**Files:**
- Create: `backend/app/migrations/0002_chunks_embedding_hnsw.sql`, `backend/tests/test_store_vector.py`
- Modify: `backend/app/store.py` (pool `configure`), `backend/eval/run_eval.py` (`--retrieval-only`), `backend/tests/test_run_eval.py`

**Interfaces:**
- Consumes: `apply_migrations`, `clean_db` (Task 1); `reciprocal_rank`, `summarize_retrieval` (`eval/metrics.py`); `load_questions`; `load_manifest`.
- Produces:
  ```python
  # app/store.py
  def _configure_connection(conn: psycopg.Connection) -> None   # register_vector + SET hnsw.iterative_scan = strict_order, then commit so the connection is idle
  # eval/run_eval.py
  def run_retrieval(questions: list[Question], *, retrieve_fn: Callable[[str], list[dict]], k: int) -> dict
      # {"n_questions": int, "retrieval": {"k", "hit_rate", "mrr"}}
  ```
- `0002` SQL: `CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw_idx ON chunks USING hnsw (embedding vector_cosine_ops);`
- `--retrieval-only` uses the same manifest-scoped `retrieve` call as the full run, prints the metrics as JSON, and writes no file. It never calls Groq.

- [ ] **Step 1: Write the failing test** `test_run_retrieval_computes_metrics` (fake `retrieve_fn`: ranks 1 and 2 plus a miss give `hit_rate == 2/3`, `mrr == 0.5`) and `test_retrieval_only_writes_nothing`.
- [ ] **Step 2: Write the failing integration test** `test_filtered_vector_search_returns_all_rows_of_small_doc` with `clean_db`:
  - Apply migrations.
  - Insert document `big` with 2,000 chunks of random 384-dim vectors and document `small` with 3 chunks.
  - Assert `store.vector_search(query, ["small"], 20)` returns exactly 3 rows.
  - Point `store` at the test database by monkeypatching `settings.database_url` and resetting `store._pool`, then close the pool after.
  - Also assert the HNSW index exists in `pg_indexes`.
- [ ] **Step 3: Run the new tests.** Expected: FAIL (missing function and missing migration).
- [ ] **Step 4: Implement `run_retrieval` and the `--retrieval-only` flag first.** Then measure the production baseline BEFORE adding `0002`: `./.venv/Scripts/python -m eval.run_eval --retrieval-only`. Record `hit_rate` and `mrr`.

  Order matters: a backend dev server with `--reload` may be running, and it applies migrations on startup.
- [ ] **Step 5: Add `0002_chunks_embedding_hnsw.sql` and `_configure_connection`.** Wire `_configure_connection` as the pool's `configure`.
- [ ] **Step 6: Apply to production and re-measure.**
  - Run `./.venv/Scripts/python -m app.migrate`. Expected: `0001_initial` and `0002_chunks_embedding_hnsw` applied, or `Database is up to date.` if the dev server already did it; report which.
  - Re-run `--retrieval-only`. Expected: `hit_rate` and `mrr` equal the Step 4 baseline exactly. If they differ, stop and report BLOCKED with both results.
- [ ] **Step 7: Run the full suite**, then **commit** `feat(db): add HNSW index with iterative scan and retrieval-only eval`.

### Task 3: Docker image and compose

**Files:**
- Create: `backend/Dockerfile`, `backend/.dockerignore`, `backend/requirements-dev.txt`, `docker-compose.yml` at the repo root
- Modify: `backend/requirements.txt` (remove `pytest`), `README.md` (add "Run with Docker" and "Database migrations" sections)

**Interfaces:**
- Consumes: `python -m app.migrate` (Task 1).
- Produces (Task 4 relies on these):
  - Image listens on `${PORT:-7860}` and serves `GET /health`.
  - Compose service names `db` and `backend`, with backend published on host port `8000`.
  - Compose `backend` has a healthcheck, so `docker compose up --wait` works.

- [ ] **Step 1: Write `requirements-dev.txt`** (`-r requirements.txt` plus `pytest==8.3.4`) and remove `pytest` from `requirements.txt`. Recreate nothing: verify with `./.venv/Scripts/python -m pip install -r requirements-dev.txt` (no-op) and the full suite.
- [ ] **Step 2: Write the Dockerfile.**
  - Base `python:3.13-slim`, `pip install --no-cache-dir -r requirements.txt`.
  - Copy `app/`, `scripts/`, `eval/`, `samples/manifest.json`.
  - Non-root user uid 1000, `ENV PORT=7860`, `EXPOSE 7860`.
  - Pre-download the embedding model at build time into a cache path owned by that user, so the container does not download it on first request. Find the cache-path setting in the installed fastembed 0.9.0 source under `.venv`, and state which setting you used in a Dockerfile comment.
  - `CMD` runs uvicorn on `0.0.0.0:$PORT`.
  - `.dockerignore` excludes `.venv`, `.env`, `__pycache__`, `samples/downloads`, `eval/results.smoke*.json` and `.pytest_cache`.
- [ ] **Step 3: Write `docker-compose.yml`.**
  - `db`: `pgvector/pgvector:pg18` (verify the tag via `https://hub.docker.com/v2/repositories/pgvector/pgvector/tags/pg18`), with `POSTGRES_PASSWORD=postgres`, `POSTGRES_DB=docuchat`, a `pg_isready` healthcheck, and a named volume.
  - `backend`: `build: ./backend`, `ports: ["8000:7860"]`, `env_file` `backend/.env` with `required: false`, and `environment.DATABASE_URL=postgresql://postgres:postgres@db:5432/docuchat` (overrides `.env`). It `depends_on` db `service_healthy` and has a healthcheck that GETs `/health` with Python `urllib`.
- [ ] **Step 4: Static check.** Docker is not installed on this machine, so the runtime check happens in Task 4's CI. Validate YAML syntax with `./.venv/Scripts/python -c "import yaml"` only if PyYAML is already installed; otherwise skip it and say so. Do not install anything.
- [ ] **Step 5: README sections.**
  - "Run with Docker": `docker compose up --build`, then the seed command via `docker compose exec backend python -m scripts.seed_samples`.
  - "Database migrations": how to add `NNNN_name.sql`, that applied files must never be edited, and `python -m app.migrate`.
- [ ] **Step 6: Commit** `feat(docker): add backend image and local compose stack`.

### Task 4: CI, Dependabot, and dependency audit

**Files:**
- Create: `.github/workflows/ci.yml`, `.github/dependabot.yml`
- Modify: `frontend/package-lock.json` (only via `npm audit fix`, if anything changes)

**Interfaces:**
- Consumes: `requirements-dev.txt`, `REQUIRE_DB_TESTS`, `TEST_DATABASE_URL` (Task 1); compose services and healthchecks (Task 3).

- [ ] **Step 1: Write `ci.yml`** triggered on `push` to `main` and on `pull_request`, with three jobs on `ubuntu-latest`. Use the current major versions of `actions/checkout`, `actions/setup-python` and `actions/setup-node`, and confirm each tag exists.
  - `backend`:
    - Service `pgvector/pgvector:pg18` with a health check.
    - Python 3.13 with pip cache; `pip install -r backend/requirements-dev.txt`.
    - Env `TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres`, `REQUIRE_DB_TESTS=1`, `DATABASE_URL=postgresql://unused:unused@localhost:1/unused`, `GROQ_API_KEY=ci-dummy`.
    - Run `pytest -q -rs` in `backend/`.
  - `frontend`: Node 20 with npm cache; `npm ci`, `npx tsc --noEmit`, `npm run lint`, `npm run build` in `frontend/`.
  - `docker`: `docker compose up -d --build --wait`, then `curl -fsS http://localhost:8000/health`, then `docker compose down -v` (always).
- [ ] **Step 2: Write `dependabot.yml`.** Weekly updates for `pip` in `/backend`, `npm` in `/frontend` and `github-actions` in `/`, with `open-pull-requests-limit: 5`.
- [ ] **Step 3: Run `npm audit fix` without `--force`** in `frontend/`. Then `npx tsc --noEmit`, `npm run lint` and `npm run build` must be clean. Report what `npm audit` shows before and after. If the `braces` advisory needs `--force`, leave it and say so.
- [ ] **Step 4: Commit** `ci: add GitHub Actions workflow and Dependabot`.
- [ ] **Step 5: Push and verify.** `git push -u origin feat/phase-0-foundation`. The GitHub CLI is not installed and the repo is private, so the controller asks the user to open the Actions tab and confirm all three jobs are green. If a job fails, the user pastes the failing step's log and the fix goes through the review loop.

---

## Out of scope
Eval rerun (Groq quota), auth, ownership, storage, queues, deploy. All of these are later phases.
