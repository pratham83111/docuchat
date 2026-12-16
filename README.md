# DocuChat

DocuChat lets you upload PDFs and ask questions about them. Every answer cites the passages it came from, and each citation opens the passage it points to. The repo also includes an evaluation harness, so the quality of the answers is measured instead of assumed.

The backend is FastAPI with Postgres and pgvector. The frontend is Next.js. Nothing is deployed yet; this README covers running it locally.

## How it works

1. **Read and split.** Each PDF is read page by page and cut into overlapping passages. Every passage remembers the page it came from.
2. **Turn passages into vectors.** A small embedding model (bge-small) converts each passage into numbers that capture its meaning. They are stored in Postgres with pgvector.
3. **Search two ways.** A question is matched by meaning and by exact keywords. The two ranked lists are merged with reciprocal rank fusion, so a passage that scores well on both rises to the top.
4. **Answer with citations.** The best passages go to an open model (gpt-oss-120b on Groq), which has to cite them by number.

## Run it locally

You need Python 3.13 (the version this was built and evaluated with), Node.js 20.9 or newer (the minimum Next.js 16 supports), a Postgres database where the pgvector extension is available, a Groq API key, and S3-compatible storage for the uploaded PDFs (Supabase Storage works; see below).

Backend (from `backend/`). Create a virtual environment and install the dependencies:

```
python -m venv .venv
./.venv/Scripts/python -m pip install -r requirements-dev.txt     # Windows
.venv/bin/python -m pip install -r requirements-dev.txt           # macOS / Linux
cp .env.example .env        # then fill in the values
```

The commands below use the Windows path `./.venv/Scripts/python`. On macOS or Linux use `.venv/bin/python` instead.

Set up storage for the uploaded PDFs. The API keeps every original in a private bucket, and uploads are refused (503) until storage is configured. With Supabase:

1. Create a Supabase project (the free plan is enough).
2. In Storage, create a bucket named `documents` and leave it private.
3. In the storage settings, under S3 access, create an access key. The same page shows the S3 endpoint and region.
4. In `backend/.env`, set `STORAGE_ENDPOINT`, `STORAGE_REGION`, `STORAGE_BUCKET` (`documents`), `STORAGE_ACCESS_KEY_ID` and `STORAGE_SECRET_ACCESS_KEY`. The secret key is shown only once.

Any other S3-compatible service works the same way with its own endpoint and keys.

Load the three sample papers. The seed script creates the pgvector extension and the tables itself, so the API does not need to be started first:

```
./.venv/Scripts/python -m scripts.seed_samples
```

Start the API:

```
./.venv/Scripts/python -m uvicorn app.main:app --port 8000 --reload
```

