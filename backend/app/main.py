import json
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, field_validator
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from . import conversations, jobs, store
from .auth import AuthUser, current_user
from .config import settings
from .generate import ModelsUnavailable, stream_answer
from .ingest import PdfRejected, inspect_pdf
from .quotas import documents_message, limits_for, questions_message
from .retrieve import retrieve
from .storage import StorageError, document_key, get_storage
from .worker import IngestWorker

log = logging.getLogger(__name__)

BUSY_MESSAGE = "The answer service is busy right now. Please try again in a few minutes."
STOPPED_MESSAGE = "The answer stopped unexpectedly. Please try again."

EVAL_RESULTS = Path(__file__).resolve().parent.parent / "eval" / "results.json"


def rate_limit_key(request: Request) -> str:
    # current_user stores the caller's id; unauthenticated routes fall back to the client address
    return getattr(request.state, "user_id", None) or get_remote_address(request)


limiter = Limiter(key_func=rate_limit_key)


@asynccontextmanager
async def lifespan(app: FastAPI):
    store.init_schema()
    worker = None
    storage = get_storage()
    if settings.worker_enabled and storage is not None:
        worker = IngestWorker(storage, settings.worker_poll_seconds)
        worker.start()
    try:
        yield
    finally:
        if worker is not None:
            worker.stop()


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


class RenameRequest(BaseModel):
    title: str

    @field_validator("title")
    @classmethod
    def trimmed_title(cls, value: str) -> str:
        value = value.strip()
        if not 1 <= len(value) <= 80:
            raise ValueError("Title must be 1 to 80 characters")
        return value


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/docs-list")
def docs_list(user: AuthUser = Depends(current_user)):
    return store.list_documents(user.id)


async def read_limited(file: UploadFile, max_bytes: int, chunk_size: int = 1024 * 1024) -> bytes:
    """Read the upload, giving up as soon as it exceeds max_bytes."""
    buf = bytearray()
    while True:
        chunk = await file.read(chunk_size)
        if not chunk:
            return bytes(buf)
        buf += chunk
        if len(buf) > max_bytes:
            raise HTTPException(413, f"File larger than {settings.max_upload_mb} MB")


@app.post("/upload", status_code=202)
@limiter.limit("10/hour")
async def upload(request: Request, file: UploadFile = File(...),
                 user: AuthUser = Depends(current_user)):
    max_documents = limits_for(user).max_documents
    if store.count_owned_documents(user.id) >= max_documents:
        return _quota_error("quota_documents", documents_message(user, max_documents), max_documents)
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF files are supported")
    data = await read_limited(file, settings.max_upload_mb * 1024 * 1024)
    if not data.startswith(b"%PDF-"):
        raise HTTPException(400, "This file is not a PDF.")
    try:
        page_count = inspect_pdf(data, settings.max_pdf_pages)
    except PdfRejected as e:
        raise HTTPException(400, str(e))
    storage = get_storage()
    if storage is None:
        raise HTTPException(503, "File storage is not configured.")
    doc_id = uuid.uuid4().hex[:12]
    key = document_key(user.id, doc_id)
    try:
        storage.put(key, data, "application/pdf")
    except StorageError as e:
        # the message can carry the storage endpoint: log the class only
        log.error("storage put failed: %s", type(e).__name__)
        raise HTTPException(503, "File storage is unavailable.")
    try:
        jobs.create_queued_document(doc_id, file.filename, user.id, key, page_count)
    except Exception:
        try:
            storage.delete(key)
        except StorageError as e:
            log.warning("storage cleanup failed: %s", type(e).__name__)
        raise
    return {"id": doc_id, "name": file.filename, "status": "queued"}


PROCESSING_MESSAGE = "This document is still being processed. Try again in a moment."


@app.delete("/documents/{doc_id}", status_code=204)
@limiter.limit("30/hour")
def delete_document(request: Request, doc_id: str, user: AuthUser = Depends(current_user)):
    doc = store.get_visible_document(user.id, doc_id)
    if doc is None:
        # another user's document looks exactly like a missing one
        raise HTTPException(404, "Document not found")
    if doc["is_sample"]:
        raise HTTPException(403, "Sample documents cannot be removed.")
    if doc["status"] in ("queued", "processing"):
        raise HTTPException(409, PROCESSING_MESSAGE)
    deleted, key = store.delete_owned_document(user.id, doc_id)
    if not deleted:
        # the document changed state between the check and the delete
        raise HTTPException(409, PROCESSING_MESSAGE)
    storage = get_storage()
    if key and storage is not None:
        try:
            storage.delete(key)
        except StorageError as e:
            # the row is gone already; an orphaned object is harmless. Log the class only.
            log.warning("storage delete failed for document %s: %s", doc_id, type(e).__name__)
    return Response(status_code=204)


