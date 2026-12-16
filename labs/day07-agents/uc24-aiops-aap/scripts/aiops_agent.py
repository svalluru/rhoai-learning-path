#!/usr/bin/env python3
"""UC24 AIOps agent: classify infrastructure alerts with an LLM, pick a remediation from a fixed
catalog, and launch the matching Ansible Automation Platform job template.

Dry-run by default (prints the AAP call it would make). Use --execute (or AIOPS_EXECUTE=true) to launch.

  python aiops_agent.py --alerts data/alerts              # classify sample alerts (dry run)
  python aiops_agent.py --alerts data/alerts --execute    # launch AAP jobs (needs AAP_URL/AAP_TOKEN)
  python aiops_agent.py --serve 8080                      # Alertmanager / EDA webhook: POST /v1/alerts

Env: LLM_BASE_URL, LLM_API_KEY, LLM_MODEL, AAP_URL, AAP_TOKEN, AAP_API_PREFIX (/api/controller/v2 for
AAP 2.5+, /api/v2 for 2.4), AAP_VERIFY_TLS, AIOPS_EXECUTE.
"""
import argparse
import json
import os
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import yaml
from openai import OpenAI

HERE = Path(__file__).resolve().parent.parent
CATALOG = yaml.safe_load((HERE / "remediation" / "catalog.yaml").read_text())["categories"]


def _truthy(v: str | None) -> bool:
    return str(v).lower() in ("1", "true", "yes", "on")


# ------------------------------------------------------------------ LLM classification
def classify(alert: dict, llm: OpenAI, model: str) -> dict:
    cats = "\n".join(f"- {k}: {v['description']}" for k, v in CATALOG.items())
    sys_p = ("You are an SRE incident triage agent. Classify the alert into exactly one category below, "
             "judge severity (sev1 = customer-facing outage or security breach, sev2 = degraded/at risk, "
             "sev3 = minor), state the most probable cause from the evidence, and a one-line recommended action.\n"
             f"Categories:\n{cats}\n"
             'Output ONLY JSON: {"category": str, "severity": "sev1|sev2|sev3", "probable_cause": str, '
             '"confidence": 0.0-1.0, "recommended_action": str}')
    user = json.dumps({k: alert.get(k) for k in ("labels", "annotations", "status", "startsAt")})
    raw = llm.chat.completions.create(
        model=model, temperature=0, max_tokens=300, response_format={"type": "json_object"},
        messages=[{"role": "system", "content": sys_p}, {"role": "user", "content": user}],
    ).choices[0].message.content or "{}"
    try:
        out = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
    except json.JSONDecodeError:
        out = {}
    if out.get("category") not in CATALOG:  # never trust an unknown category
        out["category_raw"] = out.get("category")
        out["category"] = "unknown"
    try:
        out["confidence"] = float(out.get("confidence", 0))
    except (TypeError, ValueError):
        out["confidence"] = 0.0
    return out


# ------------------------------------------------------------------ policy / decision
def decide(alert: dict, cls: dict, min_confidence: float) -> dict:
    entry = CATALOG[cls["category"]]
    labels = alert.get("labels", {})
    extra_vars = {var: labels[lbl] for var, lbl in entry["extra_vars_from_labels"].items() if lbl in labels}
    extra_vars.update(alert_name=labels.get("alertname"), triage_cause=cls.get("probable_cause"),
                      triage_severity=cls.get("severity"))
    reasons = []
    if cls["category"] == "unknown":
        # Unknown -> read-only diagnostics, always safe to run regardless of confidence.
        reasons.append("unknown category: read-only diagnostics")
        action = "launch"
    else:
        if entry["requires_approval"]:
            reasons.append(f"category risk={entry['risk']} requires human approval")
        if cls["confidence"] < min_confidence:
            reasons.append(f"confidence {cls['confidence']:.2f} < {min_confidence}")
        action = "await_approval" if reasons else "launch"
    return {"job_template": entry["job_template"], "extra_vars": extra_vars, "risk": entry["risk"],
            "action": action, "reasons": reasons}


# ------------------------------------------------------------------ AAP client
class AAP:
    def __init__(self):
        self.url = os.getenv("AAP_URL", "").rstrip("/")
        self.prefix = os.getenv("AAP_API_PREFIX", "/api/controller/v2")
        self.http = httpx.Client(headers={"Authorization": f"Bearer {os.getenv('AAP_TOKEN', '')}"},
                                 verify=_truthy(os.getenv("AAP_VERIFY_TLS", "true")), timeout=30)

    def template_id(self, name: str) -> int:
        r = self.http.get(f"{self.url}{self.prefix}/job_templates/", params={"name": name})
        r.raise_for_status()
        res = r.json().get("results", [])
        if not res:
            raise RuntimeError(f"AAP job template not found: {name!r}")
        return res[0]["id"]

    def launch(self, name: str, extra_vars: dict) -> dict:
        jt = self.template_id(name)
        r = self.http.post(f"{self.url}{self.prefix}/job_templates/{jt}/launch/", json={"extra_vars": extra_vars})
        r.raise_for_status()
        j = r.json()
        return {"job_id": j.get("job") or j.get("id"), "status": j.get("status"),
                "url": f"{self.url}/execution/jobs/playbook/{j.get('job') or j.get('id')}/output"}


