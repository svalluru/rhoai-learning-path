#!/usr/bin/env python3
"""Generate the UC34 structured-output dataset: noisy alert text -> IncidentTriage JSON.

Labels are derived deterministically from the generating scenario, so ground truth is exact.
Writes data/train.jsonl, data/eval.jsonl (chat format, assistant turn = compact JSON).
"""
from __future__ import annotations

import json
import random
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
SCHEMA = json.loads((DATA / "incident_schema.json").read_text())
SYSTEM = ("Extract an incident triage record from the alert. Respond with only a JSON object matching "
          "this schema, no prose:\n" + json.dumps(SCHEMA["properties"]))
SERVICES = SCHEMA["properties"]["service"]["enum"]
CUSTOMER_FACING = {"payments-api", "checkout-web", "identity-sso", "search-api"}

SCENARIOS = [  # component, action, symptom templates, base severity
    ("database", "failover", ["primary {db} unreachable, replication lag {n}s", "connection pool exhausted on {db}",
                              "{db} disk IO wait {n}% and queries timing out"], "critical"),
    ("network", "investigate", ["packet loss {n}% between zones", "DNS resolution failures for {svc}.svc",
                                "ingress router returning 503 for {svc}"], "major"),
    ("storage", "scale_out", ["PVC {pvc} at {n}% capacity", "object storage latency p99 {n}00ms",
                              "ceph OSD nearfull warning on {pvc}"], "major"),
    ("compute", "scale_out", ["CPU throttling {n}% on {svc} pods", "HPA at max replicas for {svc}",
                              "nodes NotReady in pool {pool}, {n} pods pending"], "major"),
    ("application", "rollback_deploy", ["error rate jumped to {n}% right after deploy {ver}",
                                        "{svc} crashlooping since release {ver}",
                                        "NullPointerException spike in {svc} after {ver} rollout"], "critical"),
    ("application", "restart_service", ["{svc} heap usage {n}% and GC pauses", "{svc} threads deadlocked, health check failing",
                                        "memory leak suspected in {svc}, RSS growing {n}MB/h"], "minor"),
    ("auth", "rotate_credentials", ["API key for {svc} found in public repo", "service account token for {svc} expiring in {n}h",
                                    "TLS certificate for {svc} expires in {n} days"], "major"),
]
SOURCES = ["[PagerDuty]", "[Alertmanager]", "ALERT:", "Prometheus firing:", "Slack #ops:", "NOC page -"]
NOISE = ["", " pls check", " (2nd page)", " - on-call ack needed", " ref runbook", " cc @sre"]


def make(rng: random.Random) -> tuple[str, dict]:
    comp, action, tpls, sev = rng.choice(SCENARIOS)
    svc = rng.choice(SERVICES)
    impact = svc in CUSTOMER_FACING and rng.random() < 0.85
    if comp == "application" and action == "restart_service" and rng.random() < 0.5:
        sev = "major"
    if not impact and sev == "critical" and rng.random() < 0.5:
        sev = "major"
    prio = {"critical": "P1", "major": "P2", "minor": "P3"}[sev]
    symptom = rng.choice(tpls).format(db=rng.choice(["pg-primary", "mysql-01", "redis-cache"]), n=rng.randint(5, 98),
                                      svc=svc, pvc=f"{svc}-data", pool=rng.choice(["worker-a", "gpu-shared"]),
                                      ver=f"v{rng.randint(1, 9)}.{rng.randint(0, 20)}.{rng.randint(0, 9)}")
    impact_txt = (rng.choice([" customers seeing errors", " checkout failures reported", " users cannot log in",
                              " customer-facing latency up"]) if impact else rng.choice([" no customer impact", " internal only", ""]))
    text = f"{rng.choice(SOURCES)} {svc}: {symptom}.{impact_txt}{rng.choice(NOISE)} sev={sev.upper()[:4]}"
    if rng.random() < 0.3:
        text = text.replace(f" sev={sev.upper()[:4]}", "")
    label = {"service": svc, "severity": sev, "component": comp, "symptom": symptom[:120],
             "customer_impact": impact, "suggested_action": action, "ticket_priority": prio}
    return text, label


def main() -> None:
    rng = random.Random(7)
    def rows(n):
        out = []
        for _ in range(n):
            t, l = make(rng)
            out.append({"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": t},
                                     {"role": "assistant", "content": json.dumps(l, separators=(",", ":"))}],
                        "label": l})
        return out
    tr, ev = rows(300), rows(60)
    (DATA / "train.jsonl").write_text("".join(json.dumps(r) + "\n" for r in tr))
    (DATA / "eval.jsonl").write_text("".join(json.dumps(r) + "\n" for r in ev))
    print(f"train={len(tr)} eval={len(ev)} -> {DATA}")
    print("example:", tr[0]["messages"][1]["content"], "->", tr[0]["messages"][2]["content"])


if __name__ == "__main__":
    main()
