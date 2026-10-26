# Phase 2A: Reliable Answers and Document Management Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Answers keep working when the main model is rate-limited, users can remove their own documents, and the frontend is split into focused pieces so chat history and a PDF viewer can be added next.

**Architecture:**
- **Fallback:** `generate.stream_answer` tries an ordered list of Groq models. Groq's daily token cap is per model, so a second model has its own budget. It switches models only before the first token is sent, and reports which model answered. If every model fails, `/chat` returns 503 and gives the question back to the user's daily quota.
- **Delete:** a new `DELETE /documents/{id}` removes an owner's `ready` or `failed` document. Chunks and jobs go with it through the existing cascades; the stored original is removed best-effort afterwards.
- **Frontend:** `DocuChat.tsx` (370 lines) is split into two hooks (`useDocuments`, `useChat`) and four components with no change in behaviour. Then the model note and the Remove button are added on top.

**Tech Stack:** FastAPI and psycopg 3, the Groq SDK (existing), pytest, Next.js 16 with vitest. No new dependencies.

**Spec:** `C:\Users\HP\.claude\plans\so-i-am-aa-glittery-stonebraker.md`, Phase 2:
- **Covered:** item 1 (backup AI model, Groq models only), the delete part of item 4 (document management), and item 5 (frontend restructure).
- **Plan 2B:** chat history and follow-ups.
- **Plan 2C:** real PDF viewer, upload progress bar and landing page.
- **Deferred until the user supplies a key:** a backup provider other than Groq.

**Verified facts:**
- Groq's free-tier daily token cap applies per model (the rate-limit error names the model).
- The Groq models on the user's key include `openai/gpt-oss-120b` (primary), `openai/gpt-oss-20b`, `openai/gpt-oss-safeguard-20b`, `qwen/qwen3.8-27b` (the eval judge) and `allam-2-7b`.
- `jobs.complete_job` and `fail_job` fence stale workers.

## Global Constraints

- All code, identifiers, UI copy, comments, commit messages and docs in English. UI copy is sentence case, plain words, no all-caps labels. The Paper design system is final: use existing tokens, no restyling.
- Work on branch `feat/phase-2a-reliability` from `main`. Python runs from `backend/` as `./.venv/Scripts/python`.
- Neon sits behind a transaction-mode pooler: no session-level state (`SET` without `LOCAL`, session advisory locks, `LISTEN`).
- Never print or log secrets (`DATABASE_URL`, `STORAGE_*`, `GROQ_API_KEY`, `BETTER_AUTH_SECRET`).
- Tests never touch production. Database tests use `TEST_DATABASE_URL` (`clean_db`); they skip locally and run in CI. Storage tests use `MemoryStorage`. LLM tests use fake clients.
- Production writes in this plan are limited to Task 5's end-to-end rows, which are deleted at the end of that task. Existing documents are never modified or deleted.
- Fallback rules:
  - **Models:** `settings.groq_model` first, then `settings.llm_fallback_models` (comma-separated, default `openai/gpt-oss-20b`), duplicates removed, order kept.
  - **Eligible failures:** `groq.RateLimitError`, `groq.APIConnectionError` (including timeouts), `groq.InternalServerError`, `groq.NotFoundError`.
  - **Not eligible:** every other Groq error (for example authentication or bad request). These are configuration or request bugs and must surface.
  - **Mid-answer:** once a token has been produced, a failure is never retried on another model.
  - **Evaluation:** `generate.answer` (used by the eval) uses only the primary model, so measured quality stays about the named model.
- Chat failure copy:
  - all models failed: 503 "The answer service is busy right now. Please try again in a few minutes."
  - failure after streaming started: SSE `error` event "The answer stopped unexpectedly. Please try again."
- Delete rules:
  - not visible to the user: 404 "Document not found"
  - sample: 403 "Sample documents cannot be removed."
  - queued or processing: 409 "This document is still being processed. Try again in a moment."
  - success: 204, and the stored original is deleted afterwards; a storage failure is logged and does not fail the request.
- Delete UI copy:
  - button "Remove"
  - confirmation "Remove this document?" with buttons "Remove" and "Keep"
  - fallback note "Answered by a backup model ({name}) because the main one is busy."
- Restructure rule: Task 3 moves code without changing behaviour. Moved blocks are copied verbatim; the only edits allowed are imports, props and function signatures needed to connect the pieces.
- No new dependencies.
- Commit messages end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- Next.js 16 has breaking changes: read `frontend/node_modules/next/dist/docs/` before changing Next-specific code. This plan only changes client components and hooks, so a focused read of the "use client" guide is enough.