Run the evaluation. It only reads the database, and writes `backend/eval/results.json` (the summary the results page shows) and `backend/eval/results.details.json` (every question's retrieved pages, answer and verdict, so the numbers can be checked by hand):

```
./.venv/Scripts/python -m eval.run_eval
```

The evaluation uses only the main model (`GROQ_MODEL`). It never falls back to a backup model, so every answer in the results comes from the model the results name; a rate-limited request is retried instead.

Frontend (from `frontend/`):

```
cp .env.example .env.local
npm install
npm run dev
```

Fill in `frontend/.env.local`: a random `BETTER_AUTH_SECRET` of at least 32 characters (for example `openssl rand -base64 32`) and the same `DATABASE_URL` as the backend. Better Auth keeps its users and sessions in that database; its tables come from the backend migrations, so start the API (or run `python -m app.migrate`) first.

Then open http://localhost:3000. The results page is at `/eval`.

### Uploads and processing

An upload must be a text PDF of at most 10 MB and 100 pages (`MAX_UPLOAD_MB`, `MAX_PDF_PAGES`). Scanned PDFs have no text layer and are not read.

1. **Check and store.** The API checks the file (a real PDF, not encrypted, within the limits), saves the original in the bucket as `documents/<user id>/<document id>.pdf`, and replies at once with the status `queued`.
2. **Queue.** The document and an ingestion job are written to Postgres in one transaction. The queue is a table (`ingest_jobs`), so no extra service is needed.
3. **Process in the background.** A worker thread inside the API claims the oldest job, reads the PDF back from storage, splits and embeds it, and marks the document `ready`. A failed attempt is retried, up to 3 attempts in all; a job left by a crashed worker is picked up again once its lease expires.
4. **Show progress.** The document list shows "Processing…" and polls until the document is ready; only then can it be selected. If processing fails, the reason appears under the document name (for example, when a PDF has no extractable text). A failed document does not count toward the document limit.

The worker runs whenever storage is configured; set `WORKER_ENABLED=false` to turn it off (the tests do).

`requirements-dev.txt` adds the test tools on top of `requirements.txt`; the Docker image installs only `requirements.txt`. Run the backend tests with `./.venv/Scripts/python -m pytest`. Database tests run only when `TEST_DATABASE_URL` points at a throwaway Postgres with pgvector; they wipe that database's `public` schema and refuse to run against `DATABASE_URL`.

### Removing documents

Each of your documents has a "Remove" button in the document list, with a confirmation before anything is deleted. Only documents that are ready or failed can be removed; one that is still processing cannot (the API answers 409). The sample papers cannot be removed. Removing a document deletes its passages, its processing job and the stored original PDF in the bucket, and frees its place in your document limit if it was a ready document. If the stored file cannot be deleted right after the document is removed, the database entry is already gone and the orphaned file is only logged for later cleanup.

### Chats

Every question and answer is saved, per user, as a chat. The "Chats" list on the left shows your chats, newest first. A new chat is titled with its first question, cut to 60 characters. Opening a saved chat brings back its questions and answers, the passages each answer cited, and the documents that were selected. Only you can see your chats; another user's chat looks the same as one that does not exist.

Follow-up questions are understood in context. With each new question, the last three turns of the chat go to the model. Before searching, the model also rewrites a follow-up such as "And what about its feed-forward size?" into a standalone search query. The search still looks only in the documents you selected.

Chats can be renamed (up to 80 characters) and deleted. Deleting a chat removes all its messages. "New chat" starts an empty chat; a chat is saved only once its first answer is complete. A guest who signs in keeps their chats, along with their documents and question counts.

| | Chats | Messages per chat |
| --- | --- | --- |
| Guest | 10 | 40 |
| Signed in | 100 | 40 |

A message is one question or one answer, so a chat holds 20 questions. When a chat is full, start a new one. When you reach the chat limit, delete a chat to start another. These limits are backend settings (`GUEST_MAX_CONVERSATIONS`, `USER_MAX_CONVERSATIONS`, `MAX_CONVERSATION_MESSAGES`).

### Run with Docker

With Docker installed, this starts Postgres with pgvector (published on port 5433) and the API (on http://localhost:8000) in one command. Values from `backend/.env` are used if the file exists, except `DATABASE_URL` and the `AUTH_*` settings, which compose sets itself. The frontend still runs on the host, so the container fetches its public keys from `host.docker.internal:3000`.

1. Start the stack and load the sample papers:

   ```
   docker compose up --build
   docker compose exec backend python -m scripts.seed_samples
   ```

2. In `frontend/`, copy `.env.example` to `.env.local` and set:

   ```
   DATABASE_URL=postgresql://postgres:postgres@localhost:5433/docuchat
   NEXT_PUBLIC_API_URL=http://localhost:8000
   BETTER_AUTH_URL=http://localhost:3000
   BETTER_AUTH_SECRET=<random string of at least 32 characters>
   ```

   The frontend must use the compose database (port 5433), not another one, so users and documents live together.

3. Run `npm install` and `npm run dev`, then open http://localhost:3000.

Compose does not start any storage, so uploads return 503 ("File storage is not configured.") until the five `STORAGE_*` variables are set in `backend/.env`. The sample papers work without it.

### Database migrations

The schema lives in numbered SQL files in `backend/app/migrations/` (`0001_initial.sql`, `0002_...`). The API applies any pending ones on startup, and you can apply them yourself with:

```
./.venv/Scripts/python -m app.migrate
```

Each file runs once and is recorded with a checksum in the `schema_migrations` table. Never edit a file that has been applied; add a new `NNNN_description.sql` instead.

### Accounts and limits

Every visitor starts as a guest: the app creates an anonymous session on the first visit, with no sign-up. Signing in with Google is optional and appears only when it is configured. A guest who signs in keeps the documents they uploaded and the questions they asked.

Each user sees the three sample papers and their own uploads, nobody else's. Uploads made before accounts existed have no owner and are shown to nobody.

| | Documents | Questions per day (UTC) |
| --- | --- | --- |
| Guest | 3 | 20 |
| Signed in | 20 | 100 |

The limits are backend settings (`GUEST_MAX_DOCUMENTS`, `GUEST_DAILY_QUESTIONS`, `USER_MAX_DOCUMENTS`, `USER_DAILY_QUESTIONS`). On top of them, each user can upload 10 files per hour and ask 10 questions per minute.

The frontend signs a short-lived token (EdDSA) for each API request, and the backend checks it against the frontend's public keys at `AUTH_JWKS_URL`. `BETTER_AUTH_URL` (frontend) and `AUTH_ISSUER` / `AUTH_AUDIENCE` (backend) must match exactly, including no trailing slash, or every token is rejected.

To enable Google sign-in:

1. In the Google Cloud console, create an OAuth client of type "Web application".
2. Add the authorized redirect URI `http://localhost:3000/api/auth/callback/google`.
3. In `frontend/.env.local`, set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` from the client, and `NEXT_PUBLIC_GOOGLE_AUTH=1`. Restart `npm run dev`.

### Environment variables

Backend (`backend/.env`, never commit it):

| Name | What it does |
| --- | --- |
| `DATABASE_URL` | Postgres connection string. The database needs pgvector. |
| `GROQ_API_KEY` | Key used to call the answer model and the judge model on Groq. |
| `GROQ_MODEL` | Model that writes the answers. |
| `LLM_FALLBACK_MODELS` | Backup models on Groq, comma-separated, tried in order when the main model is rate-limited, unreachable or unavailable. Optional; default `openai/gpt-oss-20b`. |
| `JUDGE_MODEL` | Model that grades the answers in the evaluation. |
| `ALLOWED_ORIGINS` | Origins the API accepts requests from (CORS). |
| `MAX_UPLOAD_MB` | Largest PDF the upload endpoint accepts. Default 10. |
| `MAX_PDF_PAGES` | Most pages an uploaded PDF may have. Default 100. |
| `STORAGE_ENDPOINT`, `STORAGE_REGION`, `STORAGE_BUCKET` | S3-compatible storage for the original PDFs. Uploads return 503 while any storage setting is empty. |
| `STORAGE_ACCESS_KEY_ID`, `STORAGE_SECRET_ACCESS_KEY` | Access key for that storage. |
| `WORKER_ENABLED`, `WORKER_POLL_SECONDS` | Background processing of uploads. Optional; default on, polling every 2 seconds. |
| `AUTH_JWKS_URL` | Where the frontend publishes the public keys that sign API tokens. |
| `AUTH_ISSUER` | Expected token issuer. Must equal the frontend's `BETTER_AUTH_URL` exactly. |
| `AUTH_AUDIENCE` | Expected token audience. Must equal the frontend's `BETTER_AUTH_URL` exactly. |
| `GUEST_MAX_DOCUMENTS`, `GUEST_DAILY_QUESTIONS` | Guest limits. Optional; default 3 and 20. |
| `USER_MAX_DOCUMENTS`, `USER_DAILY_QUESTIONS` | Signed-in limits. Optional; default 20 and 100. |
| `GUEST_MAX_CONVERSATIONS`, `USER_MAX_CONVERSATIONS` | Most saved chats per guest and per signed-in user. Optional; default 10 and 100. |
| `MAX_CONVERSATION_MESSAGES` | Most messages (questions plus answers) in one chat. Optional; default 40. |

Frontend (`frontend/.env.local`):

| Name | What it does |
| --- | --- |
| `NEXT_PUBLIC_API_URL` | Where the backend is running. |
| `NEXT_PUBLIC_REPO_URL` | Optional. Shows a "View the source" link in the footer when set. |
| `BETTER_AUTH_SECRET` | Server only. Signs sessions; at least 32 random characters. |
| `BETTER_AUTH_URL` | The frontend's own URL, such as `http://localhost:3000`, with no trailing slash. |
| `DATABASE_URL` | Server only. The same Postgres database as the backend. Never prefix it with `NEXT_PUBLIC_`. |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Optional. Google OAuth client for sign-in. |
| `NEXT_PUBLIC_GOOGLE_AUTH` | Set to `1` to show "Sign in with Google" (needs both Google keys). Default `0`. |

## Evaluation results

30 hand-written questions about the sample papers, run on 2026-10-26. Answers were written by `openai/gpt-oss-120b` and judged by `qwen/qwen3.8-27b`.

| Measure | Result |
| --- | --- |
| Right page in the top 5 (hit rate) | 0.933 (93.3%) |
| Right page ranked early (mean reciprocal rank) | 0.713 |
| Answers backed by the sources (faithfulness) | 0.964 (96.4%) |
| Answers that address the question (relevance) | 0.867 (86.7%) |
| Questions left unanswered (refusal rate) | 0.067 (6.7%) |

28 of the 30 answers were judged; the other 2 were refusals. There were 0 judge failures. Retrieval is scored against the page that holds the answer. Faithfulness is computed over the judged answers only, and a refusal counts as not relevant.

An earlier run on 2026-10-22 scored 0.900 and 0.676 for the two retrieval measures. The only change since is that page 9 was added as a correct page for two Transformer questions whose answer also sits in a table there; the three answer measures were identical in both runs.

### What the numbers show

On this small corpus, the unchanged pipeline put a correct page in the top 5 for 28 of 30 questions, and an LLM judge from a different model family graded 27 of the 28 answered responses as supported by the retrieved passages. They do not show quality on unseen or private documents, whether each citation points at the right passage, or human-verified answer quality. See the limits below.

Every answer, the pages retrieved for it and the judge's verdict are in `backend/eval/results.details.json`, so the scores can be checked by hand. The four cases worth knowing about were checked that way, together with five random questions that came out fine:

- `rag-07` (refusal): the page with the answer was not retrieved, and the model correctly said it could not find it.
- `rag-05` (refusal): the correct page was retrieved at rank 5, but the model still said it could not find the answer. This is a real miss in answer generation, not in the judge.
- `bert-06` (judged unfaithful and not relevant): the correct page was not retrieved, and the model answered from a different paragraph about averaging over five restarts instead of the real reason (fine-tuning was unstable, so the best of several restarts was kept). The judge was right.
- `bert-10` (judged not relevant): the answer gave the step count and batch size correctly but said the number of epochs was not available, although that page was retrieved at rank 4.

## Known limits

- Text PDFs only. Scanned documents have no text layer and are not read.
- Free-tier rate limits apply: besides the quotas above, the API limits each user to 10 uploads per hour and 10 questions per minute, and Groq's own free-tier limits apply on top.
- Guest sessions are not limited per client. Anyone can create new guest sessions to get fresh quotas, and guests who stay inactive past the session lifetime leave their documents unreachable. Before the app is deployed publicly, add rate limiting on sign-in and an IP-based limit on the API, plus a cleanup job for old guests.
- When the main model is busy, a backup model may answer instead. It can answer slightly differently, and its answers are not covered by the evaluation; the chat says when a backup model answered. If every model is unavailable, the question is not counted against the daily limit.
- A follow-up question costs one extra small model call, to rewrite it as a standalone search query. That call does not count toward the daily question limit. If it fails, the follow-up is searched as typed.
- Deleting a document does not delete old chats. They keep the passages they were answered from, so their citations still open, but the document can no longer be selected for new questions.
- The chat list shows the 200 most recent chats. A guest's chats move to the account on sign-in, so an account can briefly hold more than 100 chats; new chats are blocked until some are deleted.
- A turn is saved only when its answer finishes. If you close the page mid-answer, that turn is lost, but the question still counts toward the daily limit.
- Chats cannot be searched, shared or exported.
- Only three sample papers are included.
- The evaluation is 30 hand-written questions, so small differences between runs are noise.
- Refusals are detected by phrase matching, so an unusual wording of "I don't know" can be missed.
- The judge is an LLM. Its grades are useful for comparison but are not ground truth.
- The three samples are very well-known papers, probably in both models' training data. A correct answer may come from memory rather than from retrieval, and the judge may accept remembered claims as supported. Scores on your own private PDFs are likely to be lower.
- The corpus is tiny (3 papers, 83 passages). Retrieval over a real library is harder.
- The questions, gold pages and reference answers were written with the same AI-assisted process that built the system, not by independent annotators. Each question names its paper ("Transformer", "BERT", "RAG"), which makes the papers easy to tell apart.
- Faithfulness is judged against all the passages the model was given, not citation by citation. The judge also sees the reference answer.
- It is a single run. Answers use temperature 0.1 and there are no confidence intervals. With 30 questions, one question moves a rate by 3.3 points.
