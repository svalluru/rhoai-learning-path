"""Sub-agent ReAct loop shared by research / code / summarizer agents."""
import time
import uuid

from .config import settings
from .llm import chat, parse_tool_args
from .tools import AGENT_TOOLS, TOOLS, invoke_tool
from .tracing import span

SYSTEM_PROMPTS = {
    "research": (
        "You are the RESEARCH agent. Find facts in the internal policy knowledge base using your tools. "
        "Always search before answering, cite document names in [brackets], and say clearly when the "
        "knowledge base does not contain the answer. Never invent policy text."),
    "code": (
        "You are the CODE agent. Solve calculations and data tasks by writing and running short Python "
        "with the run_python tool (print results). Report the final numbers and the code you used."),
    "summarizer": (
        "You are the SUMMARIZER agent. Combine the findings you are given into a clear, well-structured "
        "answer for a business user. Keep citations from the findings. Use count_words if a length "
        "limit is given. Do not add facts that are not in the findings."),
}


def assistant_dict(msg, only_first_call: bool = False) -> dict:
    calls = list(msg.tool_calls or [])
    if only_first_call:
        calls = calls[:1]
    d = {"role": "assistant", "content": msg.content or ""}
    if calls:
        d["tool_calls"] = [{"id": tc.id or f"call_{uuid.uuid4().hex[:8]}", "type": "function",
                            "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"}}
                           for tc in calls]
    return d


def run_worker(agent: str, instruction: str, context: str = "") -> dict:
    tool_names = AGENT_TOOLS[agent]
    tools = [TOOLS[n][0] for n in tool_names]
    messages = [{"role": "system", "content": SYSTEM_PROMPTS[agent]},
                {"role": "user", "content": instruction + (f"\n\nFindings so far:\n{context}" if context else "")}]
    trace_calls: list[dict] = []
    t0 = time.perf_counter()
    with span(f"agent.{agent}", **{"agent.name": agent, "agent.instruction": instruction[:500]}) as s:
        output = ""
        for _ in range(settings.max_worker_tool_rounds):
            msg = chat(messages, tools=tools, agent=agent)
            if not msg.tool_calls:
                output = msg.content or ""
                break
            ad = assistant_dict(msg)
            messages.append(ad)
            for tc in ad["tool_calls"]:
                name = tc["function"]["name"]
                if name not in tool_names:
                    result = f"error: unknown tool '{name}'. Available: {tool_names}"
                else:
                    args, err = parse_tool_args(tc["function"]["arguments"], TOOLS[name][0]["function"]["parameters"])
                    result = f"error: {err}. Fix the arguments and retry." if err else invoke_tool(agent, name, args)
                trace_calls.append({"tool": name, "arguments": tc["function"]["arguments"][:500],
                                    "result_preview": result[:300]})
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": result})
        else:
            messages.append({"role": "user", "content": "Tool budget exhausted. Give your final answer now."})
            output = chat(messages, agent=agent).content or ""
        latency = int((time.perf_counter() - t0) * 1000)
        s.set_attribute("agent.tool_calls", len(trace_calls))
        s.set_attribute("agent.latency_ms", latency)
    return {"agent": agent, "instruction": instruction, "output": output,
            "tool_calls": trace_calls, "latency_ms": latency}
