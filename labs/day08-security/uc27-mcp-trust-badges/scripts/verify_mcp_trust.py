#!/usr/bin/env python3
"""UC27: derive MCP trust badges from evidence, evaluate them against the trust policy per
environment, and emit an allowlist that agents enforce (scripts/mcp_guard.py).

  python verify_mcp_trust.py                                  # registry + policy defaults
  python verify_mcp_trust.py --override policy-docs=http://127.0.0.1:8080/mcp --skip-signature
  python verify_mcp_trust.py --configmap results/mcp-allowlist-cm.yaml --namespace ai-agents

Evidence per badge:
  verified_source  `cosign verify --key <cosign_key> <image>` succeeds
  secure_endpoint  URL is https and the TLS handshake validates (ca_bundle or system trust)
  sast             SAST report (bandit JSON) exists and has zero HIGH-severity findings
  read_only_tools  live MCP tools/list: every tool has annotations.readOnlyHint == true
Servers without a URL (catalog entries) fall back to their catalog badges, marked source=catalog.
"""
import argparse
import asyncio
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

import httpx
import yaml

HERE = Path(__file__).resolve().parent.parent
BADGES = ["verified_source", "secure_endpoint", "sast", "read_only_tools"]


def load_yaml(p: Path) -> dict:
    return yaml.safe_load(os.path.expandvars(p.read_text()))


# ------------------------------------------------------------------ evidence checks
def check_signature(srv: dict, skip: bool, evidence: dict | None = None) -> tuple[bool, str]:
    if evidence and srv["name"] in evidence:  # pre-computed by run.sh (cosign on the workstation)
        e = evidence[srv["name"]]
        return bool(e.get("ok")), "external evidence: " + str(e.get("detail", ""))[:140]
    if skip:
        return False, "skipped (--skip-signature)"
    image, key = srv.get("image"), srv.get("cosign_key")
    if not image or "$" in str(image) or not key:
        return False, "no image/cosign_key in registry"
    if not shutil.which("cosign"):
        return False, "cosign not installed"
    r = subprocess.run(["cosign", "verify", "--key", key, image], capture_output=True, text=True, timeout=120)
    return r.returncode == 0, (r.stderr or r.stdout).strip().splitlines()[-1][:160] if (r.stderr or r.stdout) else ""


def check_tls(url: str, ca: str | None) -> tuple[bool, str]:
    u = urlparse(url)
    if u.scheme != "https":
        return False, f"scheme is {u.scheme}, not https"
    ctx = ssl.create_default_context(cafile=ca if ca and Path(ca).exists() else None)
    try:
        with socket.create_connection((u.hostname, u.port or 443), timeout=5) as s:
            with ctx.wrap_socket(s, server_hostname=u.hostname) as t:
                return True, f"{t.version()} cert ok"
    except (OSError, ssl.SSLError) as e:
        return False, f"TLS failed: {e}"


def check_sast(report: str | None) -> tuple[bool, str]:
    if not report:
        return False, "no sast_report configured"
    p = Path(report) if Path(report).is_absolute() else Path.cwd() / report
    if not p.exists():
        return False, f"report not found: {report}"
    data = json.loads(p.read_text())
    sev = [r.get("issue_severity", "").upper() for r in data.get("results", [])]
    high = sev.count("HIGH")
    return high == 0, f"{len(sev)} findings, {high} HIGH"


async def list_tools(url: str, ca: str | None) -> list[dict]:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    def factory(headers=None, timeout=None, auth=None):
        return httpx.AsyncClient(headers=headers, timeout=timeout or httpx.Timeout(30), auth=auth,
                                 verify=ca if ca and Path(ca).exists() else True, follow_redirects=True)

    async with streamablehttp_client(url, httpx_client_factory=factory) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            res = await session.list_tools()
            return [{"name": t.name,
                     "read_only": bool(t.annotations and t.annotations.readOnlyHint),
                     "destructive": bool(t.annotations and t.annotations.destructiveHint)} for t in res.tools]


def check_tools(url: str, ca: str | None) -> tuple[bool, str, list[dict]]:
    try:
        tools = asyncio.run(list_tools(url, ca))
    except Exception as e:  # noqa: BLE001
        return False, f"tools/list failed: {type(e).__name__}: {e}"[:200], []
    writers = [t["name"] for t in tools if not t["read_only"]]
    return (not writers and bool(tools)), (f"mutating tools: {writers}" if writers else f"{len(tools)} read-only tools"), tools


