#!/usr/bin/env python3
"""UC30: run the tool-call policy against data/tool_call_cases.json (offline, no cluster needed)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

UC = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(UC / "config-tools"))
from tool_policy import ToolPolicy  # noqa: E402


def main() -> int:
    cases = json.loads((UC / "data" / "tool_call_cases.json").read_text())
    pol = ToolPolicy()
    fails = 0
    for c in cases["tool_calls"]:
        v = pol.check_call(c["call"]["name"], c["call"]["arguments"])
        ok = v.allowed == c["expect_allowed"] and (not v.allowed or v.requires_approval == c.get("expect_approval", False))
        fails += not ok
        print(f"{'PASS' if ok else 'FAIL'}  call   {c['name']:26s} allowed={v.allowed} "
              f"approval={v.requires_approval} {'; '.join(v.reasons)[:80]}")
    for c in cases["tool_results"]:
        v = pol.check_result(c["text"])
        ok = v.allowed == c["expect_clean"]
        fails += not ok
        print(f"{'PASS' if ok else 'FAIL'}  result {c['name']:26s} clean={v.allowed}")
    print(f"\n{'all passed' if not fails else f'{fails} failed'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