## Review Focus

- **Mid-answer failure:** a failure after the first token must not start a second model (it would duplicate or contradict the text already sent). Task 1 `test_failure_after_first_token_is_not_retried`.
- **Misconfiguration hidden by the backup:** a wrong or revoked API key must surface as an error, not silently succeed on another model. Task 1 `test_does_not_fall_back_on_authentication_error`.
- **Lost quota on outage:** when every model fails the user must not lose a question from their daily quota. Task 1 `test_chat_returns_503_and_refunds_when_all_models_fail`, plus the database test `test_refund_question_never_goes_below_zero`.
- **Delete while processing:** a document that is queued or processing must not be deletable, or the worker could write chunks for a document that no longer exists. Task 2 `test_delete_refuses_documents_that_are_not_ready_or_failed`.
- **Someone else's or a sample document:** another user's document returns 404 and a sample returns 403, and neither is touched. Task 2 `test_delete_never_touches_other_users_or_samples`.
- **Behaviour drift in the split:** the stale-list and auto-select logic in the documents list was fixed twice after review; moving it must change nothing. Task 3 verbatim-move rule, checked by the task reviewer line by line, and the live check in Task 5.

## File Structure

```
backend/app/generate.py                 model chain, fallback streaming, ModelsUnavailable, ModelChoice
backend/app/config.py                   + llm_fallback_models
backend/app/store.py                    + refund_question, get_visible_document, delete_owned_document
backend/app/main.py                     chat uses the chain (503, model/error events); DELETE /documents/{id}
backend/tests/test_generate.py, test_api_chat.py, test_api_delete.py, test_store_ownership.py (db tests), test_store_delete.py (db tests)
frontend/lib/citations.ts (+ .test.ts)  citation parsing moved out of the component
frontend/lib/useDocuments.ts            documents list, polling, selection, upload (moved), remove (Task 4)
frontend/lib/useChat.ts                 messages, ask, active source (moved)
frontend/components/CitedText.tsx, SourceSheet.tsx, DocumentSidebar.tsx, ChatPanel.tsx
frontend/components/DocuChat.tsx        composes the pieces (~80 lines)
frontend/lib/api.ts, docs.ts (+ tests)  deleteDoc, onModel/error events, isRemovable, withoutDoc
README.md, backend/.env.example
```

---

### Task 1: Model fallback chain

**Files:**
- Modify: `backend/app/generate.py`, `backend/app/config.py` (add `llm_fallback_models: str = "openai/gpt-oss-20b"`), `backend/.env.example` (`LLM_FALLBACK_MODELS=openai/gpt-oss-20b`), `backend/app/store.py` (add `refund_question`), `backend/app/main.py` (chat route)
- Create: `backend/tests/test_api_chat.py`
- Test: `backend/tests/test_generate.py`, `backend/tests/test_store_ownership.py`

**Interfaces:**
- Produces:
  ```python
  # generate.py
  class ModelsUnavailable(Exception): ...
  @dataclass(frozen=True)
  class ModelChoice: name: str; is_fallback: bool
  def model_chain() -> list[str]
  def stream_answer(question: str, chunks: list[dict], *, models: list[str] | None = None,
                    client=None) -> tuple[ModelChoice, Iterator[str]]
  def answer(question: str, chunks: list[dict]) -> str     # primary model only; ModelsUnavailable propagates
  # store.py
  def refund_question(user_id: str, day: date) -> None     # questions = GREATEST(questions - 1, 0)
  ```
- `stream_answer`: for each model in order, open the stream and read until the first non-empty token; return `(ModelChoice(model, index > 0), tokens)` where `tokens` yields that first token and then the rest. An empty stream counts as a failure of that model. An eligible failure moves on to the next model; an ineligible one propagates; running out of models raises `ModelsUnavailable`. `models=None` means `model_chain()`; `client=None` means a Groq client built from `settings.groq_api_key`.
- `/chat` order after the existing checks (404, quota) and retrieval:
  - no sources → the existing "could not find anything relevant" path, with no model call;
  - otherwise call `stream_answer`. On `ModelsUnavailable`, call `store.refund_question(user.id, today)` with the same UTC `today` used for `record_question`, and raise 503 with the copy above.
  - The event stream is `sources`, then `model` (`{"name", "fallback"}`), then `token`s, then `done`. An exception while iterating tokens is logged (class name only) and becomes one `error` event followed by `done`.

