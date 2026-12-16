#!/usr/bin/env python3
"""Deterministic OpenAI-compatible stub for offline testing of agent plumbing (no GPU needed).

Behaviour for /v1/chat/completions:
- If tools are offered, call the first offered tool that has not been called yet in this
  conversation (arguments are synthesized from the schema), except `finish`, which is
  called only once all other tools were used.
- Otherwise return a short text answer (valid JSON if response_format=json_object).
Use: python mock_openai.py --port 8000 ; export LLM_BASE_URL=http://localhost:8000/v1
"""
import argparse
import json
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _args_for(schema: dict, last_user: str) -> dict:
    out = {}
    for k, spec in schema.get("properties", {}).items():
        if k not in schema.get("required", []):
            continue
        if spec.get("type") == "integer":
            out[k] = 3
        elif k == "code":
            out[k] = "print(4 * 3 * (250 + 75))"
        else:
            out[k] = (last_user or "travel policy")[:200]
    return out


def respond(body: dict) -> dict:
    msgs = body.get("messages", [])
    tools = body.get("tools") or []
    used = {tc["function"]["name"] for m in msgs if m.get("role") == "assistant"
            for tc in (m.get("tool_calls") or [])}
    last_user = next((m.get("content") or "" for m in reversed(msgs) if m.get("role") == "user"), "")
    message: dict = {"role": "assistant", "content": None}
    names = [t["function"]["name"] for t in tools]
    pending = [n for n in names if n not in used and n != "finish"]
    choice = pending[0] if pending else ("finish" if "finish" in names and "finish" not in used else None)
    if choice:
        schema = next(t["function"]["parameters"] for t in tools if t["function"]["name"] == choice)
        args = _args_for(schema, last_user)
        if choice == "finish":
            last_tool = next((m.get("content") or "" for m in reversed(msgs) if m.get("role") == "tool"), "")
            args = {"answer": "Final answer (mock): " + last_tool[:300]}
        message["tool_calls"] = [{"id": "call_" + uuid.uuid4().hex[:8], "type": "function",
                                  "function": {"name": choice, "arguments": json.dumps(args)}}]
        finish = "tool_calls"
    else:
        if (body.get("response_format") or {}).get("type") == "json_object":
            message["content"] = json.dumps({"mock": True, "summary": last_user[:80]})
        else:
            message["content"] = f"Mock answer based on: {last_user[:160]}"
        finish = "stop"
    return {"id": "chatcmpl-" + uuid.uuid4().hex, "object": "chat.completion", "created": int(time.time()),
            "model": body.get("model", "mock"),
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20}}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code: int, obj: dict):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.rstrip("/").endswith("/models"):
            return self._send(200, {"object": "list", "data": [{"id": "mock", "object": "model"}]})
        self._send(200, {"status": "ok"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if self.path.endswith("/chat/completions"):
            return self._send(200, respond(body))
        self._send(404, {"error": "not found"})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    print(f"mock OpenAI server on :{a.port}")
    ThreadingHTTPServer(("0.0.0.0", a.port), H).serve_forever()
