from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All runtime config comes from env vars (ConfigMap/Secret in OpenShift)."""

    model_config = SettingsConfigDict(env_prefix="APP_", env_file=".env", extra="ignore")

    # LLM (OpenAI-compatible: vLLM directly, the AI Gateway, or the NeMo Guardrails server)
    llm_base_url: str = "http://localhost:8001/v1"
    llm_api_key: str = "not-needed"
    llm_model: str = "granite-3-1-8b-instruct"
    llm_timeout_s: float = 60.0
    llm_max_tokens: int = 512
    llm_temperature: float = 0.1
    llm_max_retries: int = 2
    # Extra headers on every LLM call, e.g. {"x-gateway-inference-objective": "interactive"} so
    # llm-d flow control (UC9) puts user traffic in the high-priority band. JSON object.
    llm_extra_headers: dict[str, str] = Field(default_factory=dict)

    # Embeddings (OpenAI-compatible /v1/embeddings). Only used by the pgvector retriever.
    embed_base_url: str = "http://localhost:8001/v1"
    embed_api_key: str = "not-needed"
    embed_model: str = "granite-embedding-125m-english"

    # Retrieval
    retriever: Literal["local", "pgvector"] = "local"
    docs_dir: str = "data/policies"
    pg_dsn: str = ""
    top_k: int = 4
    min_score: float = 0.0
    chunk_size: int = 800
    chunk_overlap: int = 120

    # Guardrails: "local" = built-in rails only; "nemo" = also route generation through
    # the NeMo Guardrails server (labs/day09-guardrails-eval/uc29-nemo-guardrails).
    guardrails_mode: Literal["local", "nemo"] = "local"
    guardrails_url: str = ""
    guardrails_config_id: str = "rhoai-labs"
    # TrustyAI-operator NemoGuardrails sits behind kube-rbac-proxy (HTTPS :443): send a
    # projected SA token and trust the OpenShift service CA. Empty = plain HTTP fallback.
    # Send retrieved chunks to NeMo as a role "context" message (feeds its fact-check rail). Turn off
    # for NeMo configs with `passthrough: true`, which reject that role ("Unknown role: context").
    guardrails_fact_check: bool = True
    guardrails_token_file: str = ""
    guardrails_ca_file: str = ""
    max_question_chars: int = 2000

    # Optional UC22 supervisor agent for multi-step questions; empty disables the agent route.
    agent_url: str = ""
    agent_timeout_s: float = 120.0

    # Security
    api_keys: str = Field(default="", description="Comma-separated sha256 hex digests of accepted API keys; empty disables app-level auth (gateway still enforces)")
    cors_origins: str = ""

    # Circuit breaker for the LLM backend
    breaker_failures: int = 5
    breaker_reset_s: float = 30.0

    # Observability
    service_name: str = "policy-assistant"
    otel_endpoint: str = Field(default="", description="OTLP/HTTP endpoint, e.g. http://otel-collector:4318")
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
