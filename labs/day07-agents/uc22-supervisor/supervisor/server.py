"""HTTP API for the supervisor.

POST /v1/tasks   {"task": "...", "task_id": "optional"}
  -> {"task_id", "task", "answer", "steps": [{"agent","instruction","output","tool_calls","latency_ms"}],
      "supervisor_turns", "routing_errors", "latency_ms", "model"}
GET  /healthz /readyz /metrics
"""
import logging
import os
import time

from fastapi import FastAPI, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field

from . import __version__
from .config import settings
from .graph import run_task
from .tools import kb
from .tracing import setup_tracing

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format='{"ts":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}')
log = logging.getLogger("supervisor")
setup_tracing()

app = FastAPI(title="agent-supervisor", version=__version__)
TASKS = Counter("supervisor_tasks_total", "Tasks processed", ["status"])
LAT = Histogram("supervisor_task_seconds", "End-to-end task latency",
                buckets=(1, 2, 5, 10, 20, 40, 80, 160, 320))
STEPS = Counter("supervisor_agent_steps_total", "Sub-agent invocations", ["agent"])


class TaskIn(BaseModel):
    task: str = Field(min_length=3, max_length=4000)
    task_id: str | None = Field(default=None, max_length=64)


@app.post("/v1/tasks")
def create_task(body: TaskIn, request: Request):
    t0 = time.perf_counter()
    try:
        result = run_task(body.task, body.task_id or request.headers.get("x-request-id"))
    except Exception as e:  # surface upstream LLM failures as 502
        TASKS.labels("error").inc()
        log.exception("task failed")
        raise HTTPException(status_code=502, detail=f"agent pipeline failed: {type(e).__name__}: {e}")
    LAT.observe(time.perf_counter() - t0)
    TASKS.labels("ok").inc()
    for s in result["steps"]:
        STEPS.labels(s["agent"]).inc()
    log.info("task %s done in %sms steps=%s", result["task_id"], result["latency_ms"], len(result["steps"]))
    return result


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/readyz")
def readyz():
    return {"status": "ready", "model": settings.llm_model, "kb_documents": len(kb().docs)}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
