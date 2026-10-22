# DocuChat

DocuChat lets you upload PDFs and ask questions about them. Every answer cites the passages it came from, and each citation opens the passage it points to. The repo also includes an evaluation harness, so the quality of the answers is measured instead of assumed.

The backend is FastAPI with Postgres and pgvector. The frontend is Next.js. Nothing is deployed yet; this README covers running it locally.

## How it works

1. **Read and split.** Each PDF is read page by page and cut into overlapping passages. Every passage remembers the page it came from.
2. **Turn passages into vectors.** A small embedding model (bge-small) converts each passage into numbers that capture its meaning. They are stored in Postgres with pgvector.
3. **Search two ways.** A question is matched by meaning and by exact keywords. The two ranked lists are merged with reciprocal rank fusion, so a passage that scores well on both rises to the top.
4. **Answer with citations.** The best passages go to an open model (gpt-oss-120b on Groq), which has to cite them by number.

## Run it locally

You need Python 3.13 (the version this was built and evaluated with), Node.js 20.9 or newer (the minimum Next.js 16 supports), a Postgres database where the pgvector extension is available, and a Groq API key.

Backend (from `backend/`). Create a virtual environment and install the dependencies:

```
python -m venv .venv
./.venv/Scripts/python -m pip install -r requirements-dev.txt     # Windows
.venv/bin/python -m pip install -r requirements-dev.txt           # macOS / Linux
cp .env.example .env        # then fill in the values
```

The commands below use the Windows path `./.venv/Scripts/python`. On macOS or Linux use `.venv/bin/python` instead.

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

Frontend (from `frontend/`):

```
cp .env.example .env.local
npm install
npm run dev
```

Then open http://localhost:3000. The results page is at `/eval`.

`requirements-dev.txt` adds the test tools on top of `requirements.txt`; the Docker image installs only `requirements.txt`. Run the backend tests with `./.venv/Scripts/python -m pytest`. Database tests run only when `TEST_DATABASE_URL` points at a throwaway Postgres with pgvector; they wipe that database's `public` schema and refuse to run against `DATABASE_URL`.

### Run with Docker

With Docker installed, this starts Postgres with pgvector and the API (on http://localhost:8000) in one command. Values from `backend/.env` are used if the file exists, except `DATABASE_URL`, which always points at the compose database:

```
docker compose up --build
docker compose exec backend python -m scripts.seed_samples
```

Then run the frontend as above.

### Database migrations

The schema lives in numbered SQL files in `backend/app/migrations/` (`0001_initial.sql`, `0002_...`). The API applies any pending ones on startup, and you can apply them yourself with:

```
./.venv/Scripts/python -m app.migrate
```

Each file runs once and is recorded with a checksum in the `schema_migrations` table. Never edit a file that has been applied; add a new `NNNN_description.sql` instead.

### Environment variables

Backend (`backend/.env`, never commit it):

| Name | What it does |
| --- | --- |
| `DATABASE_URL` | Postgres connection string. The database needs pgvector. |
| `GROQ_API_KEY` | Key used to call the answer model and the judge model on Groq. |
| `GROQ_MODEL` | Model that writes the answers. |
| `JUDGE_MODEL` | Model that grades the answers in the evaluation. |
| `ALLOWED_ORIGINS` | Origins the API accepts requests from (CORS). |
| `MAX_UPLOAD_MB` | Largest PDF the upload endpoint accepts. |

Frontend (`frontend/.env.local`):

| Name | What it does |
| --- | --- |
| `NEXT_PUBLIC_API_URL` | Where the backend is running. |
| `NEXT_PUBLIC_REPO_URL` | Optional. Shows a "View the source" link in the footer when set. |

## Evaluation results

30 hand-written questions about the sample papers, run on 2026-10-22. Answers were written by `openai/gpt-oss-120b` and judged by `qwen/qwen3.8-27b`.

| Measure | Result |
| --- | --- |
| Right page in the top 5 (hit rate) | 0.9 (90.0%) |
| Right page ranked early (mean reciprocal rank) | 0.676 |
| Answers backed by the sources (faithfulness) | 0.964 (96.4%) |
| Answers that address the question (relevance) | 0.867 (86.7%) |
| Questions left unanswered (refusal rate) | 0.067 (6.7%) |

28 of the 30 answers were judged; the other 2 were refusals. There were 0 judge failures. Retrieval is scored against the page that holds the answer. Faithfulness is computed over the judged answers only, and a refusal counts as not relevant.

## Known limits

- Text PDFs only. Scanned documents have no text layer and are not read.
- Free-tier rate limits apply: the API limits uploads to 5 per hour and chat to 20 per hour per client, and Groq's own free-tier limits apply on top.
- Only three sample papers are included.
- The evaluation is 30 hand-written questions, so small differences between runs are noise.
- Refusals are detected by phrase matching, so an unusual wording of "I don't know" can be missed.
- The judge is an LLM. Its grades are useful for comparison but are not ground truth.
- The three samples are very well-known papers, probably in both models' training data. A correct answer may come from memory rather than from retrieval, and the judge may accept remembered claims as supported. Scores on your own private PDFs are likely to be lower.
- The corpus is tiny (3 papers, 83 passages). Retrieval over a real library is harder.
- The questions, gold pages and reference answers were written with the same AI-assisted process that built the system, not by independent annotators. Each question names its paper ("Transformer", "BERT", "RAG"), which makes the papers easy to tell apart.
- Faithfulness is judged against all the passages the model was given, not citation by citation. The judge also sees the reference answer.
- It is a single run. Answers use temperature 0.1 and there are no confidence intervals. With 30 questions, one question moves a rate by 3.3 points.
