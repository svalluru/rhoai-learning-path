#!/usr/bin/env python3
"""Upload and run the compiled ingestion pipeline on the namespace's DSPA.

Needs: oc login (token is read with `oc whoami -t`), pipeline/ingest_pipeline.yaml compiled.
"""
import argparse
import os
import subprocess
from pathlib import Path

import kfp

UC = Path(__file__).resolve().parents[1]


def sh(*cmd) -> str:
    return subprocess.check_output(cmd, text=True).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--namespace", default=os.environ.get("NS_DATA", "ai-data"))
    ap.add_argument("--git-url", default=os.environ.get("GIT_REPO_URL"))
    ap.add_argument("--git-ref", default=os.environ.get("GIT_REVISION", "main"))
    ap.add_argument("--subdir", default="data/policies")
    ap.add_argument("--collection", default="policies")
    ap.add_argument("--embedding-model", default=os.environ.get("EMBED_MODEL_NAME", "granite-embedding-125m-english"),
                    help="served name at --embedding-base-url (or a sentence-transformers id with a blank URL)")
    ap.add_argument("--embedding-base-url", default=os.environ.get(
        "EMBED_BASE_URL", "http://granite-embedding-predictor.ai-models.svc.cluster.local:8080/v1"),
        help="in-cluster URL the pipeline pod calls; '' = sentence-transformers inside the step")
    ap.add_argument("--use-docling", action="store_true")
    ap.add_argument("--package", default=str(UC / "pipeline" / "ingest_pipeline.yaml"))
    a = ap.parse_args()

    host = "https://" + sh("oc", "get", "route", "ds-pipeline-dspa", "-n", a.namespace, "-o", "jsonpath={.spec.host}")
    if not a.git_url or "CHANGE-ME" in a.git_url:
        raise SystemExit("the pipeline clones the corpus from git: set GIT_REPO_URL (common/env.local.sh) to a repo "
                         "containing data/policies, or use the laptop ingest step instead")
    client = kfp.Client(host=host, existing_token=sh("oc", "whoami", "-t"), verify_ssl=False)
    run = client.create_run_from_pipeline_package(
        a.package, experiment_name="rag-ingestion", run_name=f"ingest-{a.collection}",
        arguments={"git_url": a.git_url, "git_ref": a.git_ref, "subdir": a.subdir, "collection": a.collection,
                   "embedding_model": a.embedding_model, "embedding_base_url": a.embedding_base_url,
                   "use_docling": a.use_docling})
    print(f"submitted run {run.run_id}: {host}/#/runs/details/{run.run_id}")


if __name__ == "__main__":
    main()