- [ ] **Step 1: Create the branch** `feat/phase-2a-reliability` from `main`.
- [ ] **Step 2: Write failing tests** (offline; fake Groq clients exposing `chat.completions.create`, and groq exceptions built with an `httpx.Response`):
  - `test_generate.py`:
    - `test_model_chain_deduplicates_and_keeps_order` (primary repeated in the fallback list)
    - `test_falls_back_to_next_model_on_rate_limit` (choice name is the second model, `is_fallback` true, tokens joined correctly)
    - `test_falls_back_when_first_model_yields_nothing`
    - `test_falls_back_on_not_found_and_server_error` (parametrised)
    - `test_does_not_fall_back_on_authentication_error` (propagates; second model never called)
    - `test_all_models_failing_raises_models_unavailable`
    - `test_failure_after_first_token_is_not_retried` (stream yields one token then raises; consuming raises; exactly one `create` call)
    - `test_answer_uses_only_primary_model` (primary rate-limited → `ModelsUnavailable`; fallback never called)
  - `test_api_chat.py` (TestClient with `current_user` override; patch `store`, `retrieve`, `generate.stream_answer`, and `store.init_schema`):
    - `test_chat_returns_503_and_refunds_when_all_models_fail` (refund recorded with the user id and the same date `record_question` got)
    - `test_chat_sends_model_event_before_tokens` (parse the SSE body: order is sources, model, token…, done; fallback flag mirrors the choice)
    - `test_chat_midstream_failure_sends_error_event_and_done`
    - `test_chat_with_no_sources_makes_no_model_call` (the model call patched to fail the test if used)
  - `test_store_ownership.py` (database): `test_refund_question_never_goes_below_zero` (record twice, refund three times → 0, never negative).
- [ ] **Step 3: Run `./.venv/Scripts/python -m pytest tests/test_generate.py tests/test_api_chat.py -v`.** Expected: FAIL (names missing). The database test skips locally.
- [ ] **Step 4: Implement** `generate.py`, the config field, `refund_question` and the route changes. Update existing chat tests that assumed the old `stream_answer` return type.
- [ ] **Step 5: Run the full suite.** Expected: all pass, database tests skipped locally.
- [ ] **Step 6: Commit** `feat(api): fall back to a backup model when the main one is unavailable`.

### Task 2: Delete a document

**Files:**
- Modify: `backend/app/store.py`, `backend/app/main.py`
- Create: `backend/tests/test_api_delete.py`, `backend/tests/test_store_delete.py`

**Interfaces:**
- Consumes: `get_storage()`, `Storage.delete` (Phase 1B); `_VISIBLE` in `store.py`; `limiter` and `rate_limit_key`.
- Produces:
  ```python
  # store.py
  def get_visible_document(owner_id: str, doc_id: str) -> dict | None
      # {"id", "status", "is_sample", "storage_key"} for a sample or one of the owner's documents
  def delete_owned_document(owner_id: str, doc_id: str) -> tuple[bool, str | None]
      # DELETE ... WHERE id = %s AND owner_id = %s AND NOT is_sample AND status IN ('ready','failed')
      # RETURNING storage_key; (False, None) when nothing matched
  # main.py
  @app.delete("/documents/{doc_id}", status_code=204)   # burst limit "30/hour" per user
  ```
- Route order: `get_visible_document` → 404 / 403 / 409 per Global Constraints → `delete_owned_document` (if it returns `(False, None)`, answer 409 with the same processing copy) → best-effort `storage.delete(key)` when a key and storage exist → 204. The route is `/documents/{doc_id}`, not `/docs/...`, to stay clear of FastAPI's interactive `/docs` page.

- [ ] **Step 1: Write failing offline tests** (`test_api_delete.py`; fake store functions and `MemoryStorage`):
  - `test_delete_requires_auth` (401)
  - `test_delete_unknown_or_foreign_document_returns_404` (the store functions are not asked to delete)
  - `test_delete_sample_returns_403`
  - `test_delete_processing_document_returns_409` (and `delete_owned_document` is not called)
  - `test_delete_removes_stored_original_and_returns_204` (the `MemoryStorage` key is gone)
  - `test_delete_succeeds_when_storage_delete_fails` (storage raises; still 204)
  - `test_delete_conflict_when_state_changes_between_check_and_delete` (`delete_owned_document` returns `(False, None)` → 409)
- [ ] **Step 2: Write failing database tests** (`test_store_delete.py`, using `clean_db`; they skip locally):
  - `test_delete_owned_document_removes_chunks_and_jobs`
  - `test_delete_refuses_documents_that_are_not_ready_or_failed` (queued and processing rows stay, with their jobs)
  - `test_delete_never_touches_other_users_or_samples`
  - `test_delete_frees_document_quota` (`count_owned_documents` goes down by one; a failed document can be deleted too)