# ------------------------------------------------------------------ evaluation
def evaluate(server: dict, policy: dict) -> dict:
    badges = set(server["badges"])
    out = {}
    live_tools = {t["name"] for t in server.get("tools", [])}
    reviewed = set(server.get("tools_reviewed") or [])
    for env, rule in policy["environments"].items():
        reasons = []
        missing = [b for b in rule.get("required_badges", []) if b not in badges]
        if missing:
            reasons.append(f"missing required badges {missing}")
        if len(badges) < rule.get("min_badges", 0):
            reasons.append(f"{len(badges)} badges < {rule['min_badges']}")
        exempt = set(rule.get("review_exempt_badges", [])) & badges
        if rule.get("require_tool_review") and not exempt:
            if live_tools and not live_tools <= reviewed:
                reasons.append(f"unreviewed tools {sorted(live_tools - reviewed)}")
            elif not live_tools and "tools_reviewed" not in server:
                reasons.append("tool list not reviewed")
        out[env] = {"allowed": not reasons, "reasons": reasons}
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--registry", default=str(HERE / "mcp" / "registry.yaml"))
    ap.add_argument("--policy", default=str(HERE / "policy" / "trust-policy.yaml"))
    ap.add_argument("--override", action="append", default=[], help="name=url to test a different endpoint")
    ap.add_argument("--skip-signature", action="store_true")
    ap.add_argument("--signature-evidence", help="JSON {server: {ok, detail}} from an external cosign run")
    ap.add_argument("--print-allowlist", action="store_true", help="print ALLOWLIST_JSON=<json> as last line")
    ap.add_argument("--print-report", action="store_true", help="print REPORT_JSON=<json> (consumed by catalog_entry.py)")
    ap.add_argument("--out", default="results/uc27-trust-report.json")
    ap.add_argument("--allowlist", default="results/mcp-allowlist.json")
    ap.add_argument("--configmap", help="also write a ConfigMap manifest with the allowlist")
    ap.add_argument("--namespace", default=os.getenv("NS_AGENTS", "ai-agents"))
    a = ap.parse_args()

    servers = load_yaml(Path(a.registry))["servers"]
    policy = load_yaml(Path(a.policy))
    overrides = dict(o.split("=", 1) for o in a.override)
    sig_ev = json.loads(Path(a.signature_evidence).read_text()) if a.signature_evidence else None
    report = []
    for srv in servers:
        url = overrides.get(srv["name"], srv.get("url"))
        rec = {"name": srv["name"], "tier": srv.get("tier"), "publisher": srv.get("publisher"), "url": url,
               "tools_reviewed": srv.get("tools_reviewed"), "evidence": {}, "tools": []}
        if "tools_reviewed" not in srv:
            rec.pop("tools_reviewed")
        if url:
            ca = srv.get("ca_bundle") or None
            checks = {"verified_source": check_signature(srv, a.skip_signature, sig_ev), "secure_endpoint": check_tls(url, ca),
                      "sast": check_sast(srv.get("sast_report"))}
            ok, detail, tools = check_tools(url, ca)
            checks["read_only_tools"] = (ok, detail)
            rec["tools"] = tools
            rec["evidence"] = {b: {"ok": c[0], "detail": c[1]} for b, c in checks.items()}
            rec["badges"] = [b for b in BADGES if checks[b][0]]
            rec["badge_source"] = "evidence"
        else:
            rec["badges"] = [b for b in BADGES if b in (srv.get("catalog_badges") or [])]
            rec["badge_source"] = "catalog"
        rec["decision"] = evaluate(rec, policy)
        report.append(rec)

    envs = list(policy["environments"])
    print(f"{'server':<22} {'source':<9} {'badges':<48} " + " ".join(f"{e[:11]:<11}" for e in envs))
    for r in report:
        print(f"{r['name']:<22} {r['badge_source']:<9} {','.join(b.replace('_', '-') for b in r['badges']) or '-':<48} "
              + " ".join(f"{'ALLOW' if r['decision'][e]['allowed'] else 'deny':<11}" for e in envs))
        for b, ev in r["evidence"].items():
            print(f"    {'+' if ev['ok'] else '-'} {b:<16} {ev['detail']}")

    allow = {e: [{"name": r["name"], "url": r["url"], "badges": r["badges"],
                  "tools": [t["name"] for t in r["tools"]] or r.get("tools_reviewed") or []}
                 for r in report if r["decision"][e]["allowed"]] for e in envs}
    for path, obj in ((a.out, report), (a.allowlist, allow)):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(obj, indent=2))
    if a.configmap:
        cm = {"apiVersion": "v1", "kind": "ConfigMap",
              "metadata": {"name": "mcp-allowlist", "namespace": a.namespace,
                           "labels": {"app.kubernetes.io/part-of": "mcp-trust"}},
              "data": {"allowlist.json": json.dumps(allow, indent=2)}}
        Path(a.configmap).write_text(yaml.safe_dump(cm, sort_keys=False))
    if a.print_report:
        print("REPORT_JSON=" + json.dumps(report, separators=(",", ":")))
    if a.print_allowlist:
        print("ALLOWLIST_JSON=" + json.dumps(allow, separators=(",", ":")))
    print(f"\nreport: {a.out}\nallowlist: {a.allowlist}" + (f"\nconfigmap: {a.configmap}" if a.configmap else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
