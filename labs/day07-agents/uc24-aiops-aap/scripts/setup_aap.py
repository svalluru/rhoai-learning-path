#!/usr/bin/env python3
"""Create the AAP objects UC24 needs: a Project pointing at this repo, a localhost inventory,
and one job template per catalog entry (+ "AIOps - AI triage"). Idempotent; dry run by default.

  AAP_URL=https://aap.example.com AAP_TOKEN=... python setup_aap.py --execute \
      --credential "OpenShift API Bearer Token"

Job templates need a credential that lets kubernetes.core talk to the cluster (an
"OpenShift or Kubernetes API Bearer Token" credential for a ServiceAccount with the RBAC in
manifests/30-aap-sa.yaml).
"""
import argparse
import os
import sys
from pathlib import Path

import httpx
import yaml

HERE = Path(__file__).resolve().parent.parent
REPO_SUBDIR = "labs/day07-agents/uc24-aiops-aap/"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--org", default="Default")
    ap.add_argument("--credential", help="name of the k8s bearer-token credential to attach")
    ap.add_argument("--repo", default=os.getenv("GIT_REPO_URL", ""))
    ap.add_argument("--branch", default=os.getenv("GIT_REVISION", "main"))
    a = ap.parse_args()

    cat = yaml.safe_load((HERE / "remediation" / "catalog.yaml").read_text())["categories"]
    templates = {v["job_template"]: REPO_SUBDIR + v["playbook"] for v in cat.values()}
    templates["AIOps - AI triage"] = REPO_SUBDIR + "playbooks/ai-triage.yml"
    if not a.execute:
        print(f"[dry-run] project 'rhoai-labs' -> {a.repo}@{a.branch}; inventory 'aiops-localhost'")
        for n, p in templates.items():
            print(f"[dry-run] job template {n!r} -> {p}")
        return 0

    base = os.environ["AAP_URL"].rstrip("/") + os.getenv("AAP_API_PREFIX", "/api/controller/v2")
    c = httpx.Client(headers={"Authorization": f"Bearer {os.environ['AAP_TOKEN']}"},
                     verify=os.getenv("AAP_VERIFY_TLS", "true").lower() == "true", timeout=60)

    def get_or_create(kind: str, name: str, body: dict) -> int:
        r = c.get(f"{base}/{kind}/", params={"name": name}).raise_for_status().json()["results"]
        if r:
            c.patch(f"{base}/{kind}/{r[0]['id']}/", json=body).raise_for_status()
            return r[0]["id"]
        return c.post(f"{base}/{kind}/", json={"name": name, **body}).raise_for_status().json()["id"]

    org = c.get(f"{base}/organizations/", params={"name": a.org}).raise_for_status().json()["results"][0]["id"]
    proj = get_or_create("projects", "rhoai-labs", {"organization": org, "scm_type": "git", "scm_url": a.repo,
                                                    "scm_branch": a.branch, "scm_update_on_launch": True})
    inv = get_or_create("inventories", "aiops-localhost", {"organization": org})
    hosts = c.get(f"{base}/inventories/{inv}/hosts/", params={"name": "localhost"}).raise_for_status().json()["results"]
    if not hosts:
        c.post(f"{base}/inventories/{inv}/hosts/", json={"name": "localhost",
               "variables": "ansible_connection: local\nansible_python_interpreter: '{{ ansible_playbook_python }}'"}
               ).raise_for_status()
    cred = None
    if a.credential:
        cred = c.get(f"{base}/credentials/", params={"name": a.credential}).raise_for_status().json()["results"][0]["id"]
    for name, playbook in templates.items():
        jt = get_or_create("job_templates", name, {"project": proj, "inventory": inv, "playbook": playbook,
                                                   "ask_variables_on_launch": True})
        if cred:
            c.post(f"{base}/job_templates/{jt}/credentials/", json={"id": cred})  # 400 if already attached
        print(f"job template {name!r} id={jt}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
