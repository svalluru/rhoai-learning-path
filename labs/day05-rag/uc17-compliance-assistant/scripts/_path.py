"""Puts labs/day05-rag/lib on sys.path so scripts can `import ragkit`."""
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))
UC_DIR = Path(__file__).resolve().parents[1]
