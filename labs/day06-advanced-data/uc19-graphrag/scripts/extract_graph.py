#!/usr/bin/env python3
"""LLM knowledge-graph extraction from disclosure documents, evaluated against graph_seed.json.

  python extract_graph.py                    # extract with LLM -> results/graph_extracted.json + score
  python extract_graph.py --score-only FILE  # just score an existing extraction
"""
import argparse
import json
import re
from pathlib import Path

import _path
import ragkit as rk

SEED = rk.DATA_DIR / "financial" / "graph_seed.json"
SCHEMA_HINT = """Extract a knowledge graph. Entity types: Company, Person.
Relations (directed, source -> target):
  OWNS (pct: number)         Company/Person owns shares of Company
  DIRECTOR_OF (role)         Person is a board director/chair of Company
  OFFICER_OF (role)          Person is an executive (CEO, CFO, CTO) of Company
  PARTNER_OF (role)          Person is a partner of a partnership
  FAMILY_OF (role)           Person is a relative of Person
  AUDITS                     Audit firm audits Company
  PAYS (amount_usd_m, purpose)   Company pays Company (fees, rent, dividends, contracts)
  LENDS_TO (amount_usd_m)    Company provides credit to Company
Return JSON only: {"entities":[{"id":"SHORT_UPPER_ID","type":"Company|Person","name":"Full Name"}],
"relations":[{"source":"ID","relation":"OWNS","target":"ID", "...properties": ...}]}"""


def extract(doc: rk.Document, known: dict) -> dict:
    cli = rk.llm_client()
    hint = ("Already known entities (reuse these ids): " + json.dumps(list(known.values()))) if known else ""
    txt = rk.chat(cli, rk.llm_model(), temperature=0, max_tokens=3000, response_format={"type": "json_object"},
                  messages=[{"role": "system", "content": SCHEMA_HINT},
                            {"role": "user", "content": f"{hint}\n\nDocument ({doc.doc_id}):\n{doc.text}"}]) or "{}"
    m = re.search(r"\{.*\}", txt, re.S)
    return json.loads(m.group(0)) if m else {"entities": [], "relations": []}


def triples(g: dict) -> set:
    names = {e["id"]: e["name"].lower().replace(".", "").strip() for e in g["entities"]}
    return {(names.get(r["source"], r["source"]).lower(), r["relation"].upper(), names.get(r["target"], r["target"]).lower())
            for r in g["relations"]}


def score(pred: dict, gold: dict) -> dict:
    p, g = triples(pred), triples(gold)
    tp = len(p & g)
    prec, rec = tp / max(1, len(p)), tp / max(1, len(g))
    return {"pred_triples": len(p), "gold_triples": len(g), "matched": tp, "precision": round(prec, 3),
            "recall": round(rec, 3), "f1": round(2 * prec * rec / (prec + rec), 3) if tp else 0.0,
            "missed_examples": sorted(g - p)[:10]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default=str(rk.DATA_DIR / "financial"))
    ap.add_argument("--out", default=str(_path.RESULTS / "graph_extracted.json"))
    ap.add_argument("--score-only")
    a = ap.parse_args()
    gold = json.loads(SEED.read_text())
    if a.score_only:
        print(json.dumps(score(json.loads(Path(a.score_only).read_text()), gold), indent=1))
        return
    ents, rels = {}, []
    for doc in rk.load_corpus(a.corpus, exts=(".md",)):
        g = extract(doc, ents)
        for e in g.get("entities", []):
            ents.setdefault(e["id"], e)
        for r in g.get("relations", []):
            r["doc"] = doc.doc_id
            rels.append(r)
        print(f"{doc.doc_id}: {len(g.get('entities', []))} entities, {len(g.get('relations', []))} relations")
    graph = {"entities": list(ents.values()), "relations": rels}
    Path(a.out).write_text(json.dumps(graph, indent=1))
    print(json.dumps(score(graph, gold), indent=1, default=list))


if __name__ == "__main__":
    main()
