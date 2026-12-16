#!/usr/bin/env python3
"""Per-user / per-tier token usage report from Limitador metrics in OpenShift monitoring (Thanos).

Needs: `oc` login (uses `oc whoami -t` for the bearer token) and user-workload monitoring enabled.
Writes results/usage-<ts>.csv and prints a table.
"""
import argparse
import csv
import os
import subprocess
from datetime import datetime
from pathlib import Path

import httpx
from tabulate import tabulate

OUT = Path(__file__).resolve().parent.parent / "results"

# VERIFY: Limitador exposes authorized_hits / limited_calls with a "limitador_namespace" label and, when the
# limit name is included, a "limit_name" label. Label names can differ between RHCL versions; inspect with
# `curl limitador:8080/metrics` and adjust QUERIES.
QUERIES = {
    "tokens_authorized": 'sum by (limit_name) (increase(authorized_hits{{limitador_namespace=~".*token.*"}}[{w}]))',
    "requests_limited": 'sum by (limit_name) (increase(limited_calls[{w}]))',
}


def thanos_url() -> str:
    host = subprocess.run(
        ["oc", "get", "route", "thanos-querier", "-n", "openshift-monitoring", "-o", "jsonpath={.spec.host}"],
        check=True, capture_output=True, text=True).stdout
    return f"https://{host}"


def query(url: str, token: str, q: str) -> list[dict]:
    r = httpx.get(f"{url}/api/v1/query", params={"query": q},
                  headers={"Authorization": f"Bearer {token}"}, verify=False, timeout=30)
    r.raise_for_status()
    return r.json()["data"]["result"]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--window", default="24h")
    ap.add_argument("--thanos-url", default=os.environ.get("THANOS_URL"))
    a = ap.parse_args()
    url = a.thanos_url or thanos_url()
    token = subprocess.run(["oc", "whoami", "-t"], check=True, capture_output=True, text=True).stdout.strip()

    rows: dict[str, dict] = {}
    for name, tmpl in QUERIES.items():
        for s in query(url, token, tmpl.format(w=a.window)):
            key = s["metric"].get("limit_name", "unknown")
            rows.setdefault(key, {"limit": key})[name] = round(float(s["value"][1]))
    table = sorted(rows.values(), key=lambda r: -r.get("tokens_authorized", 0))
    print(tabulate(table, headers="keys") if table else "no usage recorded yet")
    OUT.mkdir(exist_ok=True)
    path = OUT / f"usage-{datetime.now():%Y%m%d-%H%M%S}.csv"
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["limit", *QUERIES])
        w.writeheader()
        w.writerows(table)
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
