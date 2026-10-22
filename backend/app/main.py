import json
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from . import store
from .config import settings
from .embed import embed_texts
from .generate import stream_answer
from .ingest import chunk_pdf
from .retrieve import retrieve

EVAL_RESULTS = Path(__file__).resolve().parent.parent / "eval" / "results.json"

limiter = Limiter(key_func=get_remote_address)


@asynccontextmanager
async def lifespan(app: FastAPI):
    store.init_schema()
    yield


app = FastAPI(title="DocuChat API", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.allowed_origins.split(",")],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    doc_ids: list[str] = Field(min_length=1)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/docs-list")
def docs_list():
    return store.list_documents()


@app.post("/upload")
@limiter.limit("5/hour")
async def upload(request: Request, file: UploadFile = File(...)):
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF files are supported")
    data = await file.read()
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"File larger than {settings.max_upload_mb} MB")
    try:
        chunks = chunk_pdf(data, settings.chunk_chars, settings.chunk_overlap)
    except Exception:
        raise HTTPException(400, "Could not read this PDF")
    if not chunks:
        raise HTTPException(400, "No extractable text found (scanned PDFs are not supported)")
    embeddings = embed_texts([c.text for c in chunks])
    doc_id = uuid.uuid4().hex[:12]
    store.add_document(
        doc_id, file.filename, [(c.page, c.text, e) for c, e in zip(chunks, embeddings)]
    )
    return {"id": doc_id, "name": file.filename, "chunks": len(chunks)}


@app.post("/chat")
@limiter.limit("20/hour")
def chat(request: Request, body: ChatRequest):
    sources = retrieve(body.question, body.doc_ids)

    def events():
        yield _sse("sources", [
            {"n": i, "doc_name": s["doc_name"], "page": s["page"], "text": s["text"]}
            for i, s in enumerate(sources, start=1)
        ])
        if not sources:
            yield _sse("token", "I could not find anything relevant in the selected documents.")
        else:
            for token in stream_answer(body.question, sources):
                yield _sse("token", token)
        yield _sse("done", "")

    return StreamingResponse(events(), media_type="text/event-stream")


@app.get("/eval")
def eval_results():
    if not EVAL_RESULTS.exists():
        raise HTTPException(404, "No eval results yet")
    return json.loads(EVAL_RESULTS.read_text(encoding="utf-8"))


def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"
