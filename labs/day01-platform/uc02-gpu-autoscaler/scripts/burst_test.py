#!/usr/bin/env python3
"""Burst test: scale the GPU burst deployment past capacity, fire inference requests at it,
record node / pod counts over time, then scale back to zero.

  --mode autoscale  (multi-node) wait for new GPU nodes to make every replica Running
  --mode queue      (SNO / fixed capacity) show the overflow replicas staying Pending with
                    "Insufficient nvidia.com/gpu" while the scheduled ones serve traffic

Requires `oc` logged in. Reaches the Service through `oc port-forward` unless --base-url
is given. Writes results/burst-<ts>.csv.
"""
import argparse
import concurrent.futures as cf
import csv
import json
import os
import socket
import subprocess
import time
from datetime import datetime
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent.parent


def oc(*args: str) -> str:
    return subprocess.run(["oc", *args], check=True, capture_output=True, text=True).stdout


def snapshot(ns: str) -> dict:
    nodes = json.loads(oc("get", "nodes", "-l", "nvidia.com/gpu.present=true", "-o", "json"))["items"]
    ready = sum(
        1 for n in nodes
        if any(c["type"] == "Ready" and c["status"] == "True" for c in n["status"]["conditions"])
    )
    machines = json.loads(oc("get", "machines", "-n", "openshift-machine-api", "-o", "json"))["items"]
    gpu_ms = os.environ.get("GPU_MACHINESET", "gpu-workers")
    provisioning = sum(
        1 for m in machines
        if m["metadata"].get("labels", {}).get("machine.openshift.io/cluster-api-machineset") == gpu_ms
        and m.get("status", {}).get("phase") in ("Provisioning", "Provisioned")
    )
    pods = json.loads(oc("get", "pods", "-n", ns, "-l", "app=gpu-burst", "-o", "json"))["items"]
    phases = [p["status"].get("phase") for p in pods]
    ready = sum(1 for p in pods if any(c["type"] == "Ready" and c["status"] == "True"
                                       for c in p["status"].get("conditions", [])))
    return {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "gpu_nodes_ready": ready,
        "gpu_machines_provisioning": provisioning,
        "pods_running": phases.count("Running"),
        "pods_pending": phases.count("Pending"),
        "pods_ready": ready,
    }


def pending_reasons(ns: str) -> list[str]:
    ev = json.loads(oc("get", "events", "-n", ns, "--field-selector", "reason=FailedScheduling", "-o", "json"))["items"]
    return sorted({e["message"] for e in ev if e["involvedObject"]["name"].startswith("gpu-burst")})[-3:]


def port_forward(ns: str, port: int) -> subprocess.Popen:
    pf = subprocess.Popen(["oc", "port-forward", "-n", ns, "svc/gpu-burst", f"{port}:8080"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(30):
        with socket.socket() as sk:
            if sk.connect_ex(("127.0.0.1", port)) == 0:
                return pf
        time.sleep(1)
    pf.kill()
    raise SystemExit("oc port-forward to svc/gpu-burst failed")


def fire_requests(base_url: str, model: str, n: int) -> tuple[int, int]:
    okc = errc = 0

    def one(i: int) -> bool:
        try:
            r = httpx.post(
                f"{base_url}/completions",
                json={"model": model, "prompt": f"Write a haiku about autoscaling #{i}", "max_tokens": 64},
                timeout=60,
            )
            return r.status_code == 200
        except httpx.HTTPError:
            return False

    with cf.ThreadPoolExecutor(max_workers=32) as ex:
        for res in ex.map(one, range(n)):
            okc, errc = (okc + 1, errc) if res else (okc, errc + 1)
    return okc, errc


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--namespace", default=os.environ.get("NS_MODELS", "ai-models"))
    ap.add_argument("--replicas", type=int, default=3, help="burst size (GPUs requested)")
    ap.add_argument("--scale-up-timeout", type=int, default=1800)
    ap.add_argument("--scale-down-timeout", type=int, default=1800)
    ap.add_argument("--interval", type=int, default=20)
    ap.add_argument("--requests", type=int, default=200, help="inference requests once pods are Running")
    ap.add_argument("--mode", choices=["autoscale", "queue"],
                    default="queue" if os.environ.get("CLUSTER_PROFILE") == "sno" else "autoscale")
    ap.add_argument("--base-url", default=None, help="OpenAI base URL of gpu-burst (default: oc port-forward)")
    a = ap.parse_args()
    model = os.environ.get("SMALL_MODEL_HF_ID", "ibm-granite/granite-3.1-2b-instruct")
    pf = None
    if a.base_url:
        base_url = a.base_url
    else:
        pf, base_url = None, "http://127.0.0.1:18080/v1"

    out = HERE / "results"
    out.mkdir(exist_ok=True)
    path = out / f"burst-{datetime.now():%Y%m%d-%H%M%S}.csv"
    rows: list[dict] = []

    def record(stage: str) -> dict:
        s = snapshot(a.namespace) | {"stage": stage}
        rows.append(s)
        print(json.dumps(s))
        return s

    record("baseline")
    oc("scale", "deployment/gpu-burst", "-n", a.namespace, f"--replicas={a.replicas}")
    t0 = time.time()
    while time.time() - t0 < a.scale_up_timeout:
        s = record("scale-up")
        if a.mode == "autoscale" and s["pods_ready"] >= a.replicas:
            break
        # Fixed capacity: done once every scheduled replica is Ready and the rest stay Pending.
        if a.mode == "queue" and s["pods_ready"] > 0 and s["pods_ready"] == s["pods_running"] \
                and s["pods_ready"] + s["pods_pending"] == a.replicas:
            break
        time.sleep(a.interval)
    print(f"scale-up settled after {time.time() - t0:.0f}s: ready={s['pods_ready']} pending={s['pods_pending']}")
    if s["pods_pending"]:
        print("why the overflow is Pending:")
        for m in pending_reasons(a.namespace):
            print(f"  - {m}")
        if a.mode == "queue":
            print("On a single-node cluster nothing can add capacity: these replicas wait until a GPU frees up.")

    if not a.base_url:
        pf = port_forward(a.namespace, 18080)
    try:
        okc, errc = fire_requests(base_url, model, a.requests)
    finally:
        if pf:
            pf.kill()
    print(f"inference burst: ok={okc} errors={errc}")
    record("inference-done")

    oc("scale", "deployment/gpu-burst", "-n", a.namespace, "--replicas=0")
    t1 = time.time()
    baseline_nodes = rows[0]["gpu_nodes_ready"]
    while time.time() - t1 < a.scale_down_timeout:
        s = record("scale-down")
        if a.mode == "queue" and s["pods_running"] + s["pods_pending"] == 0:
            break
        if a.mode == "autoscale" and s["gpu_nodes_ready"] <= baseline_nodes:
            break
        time.sleep(a.interval * 3)
    print(f"scale-down took {time.time() - t1:.0f}s")

    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