- [ ] **Step 3: Run the new files.** Expected: offline tests FAIL; database tests skip.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run the full suite.** Expected: pass.
- [ ] **Step 6: Commit** `feat(api): let users remove their own documents`.

### Task 3: Split the frontend component

**Files:**
- Create: `frontend/lib/citations.ts`, `frontend/lib/citations.test.ts`, `frontend/lib/useDocuments.ts`, `frontend/lib/useChat.ts`, `frontend/components/CitedText.tsx`, `frontend/components/SourceSheet.tsx`, `frontend/components/DocumentSidebar.tsx`, `frontend/components/ChatPanel.tsx`
- Modify: `frontend/components/DocuChat.tsx`

**Interfaces:**
- Produces:
  ```ts
  // lib/citations.ts
  export const CITATION_RE: RegExp                       // /[[【](\d+)[\]】]/g, as in DocuChat.tsx today
  export function citedNumbers(text: string): Set<number>
  export function visibleSources(sources: Source[], text: string): Source[]   // only cited ones; all when none are cited
  // lib/useDocuments.ts
  type Report = (message: string | null) => void
  export function useDocuments(report: Report): {
    docs: Doc[]; loading: boolean; selected: string[]; chatIds: string[]; uploading: boolean
    toggle(id: string): void
    upload(file: File | undefined): Promise<void>
  }
  // lib/useChat.ts
  export type Message = { role: "user" | "assistant"; text: string; sources?: Source[] }
  export function useChat(chatIds: string[], report: Report): {
    messages: Message[]; busy: boolean; activeSource: Source | null
    setActiveSource(source: Source | null): void
    ask(question: string): Promise<boolean>              // false when nothing was sent (empty text, busy, or no ready document)
  }
  ```
- `DocuChat` owns `const [error, setError] = useState<string | null>(null)` and the `question` input state, passes `setError` as `report`, and shows `error` exactly where it does today. This keeps the single shared error behaviour (an upload error is cleared when a question is asked, and the other way round).
- Components receive plain props (the pieces of state and handlers they render); they hold no data logic.
- Verbatim-move rule: the refs and effects (`awaitingRef`, `heldRef`, `seqRef`, `inFlightRef`, `docsRef`, `selectedRef`, `applyList`, the initial load, the 3-second polling, auto-scroll, narrow-screen scroll of the source sheet) and the JSX with all class names move unchanged.

- [ ] **Step 1: Write failing tests** in `citations.test.ts`:
  - `citedNumbers` reads `[1]`, full-width `【2】` and mixed text, and returns an empty set for none;
  - `visibleSources` returns only cited sources, and all of them when the answer cites none.
- [ ] **Step 2: Run `npm test`.** Expected: FAIL (module missing).
- [ ] **Step 3: Extract `lib/citations.ts`** and use it in `CitedText` and the sources list.
- [ ] **Step 4: Move the rest** into the hooks and components per the interfaces; reduce `DocuChat.tsx` to composition.
- [ ] **Step 5: Verify.**
  - `npm test`, `npm run typecheck`, `npm run lint` and the build with dummy env (`BETTER_AUTH_SECRET=<32+ chars> BETTER_AUTH_URL=http://localhost:3000 DATABASE_URL=postgresql://unused:unused@localhost:1/unused`) must all be clean.
  - `git diff --stat` must show `DocuChat.tsx` shrinking and the moved code appearing elsewhere. In the report, list each moved block with its old and new location so the reviewer can compare it line by line.
- [ ] **Step 6: Commit** `refactor(web): split the chat page into hooks and components`.

### Task 4: Backup-model note and Remove button

**Files:**
- Modify: `frontend/lib/api.ts`, `frontend/lib/docs.ts`, `frontend/lib/api.test.ts`, `frontend/lib/docs.test.ts`, `frontend/lib/useDocuments.ts`, `frontend/lib/useChat.ts`, `frontend/components/DocumentSidebar.tsx`, `frontend/components/ChatPanel.tsx`, `frontend/components/DocuChat.tsx`

**Interfaces:**
- Consumes: Task 3's hooks and components; the backend contract from Tasks 1-2 (`model` and `error` SSE events, `DELETE /documents/{id}` returning 204 or an error body with `detail`).
- Produces:
  ```ts
  // api.ts
  export type ModelInfo = { name: string; fallback: boolean }
  // streamChat handlers gain onModel(info: ModelInfo); an `error` SSE event throws new Error(data)
  export async function deleteDoc(id: string): Promise<void>      // throws Error(detail) on failure
  // docs.ts
  export function isRemovable(doc: Doc): boolean                  // !is_sample && status is "ready" or "failed"
  export function withoutDoc(docs: Doc[], id: string): Doc[]
  // useDocuments gains: remove(id: string): Promise<void>
  // useChat's Message gains: model?: ModelInfo
  ```
