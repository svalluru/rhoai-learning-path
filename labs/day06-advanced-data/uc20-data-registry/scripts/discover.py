#!/usr/bin/env python3
"""Human discovery: search the registry by keywords, type and minimum maturity.

  python discover.py "policy retrieval"
  python discover.py "compliance" --type document-collection --min-maturity validated
  python discover.py --show policies-pgvector-index
"""
import argparse
import json

import _path
from registry_client import get_registry


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("query", nargs="?", default="")
    ap.add_argument("--type")
    ap.add_argument("--min-maturity", choices=["experimental", "validated", "production"])
    ap.add_argument("--show")
    ap.add_argument("--backend", choices=["local", "rest"], default="local")
    ap.add_argument("--index", default=str(_path.RESULTS / "registry.json"))
    a = ap.parse_args()
    reg = get_registry(a.backend, a.index)
    if a.show:
        print(json.dumps(reg.get(a.show), indent=1))
        return
    hits = reg.search(a.query, a.type, a.min_maturity)
    print(f"{len(hits)} result(s)")
    for h in hits:
        print(f"- {h['name']} [{h['type']}, {h.get('maturity')}, owner={h.get('owner')}]\n    {h.get('purpose')}\n"
              f"    location: {h.get('location') or h.get('uri')}")


if __name__ == "__main__":
    main()
