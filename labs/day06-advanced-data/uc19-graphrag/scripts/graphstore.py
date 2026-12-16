"""Graph backends with one interface, used as agent tools.

InMemoryGraph  loads the {entities, relations} JSON (graph_seed.json or extract_graph.py output)
Neo4jGraph     same methods via Cypher (NEO4J_URI / NEO4J_USER / NEO4J_PASSWORD)
"""
from __future__ import annotations

import difflib
import json
import os
from collections import defaultdict, deque
from pathlib import Path


class InMemoryGraph:
    def __init__(self, data: dict):
        self.entities = {e["id"]: e for e in data["entities"]}
        self.rels = data["relations"]
        self.out, self.inc = defaultdict(list), defaultdict(list)
        for r in self.rels:
            self.out[r["source"]].append(r)
            self.inc[r["target"]].append(r)

    @classmethod
    def load(cls, path: str | Path) -> "InMemoryGraph":
        return cls(json.loads(Path(path).read_text()))

    # ---- helpers
    def resolve(self, name_or_id: str) -> str | None:
        if name_or_id in self.entities:
            return name_or_id
        names = {e["name"].lower(): i for i, e in self.entities.items()}
        key = name_or_id.lower().strip()
        if key in names:
            return names[key]
        for n, i in names.items():
            if key in n or n in key:
                return i
        m = difflib.get_close_matches(key, list(names), n=1, cutoff=0.6)
        return names[m[0]] if m else None

    def name(self, i: str) -> str:
        return self.entities.get(i, {}).get("name", i)

    def _fmt(self, r: dict) -> dict:
        extra = {k: v for k, v in r.items() if k not in ("source", "target", "relation")}
        return {"source": self.name(r["source"]), "relation": r["relation"], "target": self.name(r["target"]), **extra}

    # ---- tools
    def search_entities(self, query: str, entity_type: str | None = None) -> list[dict]:
        q = query.lower()
        hits = [e for e in self.entities.values()
                if (q in e["name"].lower() or any(w in e["name"].lower() for w in q.split() if len(w) > 3))
                and (not entity_type or e["type"].lower() == entity_type.lower())]
        return hits[:15]

    def get_relationships(self, entity: str, relation: str | None = None, direction: str = "both") -> list[dict]:
        i = self.resolve(entity)
        if not i:
            return [{"error": f"unknown entity {entity}"}]
        rels = (self.out[i] if direction in ("out", "both") else []) + (self.inc[i] if direction in ("in", "both") else [])
        return [self._fmt(r) for r in rels if not relation or r["relation"] == relation.upper()]

    def find_paths(self, source: str, target: str, max_hops: int = 4) -> list[list[dict]]:
        s, t = self.resolve(source), self.resolve(target)
        if not s or not t:
            return []
        paths, queue = [], deque([(s, [])])
        while queue and len(paths) < 5:
            node, path = queue.popleft()
            if len(path) >= max_hops:
                continue
            for r in self.out[node] + self.inc[node]:
                nxt = r["target"] if r["source"] == node else r["source"]
                if any(nxt in (p["source"], p["target"]) for p in path) or nxt == s:
                    continue
                newp = path + [r]
                if nxt == t:
                    paths.append([self._fmt(x) for x in newp])
                else:
                    queue.append((nxt, newp))
        return paths

    def effective_ownership(self, owner: str, company: str) -> dict:
        """Sum over ownership paths of the product of percentages."""
        o, c = self.resolve(owner), self.resolve(company)
        if not o or not c:
            return {"error": "unknown entity"}
        total, chains = 0.0, []

        def walk(node, pct, chain):
            nonlocal total
            for r in self.out[node]:
                if r["relation"] != "OWNS" or r["target"] in chain:
                    continue
                p = pct * r.get("pct", 0) / 100
                if r["target"] == c:
                    total += p
                    chains.append(" -> ".join(self.name(x) for x in chain + [c]) + f" ({p:.0%})")
                else:
                    walk(r["target"], p, chain + [r["target"]])
        walk(o, 1.0, [o])
        return {"owner": self.name(o), "company": self.name(c), "effective_pct": round(total * 100, 2), "chains": chains}


class Neo4jGraph(InMemoryGraph):
    """Reads the graph from Neo4j once (small graphs), and also exposes raw Cypher for the agent."""

    def __init__(self, uri: str | None = None, user: str | None = None, password: str | None = None):
        from neo4j import GraphDatabase  # type: ignore
        self.driver = GraphDatabase.driver(uri or os.environ.get("NEO4J_URI", "bolt://localhost:7687"),
                                           auth=(user or os.environ.get("NEO4J_USER", "neo4j"),
                                                 password or os.environ["NEO4J_PASSWORD"]))
        with self.driver.session() as s:
            ents = [dict(r["n"]) | {"type": r["t"]} for r in s.run("MATCH (n:Entity) RETURN n, [l IN labels(n) WHERE l <> 'Entity'][0] AS t")]
            rels = [dict(r["props"]) | {"source": r["s"], "relation": r["rel"], "target": r["t"]} for r in s.run(
                "MATCH (a:Entity)-[r]->(b:Entity) RETURN a.id AS s, type(r) AS rel, b.id AS t, properties(r) AS props")]
        super().__init__({"entities": ents, "relations": rels})

    def cypher(self, query: str) -> list[dict]:
        if any(k in query.upper() for k in ("CREATE", "MERGE", "DELETE", "SET ", "REMOVE", "DROP", "CALL ")):
            return [{"error": "read-only: write clauses are not allowed"}]
        with self.driver.session(default_access_mode="READ") as s:
            return [r.data() for r in s.run(query)][:50]


def load_graph(backend: str, path: str | Path) -> InMemoryGraph:
    return Neo4jGraph() if backend == "neo4j" else InMemoryGraph.load(path)
