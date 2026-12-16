"""FastAPI entrypoint."""
from __future__ import annotations

import hashlib
import hmac
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field

from . import __version__
from .config import Settings, get_settings
from .llm import ChatClient, CircuitBreaker, LLMUnavailable
from .observability import FEEDBACK, LATENCY, REQUESTS, setup_logging, setup_tracing
from .pipeline import AskPipeline
from .retrieval import BM25Retriever, Embedder, PgVectorRetriever, load_corpus

log = logging.getLogger("app")


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=8000)


class FeedbackRequest(BaseModel):
    """UC18 feedback schema: feeds the self-improving retrieval loop (ZenML)."""
    request_id: str = Field(..., max_length=64)
    query: str = Field(..., max_length=8000)
    retrieved_docs: list[str] = Field(default_factory=list, max_length=20)
    clicked_doc: str | None = Field(default=None, max_length=256)
    rating: int = Field(..., ge=-1, le=1, description="-1 bad, 0 neutral, 1 good")


class AskResponse(BaseModel):
    request_id: str
    answer: str
    route: str
    citations: list[dict]
    guardrails: dict
    usage: dict
    latency_ms: int
    trace_id: str


def build_pipeline(s: Settings) -> AskPipeline:
    if s.retriever == "pgvector":
        retriever = PgVectorRetriever(s.pg_dsn, Embedder(s.embed_base_url, s.embed_api_key, s.embed_model))
    else:
        retriever = BM25Retriever(load_corpus(s.docs_dir, s.chunk_size, s.chunk_overlap))
    if s.guardrails_mode == "nemo":
        # NeMo Guardrails server is OpenAI-compatible; it wraps the model with its rails.
        llm = ChatClient(s.guardrails_url, s.llm_api_key, s.llm_model, s.llm_timeout_s, s.llm_max_retries,
                         CircuitBreaker(s.breaker_failures, s.breaker_reset_s),
                         # NeMo 0.2x selects the config via guardrails.config_id; older servers read
                         # the top-level config_id. Send both.
                         extra_body={"config_id": s.guardrails_config_id,
                                     "guardrails": {"config_id": s.guardrails_config_id}},
                         token_file=s.guardrails_token_file, ca_file=s.guardrails_ca_file,
                         extra_headers=s.llm_extra_headers,
                         # NeMo's /v1/models needs MAIN_MODEL_BASE_URL (502 otherwise); probe the configs list.
                         ready_path="/rails/configs")
    else:
        llm = ChatClient(s.llm_base_url, s.llm_api_key, s.llm_model, s.llm_timeout_s, s.llm_max_retries,
                         CircuitBreaker(s.breaker_failures, s.breaker_reset_s), extra_headers=s.llm_extra_headers)
    return AskPipeline(s, retriever, llm, nemo_context=s.guardrails_mode == "nemo" and s.guardrails_fact_check)


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    p = build_pipeline(s)
    if isinstance(p.retriever, PgVectorRetriever):
        await p.retriever.open()
    app.state.pipeline = p
    log.info("started", extra={"audit": {"event": "startup", "retriever": s.retriever,
                                         "guardrails": s.guardrails_mode, "model": s.llm_model}})
    yield
    await p.llm.client.aclose()


settings = get_settings()
setup_logging(settings.log_level)
app = FastAPI(title="Acme Policy Assistant", version=__version__, lifespan=lifespan,
              docs_url="/docs", redoc_url=None)
setup_tracing(app, settings.service_name, settings.otel_endpoint)
if settings.cors_origins:
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins.split(","),
                       allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type"])

_ACCEPTED = {h.strip().lower() for h in settings.api_keys.split(",") if h.strip()}


def caller(authorization: str | None = Header(default=None),
           x_forwarded_user: str | None = Header(default=None)) -> str:
    """App-level API-key check (the AI Gateway is the primary enforcement point)."""
    if not _ACCEPTED:
        return x_forwarded_user or "anonymous"
    token = (authorization or "").removeprefix("Bearer ").strip()
    digest = hashlib.sha256(token.encode()).hexdigest()
    if not token or not any(hmac.compare_digest(digest, h) for h in _ACCEPTED):
        raise HTTPException(status_code=401, detail="invalid or missing API key")
    return x_forwarded_user or f"key:{digest[:8]}"


@app.post("/v1/ask", response_model=AskResponse)
async def ask(req: AskRequest, request: Request, actor: str = Depends(caller)):
    p: AskPipeline = request.app.state.pipeline
    with LATENCY.labels("ask").time():
        try:
            ans = await p.ask(req.question, actor)
        except LLMUnavailable:
            REQUESTS.labels("ask", "llm_unavailable").inc()
            raise HTTPException(status_code=503, detail="model backend unavailable", headers={"Retry-After": "10"})
    REQUESTS.labels("ask", ans.route).inc()
    return AskResponse(**ans.__dict__)


_feedback_log = logging.getLogger("feedback")


@app.post("/v1/feedback", status_code=202)
async def feedback(fb: FeedbackRequest, actor: str = Depends(caller)):
    # One JSON line per event (logger=feedback); ship with ClusterLogForwarder/Loki and export
    # to the UC18 pipeline input (registered as `rag-feedback-log` in the UC20 Data Registry).
    FEEDBACK.labels(str(fb.rating)).inc()
    _feedback_log.info("feedback", extra={"audit": {"ts": time.time(), "actor": actor, **fb.model_dump()}})
    return {"accepted": True}


@app.get("/healthz")
async def healthz():
    return {"status": "ok", "version": __version__}


@app.get("/readyz")
async def readyz(request: Request):
    p: AskPipeline = request.app.state.pipeline
    # Run concurrently and bounded so the probe (timeout 6 s) never times out on a slow backend.
    import asyncio
    async def bounded(coro):
        try:
            return await asyncio.wait_for(coro, timeout=4)
        except Exception:  # noqa: BLE001 - any failure means not ready
            return False
    retr, llm = await asyncio.gather(bounded(p.retriever.ready()), bounded(p.llm.ready()))
    checks = {"retriever": retr, "llm": llm and not p.llm.breaker.open}
    return JSONResponse({"ready": all(checks.values()), "checks": checks}, status_code=200 if all(checks.values()) else 503)


@app.get("/metrics")
async def metrics():
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)


_UI = Path(__file__).parent / "static" / "index.html"


@app.get("/", include_in_schema=False)
async def ui():
    return FileResponse(_UI)
