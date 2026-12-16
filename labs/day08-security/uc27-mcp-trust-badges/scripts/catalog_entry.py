#!/usr/bin/env python3
"""Turn the UC27 trust report into an OpenShift AI MCP catalog source YAML, so the badges you
derived from evidence show up on the server's catalog card.

The format matches the RHOAI 3.5 model catalog (model-registry `mcp_servers` entries); its
`securityIndicators` are exactly the four trust badges:
  verified_source -> verifiedSource, secure_endpoint -> secureEndpoint, sast -> sast,
  read_only_tools -> readOnlyTools

  python catalog_entry.py --log results/uc27-verifier.log --out results/uc27-mcp-catalog.yaml

Upload the output in the dashboard: Settings > MCP resources > MCP catalog sources > Add a source.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

INDICATORS = {"verified_source": "verifiedSource", "secure_endpoint": "secureEndpoint",
              "sast": "sast", "read_only_tools": "readOnlyTools"}


def load_report(args) -> list[dict]:
    if args.report:
        return json.loads(Path(args.report).read_text())
    for line in Path(args.log).read_text().splitlines():
        if line.startswith("REPORT_JSON="):
            return json.loads(line.removeprefix("REPORT_JSON="))
    sys.exit(f"no REPORT_JSON= line in {args.log} (verifier must run with --print-report)")


def entry(rec: dict, version: str) -> dict:
    badges = set(rec.get("badges", []))
    tools = rec.get("tools") or []
    e = {
        "name": rec["name"],
        "provider": rec.get("publisher") or "platform-team",
        "version": version,
        "license": "apache-2.0",
        "description": f"{rec['name']} MCP server ({rec.get('tier', 'internal')} tier). "
                       f"Trust badges derived from evidence by UC27: {', '.join(sorted(badges)) or 'none'}.",
        "transports": ["http"],
        "deploymentMode": "remote" if rec.get("url") else "local",
        "securityIndicators": {v: k in badges for k, v in INDICATORS.items()},
        "tools": [{"name": t["name"], "description": t.get("description", t["name"]),
                   "accessType": "read_only" if t.get("read_only") else "read_write"} for t in tools],
    }
    if rec.get("url"):
        e["readme"] = f"Endpoint: {rec['url']}\n\nEvidence:\n" + "\n".join(
            f"- {b}: {'yes' if ev['ok'] else 'no'} ({ev['detail']})" for b, ev in rec.get("evidence", {}).items())
    return e


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", default="results/uc27-verifier.log", help="verifier job log with REPORT_JSON=")
    ap.add_argument("--report", help="or: a report JSON file written by verify_mcp_trust.py --out")
    ap.add_argument("--include-catalog", action="store_true",
                    help="also emit servers whose badges were copied from the catalog (default: evidence only)")
    ap.add_argument("--version", default="1.0.0")
    ap.add_argument("--out", default="results/uc27-mcp-catalog.yaml")
    a = ap.parse_args()
    report = load_report(a)
    servers = [entry(r, a.version) for r in report if a.include_catalog or r.get("badge_source") == "evidence"]
    doc = {"source": "RHOAI labs - UC27 verified MCP servers", "mcp_servers": servers}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(yaml.safe_dump(doc, sort_keys=False, width=100))
    for s in servers:
        print(f"{s['name']:<22} " + " ".join(f"{k}={'Y' if v else 'n'}" for k, v in s["securityIndicators"].items()))
    print(f"catalog source -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
