"""LangGraph supervisor: the supervisor LLM routes work to sub-agents via tool calls
(transfer_to_*) and ends with finish(answer). Each worker result is fed back to the
supervisor as the tool result of its transfer call."""
import json
import time
import uuid
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from .agents import assistant_dict, run_worker
from .config import settings
from .llm import chat, parse_tool_args
from .tracing import span

SUPERVISOR_PROMPT = """You are the SUPERVISOR of a team of agents. You never answer from your own knowledge.
Team:
- research: searches internal company policy documents and returns cited facts.
- code: writes and runs Python for calculations or data processing.
- summarizer: turns collected findings into the final user-facing answer.
Plan the work, delegate one step at a time with a precise instruction, avoid repeating a step that already
succeeded, and resolve conflicts between findings. When the summarizer has produced a good answer, call
finish with that answer (you may lightly edit it). Delegate to at most one agent per turn."""


def _route_tool(agent: str, desc: str) -> dict:
    return {"type": "function", "function": {
        "name": f"transfer_to_{agent}", "description": desc,
        "parameters": {"type": "object", "properties": {"instruction": {"type": "string"}},
                       "required": ["instruction"]}}}


SUPERVISOR_TOOLS = [
    _route_tool("research", "Delegate a fact-finding step over internal policy documents."),
    _route_tool("code", "Delegate a calculation or data-processing step."),
    _route_tool("summarizer", "Delegate writing the final answer from the findings."),
    {"type": "function", "function": {
        "name": "finish", "description": "Return the final answer to the user and stop.",
        "parameters": {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}}},
]
_SCHEMAS = {t["function"]["name"]: t["function"]["parameters"] for t in SUPERVISOR_TOOLS}


class State(TypedDict, total=False):
    task: str
    messages: list[dict]
    steps: list[dict]
    next: str
    instruction: str
    call_id: str
    answer: str
    turns: int
    errors: int


def _findings(steps: list[dict]) -> str:
    return "\n\n".join(f"## {s['agent']} ({s['instruction'][:120]})\n{s['output']}" for s in steps)


def supervisor_node(state: State) -> State:
    turns = state.get("turns", 0) + 1
    steps = state.get("steps", [])
    messages = list(state["messages"])
    if turns > settings.max_supervisor_steps:
        # Hard stop: guarantee termination even if the model keeps delegating.
        if not any(s["agent"] == "summarizer" for s in steps[-1:]):
            res = run_worker("summarizer", f"Write the final answer to: {state['task']}", _findings(steps))
            steps = steps + [res]
            return {"steps": steps, "next": "finish", "answer": res["output"], "turns": turns}
        return {"next": "finish", "answer": steps[-1]["output"], "turns": turns}

    with span("supervisor.decide", **{"supervisor.turn": turns}) as s:
        msg = chat(messages, tools=SUPERVISOR_TOOLS, agent="supervisor")
        if not msg.tool_calls:
            # Model answered directly; accept only if work was done, else force research.
            if steps:
                return {"next": "finish", "answer": msg.content or steps[-1]["output"], "turns": turns}
            messages.append({"role": "assistant", "content": msg.content or ""})
            messages.append({"role": "user", "content": "Delegate to your team using the transfer tools."})
            return {"messages": messages, "next": "supervisor", "turns": turns,
                    "errors": state.get("errors", 0) + 1}
        ad = assistant_dict(msg, only_first_call=True)
        tc = ad["tool_calls"][0]
        name = tc["function"]["name"]
        s.set_attribute("supervisor.route", name)
        messages.append(ad)
        if name not in _SCHEMAS:
            messages.append({"role": "tool", "tool_call_id": tc["id"], "content": f"error: unknown tool {name}"})
            return {"messages": messages, "next": "supervisor", "turns": turns, "errors": state.get("errors", 0) + 1}
        args, err = parse_tool_args(tc["function"]["arguments"], _SCHEMAS[name])
        if err:
            messages.append({"role": "tool", "tool_call_id": tc["id"], "content": f"error: {err}"})
            return {"messages": messages, "next": "supervisor", "turns": turns, "errors": state.get("errors", 0) + 1}
        if name == "finish":
            return {"messages": messages, "next": "finish", "answer": args["answer"], "turns": turns}
        return {"messages": messages, "next": name.removeprefix("transfer_to_"),
                "instruction": args["instruction"], "call_id": tc["id"], "turns": turns}


def _worker(agent: str):
    def node(state: State) -> State:
        res = run_worker(agent, state["instruction"], _findings(state.get("steps", [])))
        messages = list(state["messages"])
        messages.append({"role": "tool", "tool_call_id": state["call_id"],
                         "content": f"[{agent} result]\n{res['output'][:6000]}"})
        return {"messages": messages, "steps": state.get("steps", []) + [res]}
    return node


def build_graph():
    g = StateGraph(State)
    g.add_node("supervisor", supervisor_node)
    for a in ("research", "code", "summarizer"):
        g.add_node(a, _worker(a))
        g.add_edge(a, "supervisor")
    g.set_entry_point("supervisor")
    g.add_conditional_edges("supervisor", lambda s: s["next"],
                            {"research": "research", "code": "code", "summarizer": "summarizer",
                             "supervisor": "supervisor", "finish": END})
    return g.compile()


_graph = None


def run_task(task: str, task_id: str | None = None) -> dict[str, Any]:
    global _graph
    if _graph is None:
        _graph = build_graph()
    task_id = task_id or uuid.uuid4().hex
    t0 = time.perf_counter()
    with span("supervisor.run", **{"task.id": task_id, "task.text": task[:500]}) as s:
        init: State = {"task": task, "steps": [], "turns": 0, "errors": 0,
                       "messages": [{"role": "system", "content": SUPERVISOR_PROMPT},
                                    {"role": "user", "content": task}]}
        final = _graph.invoke(init, {"recursion_limit": 4 * settings.max_supervisor_steps + 10})
        latency = int((time.perf_counter() - t0) * 1000)
        s.set_attribute("task.steps", len(final.get("steps", [])))
        s.set_attribute("task.latency_ms", latency)
    return {"task_id": task_id, "task": task, "answer": final.get("answer", ""),
            "steps": final.get("steps", []), "supervisor_turns": final.get("turns", 0),
            "routing_errors": final.get("errors", 0), "latency_ms": latency, "model": settings.llm_model}


if __name__ == "__main__":  # quick manual run
    import sys
    print(json.dumps(run_task(" ".join(sys.argv[1:]) or "What is the travel meal allowance?"), indent=2))
