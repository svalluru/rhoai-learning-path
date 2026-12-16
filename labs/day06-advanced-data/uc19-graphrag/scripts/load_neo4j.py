#!/usr/bin/env python3
"""Load a {entities, relations} graph JSON into Neo4j (idempotent MERGE).

  NEO4J_URI=bolt://localhost:7687 NEO4J_PASSWORD=... python load_neo4j.py [--graph data/financial/graph_seed.json]
"""
import argparse
import json
import os
import re
from pathlib import Path

import _path  # noqa: F401
import ragkit as rk
from neo4j import GraphDatabase


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--graph", default=str(rk.DATA_DIR / "financial" / "graph_seed.json"))
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args()
    g = json.loads(Path(a.graph).read_text())
    drv = GraphDatabase.driver(os.environ.get("NEO4J_URI", "bolt://localhost:7687"),
                               auth=(os.environ.get("NEO4J_USER", "neo4j"), os.environ["NEO4J_PASSWORD"]))
    with drv.session() as s:
        if a.reset:
            s.run("MATCH (n:Entity) DETACH DELETE n")
        s.run("CREATE CONSTRAINT entity_id IF NOT EXISTS FOR (n:Entity) REQUIRE n.id IS UNIQUE")
        for e in g["entities"]:
            label = re.sub(r"\W", "", e["type"]) or "Thing"
            s.run(f"MERGE (n:Entity {{id: $id}}) SET n:{label}, n.name = $name", id=e["id"], name=e["name"])
        for r in g["relations"]:
            rel = re.sub(r"\W", "_", r["relation"].upper())
            props = {k: v for k, v in r.items() if k not in ("source", "target", "relation")}
            s.run(f"MATCH (a:Entity {{id: $s}}), (b:Entity {{id: $t}}) CREATE (a)-[x:{rel}]->(b) SET x += $p",
                  s=r["source"], t=r["target"], p=props)
        n = s.run("MATCH (n:Entity) RETURN count(n) AS c").single()["c"]
        m = s.run("MATCH ()-[r]->() RETURN count(r) AS c").single()["c"]
    print(f"loaded {n} entities, {m} relationships")


if __name__ == "__main__":
    main()
