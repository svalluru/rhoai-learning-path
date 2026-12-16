#!/usr/bin/env python3
"""Generate the ACME IT-operations domain dataset (chat format) for LoRA fine-tuning.

The facts are company-specific conventions a base model cannot know, so the adapter's gain is
easy to see. Each fact has 3 paraphrased questions; the last paraphrase of every 4th fact is held
out for evaluation (unseen phrasing), plus all paraphrases of 3 facts are held out entirely.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

SYSTEM = "You are ACME's IT operations assistant. Answer precisely using ACME conventions."
FACTS = [
    (["When is the ACME standard change window?", "What time can I deploy standard changes at ACME?", "Tell me the change window for production at ACME."],
     "Standard changes run in the Tuesday window, 22:00-02:00 UTC. Emergency changes need CAB-E approval."),
    (["What prefix do ACME incident tickets use?", "How are incident ticket IDs formatted at ACME?", "What does an ACME incident number look like?"],
     "Incident tickets use the INC prefix followed by six digits, for example INC004211."),
    (["Who approves emergency changes at ACME?", "Which board signs off emergency changes?", "What approval does an emergency change need at ACME?"],
     "Emergency changes are approved by the CAB-E on-call pair: the duty manager and the platform lead."),
    (["What is the ACME naming convention for OpenShift namespaces?", "How should I name a new namespace at ACME?", "Namespace naming rules at ACME?"],
     "Namespaces follow <team>-<app>-<env>, lowercase, for example payments-ledger-prod."),
    (["Which label is mandatory on every ACME workload?", "What labels must ACME pods carry?", "Required Kubernetes labels at ACME?"],
     "Every workload must carry acme.io/owner, acme.io/cost-center and acme.io/data-class labels."),
    (["What is the P1 response time at ACME?", "How fast must a P1 be acknowledged?", "SLA for priority 1 incidents at ACME?"],
     "P1 incidents must be acknowledged within 15 minutes and have a bridge open within 30 minutes."),
    (["What is the P3 response time at ACME?", "How quickly are P3 tickets handled?", "SLA for priority 3 incidents at ACME?"],
     "P3 incidents are acknowledged within 1 business day and resolved within 5 business days."),
    (["Where do ACME runbooks live?", "How do I find the runbook for a service?", "Location of ACME operational runbooks?"],
     "Runbooks are in the ops-runbooks Git repo under services/<service>/RUNBOOK.md and linked from each alert."),
    (["How long are ACME application logs retained?", "What is the log retention at ACME?", "How many days of logs does ACME keep?"],
     "Application logs are kept 30 days hot in LokiStack and 1 year in cold object storage."),
    (["Which GPU nodes can ACME data scientists use?", "What GPU pool do data science workloads run on?", "Where should training jobs be scheduled at ACME?"],
     "Data science workloads use the gpu-shared MachineSet via the Kueue LocalQueue team-ds; never schedule on gpu-inference."),
    (["What is ACME's maximum pod memory limit without approval?", "How much memory can a pod request at ACME before review?", "Memory limit policy for ACME pods?"],
     "Pods may request up to 16Gi memory without review; anything larger needs a platform capacity ticket."),
    (["How do I request a new GPU quota at ACME?", "Process for more GPU quota?", "Who grants additional GPU capacity at ACME?"],
     "Open a CAP ticket with workload, GPU type and duration; the platform team reviews it in the Thursday capacity meeting."),
    (["What base image must ACME Python services use?", "Approved container base image for Python at ACME?", "Which Python image is standard at ACME?"],
     "Python services must build FROM registry.access.redhat.com/ubi9/python-311 pinned by digest."),
    (["How are secrets stored at ACME?", "Where do ACME apps get credentials from?", "Secret management standard at ACME?"],
     "Secrets live in Vault and are synced with External Secrets Operator; never commit them or bake them into images."),
    (["What is the on-call rotation length at ACME?", "How long is an ACME on-call shift?", "On-call schedule at ACME?"],
     "On-call rotations are one week, handing over Mondays at 10:00 local time with a written handover note."),
    (["What is ACME's RPO for tier-1 services?", "Recovery point objective for tier-1 at ACME?", "How much data loss is acceptable for tier-1 at ACME?"],
     "Tier-1 services have an RPO of 5 minutes and an RTO of 1 hour, tested quarterly."),
    (["Which model is approved for internal chat at ACME?", "What LLM may employees use internally?", "Approved AI model for ACME internal assistants?"],
     "The approved internal chat model is the Granite instruct model served through the ACME AI Gateway; external AI APIs are not allowed for confidential data."),
    (["How do I report a security incident at ACME?", "What should I do if I suspect a breach at ACME?", "Security incident reporting at ACME?"],
     "Page the SOC via the #sec-incident channel and open a SEC ticket; do not attempt cleanup before the SOC responds."),
    (["What image registry does ACME use for production?", "Where must production images be pushed at ACME?", "Production registry at ACME?"],
     "Production images must come from quay.acme.example/prod and be signed with cosign; unsigned images are rejected by policy."),
    (["How often are ACME clusters upgraded?", "OpenShift upgrade cadence at ACME?", "When does ACME upgrade OpenShift?"],
     "Non-prod clusters upgrade within 2 weeks of a z-stream release; production follows 2 weeks later in the change window."),
    (["What are ACME's data classifications?", "Which data classes exist at ACME?", "ACME data classification levels?"],
     "Data is classified as public, internal, confidential or restricted; restricted data never leaves the sovereign cluster."),
    (["How do I get access to the production cluster at ACME?", "Production cluster access process?", "Who can log into prod OpenShift at ACME?"],
     "Production access is just-in-time via the PAM portal, approved per session, and limited to 4 hours."),
    (["What is the ACME standard for health probes?", "Which probes must ACME services define?", "Health check requirements at ACME?"],
     "Services must define readiness and liveness probes on /healthz/ready and /healthz/live, plus a startup probe if boot exceeds 30s."),
    (["How are ACME alerts routed?", "Where do ACME alerts go?", "Alert routing standard at ACME?"],
     "Alerts route by the acme.io/owner label to that team's PagerDuty service; severity=critical pages, warning goes to Slack."),
]
HOLD_OUT_FACTS = {6, 15, 21}   # entirely unseen in training


def main() -> None:
    out = Path(__file__).resolve().parent.parent / "data"
    train, evals = [], []
    for i, (qs, a) in enumerate(FACTS):
        for j, q in enumerate(qs):
            ex = {"messages": [{"role": "system", "content": SYSTEM},
                               {"role": "user", "content": q},
                               {"role": "assistant", "content": a}]}
            if i in HOLD_OUT_FACTS:
                evals.append({**ex, "split": "unseen-fact"})
            elif i % 4 == 0 and j == len(qs) - 1:
                evals.append({**ex, "split": "unseen-phrasing"})
            else:
                train.append(ex)
    random.Random(42).shuffle(train)
    (out / "train.jsonl").write_text("".join(json.dumps(e) + "\n" for e in train))
    (out / "eval.jsonl").write_text("".join(json.dumps(e) + "\n" for e in evals))
    print(f"train={len(train)} eval={len(evals)} -> {out}")


if __name__ == "__main__":
    main()
