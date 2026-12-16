import os
from dataclasses import dataclass, field
from pathlib import Path


def _default_kb() -> str:
    # Repo layout: <root>/labs/day07-agents/uc22-supervisor/supervisor/config.py -> <root>/data/policies
    here = Path(__file__).resolve()
    for parent in here.parents:
        cand = parent / "data" / "policies"
        if cand.is_dir():
            return str(cand)
    return "/opt/app/data/policies"


@dataclass(frozen=True)
class Settings:
    llm_base_url: str = field(default_factory=lambda: os.getenv("LLM_BASE_URL", "http://localhost:8000/v1"))
    llm_api_key: str = field(default_factory=lambda: os.getenv("LLM_API_KEY", "not-needed"))
    llm_model: str = field(default_factory=lambda: os.getenv("LLM_MODEL", "granite-3-1-8b-instruct"))
    llm_timeout_s: float = field(default_factory=lambda: float(os.getenv("LLM_TIMEOUT_S", "120")))
    temperature: float = field(default_factory=lambda: float(os.getenv("LLM_TEMPERATURE", "0.1")))
    max_supervisor_steps: int = field(default_factory=lambda: int(os.getenv("MAX_SUPERVISOR_STEPS", "6")))
    max_worker_tool_rounds: int = field(default_factory=lambda: int(os.getenv("MAX_WORKER_TOOL_ROUNDS", "4")))
    knowledge_dir: str = field(default_factory=lambda: os.getenv("KNOWLEDGE_DIR", _default_kb()))
    code_timeout_s: int = field(default_factory=lambda: int(os.getenv("CODE_TIMEOUT_S", "10")))
    # Optional UC26 policy file; when set every tool call is checked against it.
    agent_policy_file: str = field(default_factory=lambda: os.getenv("AGENT_POLICY_FILE", ""))


settings = Settings()
