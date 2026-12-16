import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
FIXTURES = Path(__file__).parent / "fixtures"
os.environ.setdefault("APP_DOCS_DIR", str(FIXTURES))
os.environ.setdefault("APP_LLM_MAX_RETRIES", "0")
