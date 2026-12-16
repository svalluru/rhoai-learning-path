#!/usr/bin/env python3
"""Generate a deterministic synthetic corpus for batch inference labs (UC7-UC9).

Documents are fictional IT incident reports, change requests, customer tickets and meeting notes
(roughly 250-700 words). Same seed -> same corpus, so runs are comparable.

Usage: generate_corpus.py --count 500 --out data/batch-corpus/docs
"""
import argparse
import random
from pathlib import Path

SERVICES = ["payments-api", "order-service", "inventory-db", "auth-gateway", "search-indexer",
            "notification-worker", "billing-batch", "customer-portal", "ml-feature-store", "edge-cache"]
TEAMS = ["Platform", "Payments", "Data", "Identity", "Retail Web", "SRE", "Analytics", "Mobile"]
CAUSES = ["a certificate that expired at midnight", "a connection pool exhausted after a config change",
          "a noisy neighbour saturating node disk I/O", "a schema migration that locked a hot table",
          "a DNS TTL that kept clients on a decommissioned endpoint", "a memory leak in a new library version",
          "an autoscaler max that was set too low for the seasonal peak", "a retry storm from a mobile client"]
ACTIONS = ["rolled back the deployment", "rotated the certificate and added an expiry alert",
           "raised the pool size and added saturation metrics", "moved the workload to dedicated nodes",
           "split the migration into online batches", "pinned the library and opened an upstream issue",
           "raised the autoscaler limit and added a capacity review", "added exponential backoff with jitter"]
FILLER = [
    "The on-call engineer acknowledged the page within four minutes and opened a bridge.",
    "Dashboards showed error rates climbing steadily while latency stayed within normal bounds.",
    "Customer support reported a spike in tickets referencing failed checkouts.",
    "A status page update was posted to keep stakeholders informed.",
    "Logs indicated repeated timeouts when calling the downstream dependency.",
    "The team agreed to hold all non-essential deployments until the root cause was confirmed.",
    "Traffic was partially shifted to the secondary region as a precaution.",
    "Synthetic probes confirmed recovery before the incident was downgraded.",
    "Several follow-up items were assigned with owners and due dates.",
    "The incident commander summarised the timeline for the post-incident review.",
    "Capacity graphs for the previous four weeks were attached for context.",
    "No customer data was lost or exposed during the event.",
]


def paragraph(rng: random.Random, n: int) -> str:
    return " ".join(rng.choice(FILLER) for _ in range(n * 3))


def incident(rng: random.Random, i: int) -> str:
    svc, team = rng.choice(SERVICES), rng.choice(TEAMS)
    k = rng.randrange(len(CAUSES))
    dur = rng.randint(7, 240)
    return "\n\n".join([
        f"INCIDENT REPORT INC-{10000 + i}",
        f"Service: {svc}\nOwning team: {team}\nSeverity: SEV{rng.randint(1, 3)}\nDuration: {dur} minutes",
        "Summary\n" + f"Users of {svc} experienced degraded service for {dur} minutes caused by {CAUSES[k]}. "
        + paragraph(rng, rng.randint(3, 6)),
        "Timeline\n" + "\n".join(f"T+{m:>3} min: {rng.choice(FILLER)}" for m in sorted(rng.sample(range(dur + 1), min(6, dur + 1)))),
        "Resolution\n" + f"The team {ACTIONS[k]}. " + paragraph(rng, rng.randint(2, 5)),
        "Follow-ups\n" + "\n".join(f"- {rng.choice(ACTIONS).capitalize()} for {rng.choice(SERVICES)}" for _ in range(3)),
    ])


def change(rng: random.Random, i: int) -> str:
    svc = rng.choice(SERVICES)
    return "\n\n".join([
        f"CHANGE REQUEST CHG-{20000 + i}",
        f"Service: {svc}\nRisk: {rng.choice(['low', 'medium', 'high'])}\nWindow: Saturday 02:00-04:00 UTC",
        "Description\n" + f"Upgrade {svc} to the next minor version and enable the new connection settings. "
        + paragraph(rng, rng.randint(4, 8)),
        "Rollback plan\n" + "Redeploy the previous image tag from the GitOps repository. " + paragraph(rng, 3),
        "Validation\n" + paragraph(rng, rng.randint(2, 4)),
    ])


def ticket(rng: random.Random, i: int) -> str:
    return "\n\n".join([
        f"CUSTOMER TICKET CS-{30000 + i}",
        f"Product area: {rng.choice(SERVICES)}\nPriority: P{rng.randint(1, 4)}",
        "Customer message\n" + "Hello, since this morning I cannot complete my purchase and the page shows an "
        "error after I press pay. I tried two different cards. " + paragraph(rng, rng.randint(2, 4)),
        "Agent notes\n" + paragraph(rng, rng.randint(3, 6)),
    ])


def meeting(rng: random.Random, i: int) -> str:
    team = rng.choice(TEAMS)
    return "\n\n".join([
        f"MEETING NOTES MTG-{40000 + i}: {team} weekly sync",
        "Attendees: " + ", ".join(rng.sample(["Ana", "Ben", "Chen", "Dee", "Eli", "Fatima", "Goran", "Hui"], 4)),
        "Discussion\n" + paragraph(rng, rng.randint(5, 9)),
        "Decisions\n" + "\n".join(f"- {rng.choice(ACTIONS).capitalize()}" for _ in range(2)),
        "Action items\n" + "\n".join(f"- {rng.choice(FILLER)}" for _ in range(3)),
    ])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--count", type=int, default=500)
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent / "docs"))
    ap.add_argument("--seed", type=int, default=36)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    kinds = [incident, change, ticket, meeting]
    for i in range(a.count):
        (out / f"doc-{i:04d}.txt").write_text(kinds[i % len(kinds)](rng, i) + "\n")
    print(f"wrote {a.count} documents to {out}")


if __name__ == "__main__":
    main()
