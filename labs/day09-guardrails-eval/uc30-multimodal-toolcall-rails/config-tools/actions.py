"""NeMo actions wrapping tool_policy.py. Loaded automatically from the config directory."""
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Optional

from nemoguardrails.actions import action

sys.path.insert(0, str(Path(__file__).parent))
from tool_policy import ToolPolicy  # noqa: E402

log = logging.getLogger("tool-rails")
_policy = ToolPolicy()


@action(name="validate_tool_calls")
async def validate_tool_calls(context: Optional[dict] = None) -> bool:
    calls = (context or {}).get("tool_calls") or []
    for c in calls:
        fn = c.get("function", c)
        v = _policy.check_call(fn.get("name", ""), fn.get("arguments", {}))
        if not v.allowed or v.requires_approval:
            log.warning("blocked tool call %s: %s", fn.get("name"), v.reasons or ["requires approval"])
            return False
    return True


@action(name="scan_tool_result")
async def scan_tool_result(context: Optional[dict] = None) -> bool:
    msg = (context or {}).get("user_message")
    text = msg if isinstance(msg, str) else str(msg or "")
    # Only scan messages the agent marks as tool output.
    if not text.startswith("[tool_result]"):
        return True
    v = _policy.check_result(text)
    if not v.allowed:
        log.warning("blocked tool result: %s", v.reasons)
    return v.allowed
