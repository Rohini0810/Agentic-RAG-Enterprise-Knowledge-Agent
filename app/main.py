"""FastAPI application for the Agentic RAG system."""

import asyncio
import hmac
import logging
import time

from contextlib import asynccontextmanager

from fastapi import (
    FastAPI,
    Request,
    Header,
    HTTPException,
)

from app.schemas import (
    QuestionRequest,
    QuestionResponse,
    EvaluationResponse,
)

from app.rag_pipeline import ask_question

from app.observability import (
    generate_request_id,
    log_event,
)

from app.ingestion import ingest_documents
from app.document_watcher import start_document_watcher

from app.config import (
    ENABLE_EVALUATION_ENDPOINT,
    EVALUATION_API_KEY,
)


logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage document watcher startup and graceful shutdown."""

    lifecycle_id = generate_request_id()

    observer = None
    handler = None

    log_event(
        event="application_startup",
        request_id=lifecycle_id,
        message="Starting Agentic RAG API",
    )

    try:
        # Start document watcher.
        observer, handler = start_document_watcher()

        app.state.document_observer = observer
        app.state.document_handler = handler

        # Synchronize existing documents.
        log_event(
            event="initial_document_sync_started",
            request_id=lifecycle_id,
        )

        result = await asyncio.to_thread(ingest_documents)

        log_event(
            event="initial_document_sync_completed",
            request_id=lifecycle_id,
            result=result,
        )

        log_event(
            event="application_started",
            request_id=lifecycle_id,
            message="Agentic RAG API is ready",
        )

        yield

    except Exception:
        logger.exception("Application lifecycle failed")

        log_event(
            event="application_lifecycle_failed",
            request_id=lifecycle_id,
            level="exception",
        )

        raise

    finally:
        log_event(
            event="application_shutdown_started",
            request_id=lifecycle_id,
        )

        if observer is not None:
            observer.stop()
            await asyncio.to_thread(observer.join)

        if handler is not None:
            await asyncio.to_thread(handler.shutdown)

        log_event(
            event="application_shutdown_completed",
            request_id=lifecycle_id,
            message="Document watcher stopped gracefully",
        )


app = FastAPI(
    title="Agentic RAG API",
    description="Enterprise Knowledge Assistant",
    version="1.0.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def observability_middleware(request: Request, call_next):
    """Attach a correlation ID and record request duration."""

    request_id = generate_request_id()
    request.state.request_id = request_id

    start_time = time.perf_counter()

    log_event(
        event="api_request_started",
        request_id=request_id,
        method=request.method,
        path=request.url.path,
    )

    try:
        response = await call_next(request)

        duration_ms = round(
            (time.perf_counter() - start_time) * 1000,
            2,
        )

        response.headers["X-Request-ID"] = request_id

        log_event(
            event="api_request_completed",
            request_id=request_id,
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_ms=duration_ms,
        )

        return response

    except Exception:
        duration_ms = round(
            (time.perf_counter() - start_time) * 1000,
            2,
        )

        log_event(
            event="api_request_failed",
            request_id=request_id,
            level="exception",
            method=request.method,
            path=request.url.path,
            duration_ms=duration_ms,
        )

        raise


@app.get("/health")
def health_check():
    """Check whether the API responds."""

    return {
        "status": "healthy",
        "application": "Agentic RAG",
    }


@app.post("/ask", response_model=QuestionResponse)
def ask(
    request: QuestionRequest,
    http_request: Request,
):
    """Normal user-facing question endpoint."""

    request_id = http_request.state.request_id

    result = ask_question(
        request.question,
        request_id=request_id,
    )

    return QuestionResponse(
        answer=result["answer"],
        sources=result["sources"],
    )


@app.post("/evaluate", response_model=EvaluationResponse)
def evaluate_question(
    request: QuestionRequest,
    http_request: Request,
    x_evaluation_key: str = Header(
        default="",
        alias="X-Evaluation-Key",
    ),
):
    """Return the generated answer and its retrieved evidence."""

    # Check whether evaluation access is enabled.
    if not ENABLE_EVALUATION_ENDPOINT:
        raise HTTPException(
            status_code=404,
            detail="Evaluation endpoint is disabled.",
        )

    # Ensure a secret has actually been configured.
    if not EVALUATION_API_KEY:
        raise HTTPException(
            status_code=503,
            detail="Evaluation API key is not configured.",
        )

    # Authenticate the evaluation caller.
    if not hmac.compare_digest(
        x_evaluation_key,
        EVALUATION_API_KEY,
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid evaluation API key.",
        )

    # Execute the same RAG pipeline, requesting detailed evidence.
    return ask_question(
        request.question,
        request_id=http_request.state.request_id,
        include_retrieval_details=True,
    )