"""Data Registry client with two backends.

  rest   Red Hat AI 3.6 Data Registry (Technical Preview) REST API.
         VERIFY: the API is not publicly documented at the time of writing. Paths/payload below are
         assumptions to adjust after checking your cluster:
           oc get routes,svc -A | grep -i -E 'data-?registry'
           curl -sk -H "Authorization: Bearer $(oc whoami -t)" https://<route>/openapi.json  (or /docs)
         Set DATA_REGISTRY_URL, DATA_REGISTRY_ASSETS_PATH, DATA_REGISTRY_SEARCH_PATH accordingly.
  local  JSON file index (results/registry.json) with the same metadata model, so the discovery and
         agent flows work while the TP is not enabled.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

MATURITY_ORDER = {"experimental": 0, "validated": 1, "production": 2}


class LocalRegistry:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.data = json.loads(self.path.read_text()) if self.path.exists() else {"assets": {}}

    def register(self, asset: dict) -> dict:
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        prev = self.data["assets"].get(asset["name"], {})
        rec = {**asset, "id": prev.get("id", f"da-{len(self.data['assets']) + 1:04d}"),
               "created": prev.get("created", now), "updated": now}
        self.data["assets"][asset["name"]] = rec
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=1))
        return rec

    def get(self, name: str) -> dict | None:
        return self.data["assets"].get(name)

    def search(self, query: str = "", type: str | None = None, min_maturity: str | None = None,
               limit: int = 10) -> list[dict]:
        terms = [t for t in query.lower().split() if len(t) > 2]
        out = []
        for a in self.data["assets"].values():
            if type and a["type"] != type:
                continue
            if min_maturity and MATURITY_ORDER.get(a.get("maturity"), 0) < MATURITY_ORDER[min_maturity]:
                continue
            hay = json.dumps({k: a.get(k) for k in ("name", "type", "purpose", "description", "custom", "schema")}).lower()
            score = sum(hay.count(t) for t in terms) if terms else 1
            if score:
                out.append((score, a))
        return [a for _, a in sorted(out, key=lambda x: -x[0])[:limit]]


class RestRegistry:
    def __init__(self, url: str, token: str | None = None):
        import httpx
        self.url = url.rstrip("/")
        self.assets_path = os.environ.get("DATA_REGISTRY_ASSETS_PATH", "/api/v1/data_assets")   # VERIFY
        self.search_path = os.environ.get("DATA_REGISTRY_SEARCH_PATH", "/api/v1/data_assets")   # VERIFY (?q=)
        token = token or os.environ.get("DATA_REGISTRY_TOKEN") or subprocess.check_output(["oc", "whoami", "-t"],
                                                                                         text=True).strip()
        self.http = httpx.Client(headers={"Authorization": f"Bearer {token}"}, timeout=30,
                                 verify=os.environ.get("DATA_REGISTRY_VERIFY_TLS", "false") == "true")

    @staticmethod
    def to_payload(a: dict) -> dict:
        # VERIFY: field names. Metadata confirmed by Red Hat: purpose, schema, type, format, license,
        # maturity level and custom key/value pairs.
        return {"name": a["name"], "description": a.get("description", ""), "type": a["type"],
                "purpose": a.get("purpose", ""), "format": a.get("format"), "license": a.get("license"),
                "maturity": a.get("maturity"), "schema": json.dumps(a.get("schema", {})), "uri": a.get("location"),
                "owner": a.get("owner"), "customProperties": {k: str(v) for k, v in a.get("custom", {}).items()}}

    def register(self, asset: dict) -> dict:
        r = self.http.post(self.url + self.assets_path, json=self.to_payload(asset))
        if r.status_code == 409:  # already exists -> update
            r = self.http.patch(f"{self.url}{self.assets_path}/{asset['name']}", json=self.to_payload(asset))
        r.raise_for_status()
        return r.json()

    def get(self, name: str) -> dict | None:
        r = self.http.get(f"{self.url}{self.assets_path}/{name}")
        return r.json() if r.status_code == 200 else None

    def search(self, query: str = "", type: str | None = None, min_maturity: str | None = None, limit: int = 10):
        params = {"q": query, "limit": limit}
        if type:
            params["type"] = type
        r = self.http.get(self.url + self.search_path, params=params)
        r.raise_for_status()
        items = r.json().get("items", r.json() if isinstance(r.json(), list) else [])
        if min_maturity:
            items = [i for i in items if MATURITY_ORDER.get(i.get("maturity"), 0) >= MATURITY_ORDER[min_maturity]]
        return items


def get_registry(backend: str, local_path: str | Path):
    if backend == "rest":
        url = os.environ.get("DATA_REGISTRY_URL") or exit("DATA_REGISTRY_URL is not set")
        return RestRegistry(url)
    return LocalRegistry(local_path)