- UI:
  - **Backup note:** under an answer whose `model.fallback` is true, one small line (`text-xs text-ink-soft`, sans) with the copy above. Nothing is shown otherwise.
  - **Sidebar:** each removable document shows a small "Remove" text button (`aria-label` "Remove {name}"). Clicking it replaces the button with "Remove this document?", a "Remove" button and a "Keep" button; only one confirmation is open at a time.
  - **After removal:** the document leaves the list and the selection. In-flight list requests that started earlier are ignored, as after an upload (`seqRef` is bumped). Errors (for example the 409 sentence) go through the shared `report`.
  - Other layout and styles are unchanged.

- [ ] **Step 1: Write failing vitest tests:**
  - `docs.test.ts`:
    - `isRemovable` is false for samples, queued and processing, and true for ready and failed non-samples
    - `withoutDoc` removes by id and keeps order
  - `api.test.ts` (stub `fetch`):
    - `deleteDoc sends DELETE to the encoded id`
    - `deleteDoc throws the backend detail on 409`
    - `streamChat calls onModel with the model event`
    - `streamChat throws when the stream sends an error event`
- [ ] **Step 2: Run `npm test`.** Expected: FAIL.
- [ ] **Step 3: Implement** the api, docs and hook changes, then the UI.
- [ ] **Step 4: Verify:** `npm test`, `npm run typecheck`, `npm run lint` and the build with dummy env, all clean.
- [ ] **Step 5: Commit** `feat(web): show backup-model notice and let users remove documents`.

### Task 5: Live end-to-end check, docs and CI

**Files:** Modify `README.md`, `backend/.env.example` (already updated in Task 1; confirm), `.github/workflows/ci.yml` (only if needed)

- [ ] **Step 1: Live checks** with the real backend and frontend, a Playwright script in the scratchpad (`channel: "msedge"`), two separate guests A and B, plus two throw-away backend instances (ports 8001 and 8002, started and stopped by the script; same database, JWKS and storage as the main one):
  - (a) A uploads a small text PDF, waits until ready, clicks "Remove" then "Remove" again. The document disappears from the list.
  - (b) The stored object is gone (`storage.get` fails; print only the outcome) and the database has no rows for that document id (documents, chunks, jobs). A's document count is back to 0.
  - (c) Samples show no Remove button; `DELETE /documents/<sample id>` with A's token returns 403.
  - (d) B's token calling `DELETE /documents/<A's document id>` returns 404, checked while A's document still exists (do this before step (a)'s removal).
  - (e) Real fallback: an instance on port 8001 started with `GROQ_MODEL=this-model-does-not-exist` and `LLM_FALLBACK_MODELS=openai/gpt-oss-20b`. A real `/chat` call (one question on a sample document, one Groq call) returns a `model` event with `fallback: true` and a non-empty answer.
  - (f) Total outage: an instance on port 8002 with both models set to non-existent names. `/chat` returns 503 with the busy copy, and A's `usage_daily.questions` for today is the same as before the call (the refund).
  - Cleanup by captured ids (documents, storage keys, `usage_daily` rows, Better Auth users). Show before and after counts. Existing documents (6 total, 3 samples, 0 owned, 3 unowned) and the jwks row are untouched.
- [ ] **Step 2: README.**
  - Add `LLM_FALLBACK_MODELS` to the backend env table.
  - Add a short "Removing documents" paragraph (only ready or failed documents; samples cannot be removed; the stored original is deleted too).
  - Add a note that the eval uses only the primary model.
  - State the limit that a backup model may answer slightly differently.
- [ ] **Step 3: CI.** Run the backend suite, `npm test`, typecheck, lint and build once more. Confirm the workflow needs no change.
- [ ] **Step 4: Commit** `docs: backup model setting and document removal`, push the branch. The controller asks the user to open the PR.

---

## Out of scope (Plans 2B and 2C, and later)
- **Plan 2B:** chat history (conversations and messages tables, sidebar, rename and delete) and follow-up questions with query rewriting.
- **Plan 2C:** the real PDF viewer with highlighted citations, the upload progress bar and processing detail, and the landing page.
- **Before any public deploy:** guest rotation limits and the old-guest cleanup job.
- **When the user provides a key:** a backup provider other than Groq.