CONVERSATION_NOT_FOUND = "Conversation not found"


@app.get("/conversations")
@limiter.limit("120/hour")
def list_my_conversations(request: Request, user: AuthUser = Depends(current_user)):
    return conversations.list_conversations(user.id)


@app.get("/conversations/{conversation_id}")
@limiter.limit("120/hour")
def get_my_conversation(request: Request, conversation_id: str,
                        user: AuthUser = Depends(current_user)):
    conversation = conversations.get_conversation(user.id, conversation_id)
    if conversation is None:
        # another user's conversation looks exactly like a missing one
        raise HTTPException(404, CONVERSATION_NOT_FOUND)
    return conversation


@app.patch("/conversations/{conversation_id}", status_code=204)
@limiter.limit("60/hour")
def rename_my_conversation(request: Request, conversation_id: str, body: RenameRequest,
                           user: AuthUser = Depends(current_user)):
    if not conversations.rename_conversation(user.id, conversation_id, body.title):
        raise HTTPException(404, CONVERSATION_NOT_FOUND)
    return Response(status_code=204)


@app.delete("/conversations/{conversation_id}", status_code=204)
@limiter.limit("60/hour")
def delete_my_conversation(request: Request, conversation_id: str,
                           user: AuthUser = Depends(current_user)):
    if not conversations.delete_conversation(user.id, conversation_id):
        raise HTTPException(404, CONVERSATION_NOT_FOUND)
    return Response(status_code=204)


@app.post("/chat")
@limiter.limit("10/minute")
def chat(request: Request, body: ChatRequest, user: AuthUser = Depends(current_user)):
    # check access before counting, so a rejected request does not use up the quota
    if store.visible_document_ids(user.id, body.doc_ids) != set(body.doc_ids):
        raise HTTPException(404, "Document not found")
    if any(status != "ready" for status in store.document_statuses(user.id, body.doc_ids).values()):
        raise HTTPException(409, "Some of the selected documents are not ready yet.")
    daily_questions = limits_for(user).daily_questions
    today = datetime.now(timezone.utc).date()
    if store.record_question(user.id, today) > daily_questions:
        return _quota_error(
            "quota_questions", questions_message(user, daily_questions), daily_questions)
    sources = retrieve(body.question, body.doc_ids)
    source_items = [
        {"n": i, "doc_name": s["doc_name"], "page": s["page"], "text": s["text"]}
        for i, s in enumerate(sources, start=1)
    ]

    if not sources:
        def no_sources():
            yield _sse("sources", source_items)
            yield _sse("token", "I could not find anything relevant in the selected documents.")
            yield _sse("done", "")

        return StreamingResponse(no_sources(), media_type="text/event-stream")

    try:
        choice, tokens = stream_answer(body.question, sources)
    except ModelsUnavailable:
        # nothing was answered, so the question does not count against today's quota
        store.refund_question(user.id, today)
        raise HTTPException(503, BUSY_MESSAGE)
    except Exception:
        # a server-side fault (e.g. a bad API key) must not use up the user's quota
        store.refund_question(user.id, today)
        raise

    def events():
        try:
            yield _sse("sources", source_items)
            yield _sse("model", {"name": choice.name, "fallback": choice.is_fallback})
            try:
                for token in tokens:
                    yield _sse("token", token)
            except Exception as e:
                # the message can carry request details: log the class only
                log.error("answer stream failed: %s", type(e).__name__)
                yield _sse("error", STOPPED_MESSAGE)
            yield _sse("done", "")
        finally:
            close = getattr(tokens, "close", None)
            if close is not None:
                close()

    return StreamingResponse(events(), media_type="text/event-stream")


@app.get("/eval")
def eval_results():
    if not EVAL_RESULTS.exists():
        raise HTTPException(404, "No eval results yet")
    return json.loads(EVAL_RESULTS.read_text(encoding="utf-8"))


def _quota_error(code: str, detail: str, limit: int) -> JSONResponse:
    return JSONResponse(status_code=429, content={"detail": detail, "code": code, "limit": limit})


def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"
