#!/usr/bin/env python3
"""Register the data assets in assets.yaml.

  python register_assets.py                    # local index (results/registry.json)
  python register_assets.py --backend rest     # 3.6 Data Registry (see registry_client.py VERIFY notes)
  python register_assets.py --dry-run          # print payloads only
"""
import argparse
import json
import os

import _path
import yaml
from registry_client import RestRegistry, get_registry

REQUIRED = ("name", "type", "purpose", "format", "maturity", "location", "owner")


def expand(o):
    if isinstance(o, str):
        return os.path.expandvars(o)
    if isinstance(o, dict):
        return {k: expand(v) for k, v in o.items()}
    if isinstance(o, list):
        return [expand(v) for v in o]
    return o


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--assets", default=str(_path.UC_DIR / "assets.yaml"))
    ap.add_argument("--backend", choices=["local", "rest"], default="local")
    ap.add_argument("--index", default=str(_path.RESULTS / "registry.json"))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    assets = expand(yaml.safe_load(open(a.assets))["assets"])
    for asset in assets:
        missing = [k for k in REQUIRED if not asset.get(k)]
        if missing:
            raise SystemExit(f"{asset.get('name')}: missing required metadata {missing}")
    if a.dry_run:
        for asset in assets:
            print(json.dumps(RestRegistry.to_payload(asset), indent=1))
        return
    reg = get_registry(a.backend, a.index)
    for asset in assets:
        rec = reg.register(asset)
        print(f"registered {asset['name']:38s} type={asset['type']:20s} maturity={asset['maturity']:12s} "
              f"id={rec.get('id', '?')}")


if __name__ == "__main__":
    main()
