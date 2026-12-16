import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[3] / "day05-rag" / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))
UC_DIR = Path(__file__).resolve().parents[1]
RESULTS = UC_DIR / "results"
RESULTS.mkdir(exist_ok=True)