# ------------------------------------------------------------------ pipeline
class Agent:
    def __init__(self, execute: bool, min_confidence: float, log_path: Path):
        self.llm = OpenAI(base_url=os.getenv("LLM_BASE_URL", "http://localhost:8000/v1"),
                          api_key=os.getenv("LLM_API_KEY", "not-needed"), timeout=60)
        self.model = os.getenv("LLM_MODEL", "granite-3-1-8b-instruct")
        self.execute, self.min_conf, self.log_path = execute, min_confidence, log_path
        self.aap = AAP() if execute else None
        log_path.parent.mkdir(parents=True, exist_ok=True)

    def handle(self, alert: dict) -> dict:
        t0 = time.perf_counter()
        rec = {"id": uuid.uuid4().hex[:12], "alertname": alert.get("labels", {}).get("alertname"),
               "received": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        if alert.get("status") == "resolved":
            rec.update(action="ignored", reasons=["alert resolved"])
        else:
            cls = classify(alert, self.llm, self.model)
            dec = decide(alert, cls, self.min_conf)
            rec.update(classification=cls, decision=dec)
            if dec["action"] == "launch":
                if self.execute:
                    try:
                        rec["aap"] = self.aap.launch(dec["job_template"], dec["extra_vars"])
                    except Exception as e:
                        rec["aap"] = {"error": f"{type(e).__name__}: {e}"}
                else:
                    rec["aap"] = {"dry_run": True, "would_call": f"POST {os.getenv('AAP_URL', '$AAP_URL')}"
                                  f"{os.getenv('AAP_API_PREFIX', '/api/controller/v2')}/job_templates/<id of "
                                  f"'{dec['job_template']}'>/launch/", "extra_vars": dec["extra_vars"]}
        rec["latency_ms"] = int((time.perf_counter() - t0) * 1000)
        with self.log_path.open("a") as f:
            f.write(json.dumps(rec) + "\n")
        return rec


def _print(rec: dict):
    c, d = rec.get("classification", {}), rec.get("decision", {})
    print(f"- {rec['alertname']:<36} -> {c.get('category', '-'):<22} {c.get('severity', '-'):<5} "
          f"conf={c.get('confidence', 0):.2f}  {d.get('action', rec.get('action'))}: {d.get('job_template', '')}"
          + (f"  [{'; '.join(d['reasons'])}]" if d.get("reasons") else ""))


def serve(agent: Agent, port: int):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, obj):
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            self._send(200, {"status": "ok", "execute": agent.execute})

        def do_POST(self):
            if self.path != "/v1/alerts":
                return self._send(404, {"error": "not found"})
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            # Accept an Alertmanager webhook payload ({"alerts": [...]}) or a single alert.
            alerts = body.get("alerts") if isinstance(body.get("alerts"), list) else [body]
            recs = [agent.handle(a) for a in alerts]
            for r in recs:
                _print(r)
            self._send(200, {"processed": len(recs), "results": recs})

    print(f"AIOps agent listening on :{port} (execute={agent.execute})")
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--alerts", help="alert JSON file or directory")
    ap.add_argument("--serve", type=int, help="run webhook server on this port")
    ap.add_argument("--execute", action="store_true", default=_truthy(os.getenv("AIOPS_EXECUTE")))
    ap.add_argument("--min-confidence", type=float, default=float(os.getenv("AIOPS_MIN_CONFIDENCE", "0.6")))
    ap.add_argument("--log", default=os.getenv("AIOPS_LOG", "results/uc24-decisions.jsonl"))
    a = ap.parse_args()
    agent = Agent(a.execute, a.min_confidence, Path(a.log))
    if a.serve:
        serve(agent, a.serve)
        return 0
    if not a.alerts:
        ap.error("--alerts or --serve required")
    p = Path(a.alerts)
    files = sorted(p.glob("*.json")) if p.is_dir() else [p]
    print(f"Triage of {len(files)} alerts (execute={a.execute})")
    for f in files:
        _print(agent.handle(json.loads(f.read_text())))
    print(f"\ndecision log: {a.log}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
