"""Neo4j against PostgreSQL for the GraphRAG walk (report section 5).

A one-off check, not part of the app: the `neo4j` driver is not a project dependency.
Results of the 12 December 2026 run: eval/results/neo4j-compare.json.

1. docker run -d --name neo4j-poc --network onramp-scraper_default
       -p 127.0.0.1:57474:7474 -p 127.0.0.1:57687:7687 -e NEO4J_AUTH=neo4j/<password>
       -e NEO4J_server_memory_heap_max__size=1G neo4j:community
2. Copy this script, the driver (the `neo4j` and `pytz` wheels unpacked into ./neo4jlib)
   and eval/questions.json into a worker container, then:
       NEO4J_PW=<password> python neo4j_compare.py load
       NEO4J_PW=<password> python neo4j_compare.py compare questions.json out.json

`load` copies kg_node and kg_edge into Neo4j (PostgreSQL is only read). `compare` runs
graph.retrieval.traverse and the same walk in Cypher for each question at 1, 2 and 3 hops,
then asks Neo4j for the shortest path between a few pairs of names.
"""

import json
import os
import statistics
import sys
import time
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent / "neo4jlib"))

from neo4j import GraphDatabase, Query, Session
from sqlalchemy import text

from onramp_scraper.graph import retrieval as R
from onramp_scraper.storage.db import session_scope

URI = "bolt://neo4j-poc:7687"
PATH_TIMEOUT_S = 30  # without a path, the hub filter makes the search exhaustive (10 min once)
PAIRS = [
    ("dragon ball gt", "daisuke nishio"),
    ("naruto", "one piece"),
    ("detective conan", "dragon ball"),
]

_EDGES = "SELECT id, type, source_id, target_id, coalesce(qualifier, '') AS qualifier FROM kg_edge"
_NODE_BY_NAME = """
SELECT n.id FROM kg_alias a JOIN kg_node n ON n.id = a.node_id WHERE a.normalized = :n
ORDER BY (SELECT count(*) FROM kg_edge e WHERE e.source_id = n.id OR e.target_id = n.id) DESC
LIMIT 1
"""
_CREATE_EDGES = """
UNWIND $rows AS r
MATCH (a:Node {id: r.source_id}), (b:Node {id: r.target_id})
CREATE (a)-[:%s {id: r.id, qualifier: r.qualifier}]->(b)
"""
# One hop of graph.retrieval._WALK: each node expands its FANOUT best edges.
_HOP = """
UNWIND $frontier AS nid
MATCH (n:Node {id: nid})
CALL (n) {
  MATCH (n)-[e]-(m)
  WHERE type(e) IN $types
    AND (type(e) <> 'WORKED_ON' OR size($roles) = 0
         OR any(r IN $roles WHERE toLower(e.qualifier) CONTAINS r))
  RETURN e, m
  ORDER BY (m.id IN $seeds) DESC,
           CASE type(e) WHEN 'RELATED_TO' THEN 0 WHEN 'PART_OF' THEN 1 WHEN 'CREATED' THEN 2
             WHEN 'PRODUCED_BY' THEN 3 WHEN 'AIRED_IN' THEN 4 WHEN 'WORKED_ON' THEN 5 ELSE 6 END,
           e.id
  LIMIT $fanout
}
RETURN e.id AS eid, m.id AS mid, m.type AS mtype
"""
_SHORTEST = """
MATCH (a:Node {id: $a}), (b:Node {id: $b})
MATCH p = shortestPath((a)-[*..6]-(b))
WHERE none(n IN nodes(p)[1..-1] WHERE n.type IN $hubs)
RETURN [n IN nodes(p) | n.name] AS names, [r IN relationships(p) | type(r)] AS rels
"""

driver = GraphDatabase.driver(URI, auth=("neo4j", os.environ["NEO4J_PW"]))


def batches(rows: list[dict[str, Any]], size: int = 5000) -> Iterator[list[dict[str, Any]]]:
    for i in range(0, len(rows), size):
        yield rows[i : i + size]


def load() -> None:
    started = time.perf_counter()
    with session_scope() as s:
        nodes = [
            dict(r._mapping) for r in s.execute(text("SELECT id, type, name, key FROM kg_node"))
        ]
        edges = [dict(r._mapping) for r in s.execute(text(_EDGES))]
    read_s = time.perf_counter() - started
    with driver.session() as db:
        db.run("MATCH (n) CALL (n) { DETACH DELETE n } IN TRANSACTIONS OF 10000 ROWS").consume()
        db.run("CREATE CONSTRAINT node_id IF NOT EXISTS FOR (n:Node) REQUIRE n.id IS UNIQUE")
        started = time.perf_counter()
        for rows in batches(nodes):
            db.run(
                "UNWIND $rows AS r "
                "CREATE (:Node {id: r.id, type: r.type, name: r.name, key: r.key})",
                rows=rows,
            ).consume()
        by_type: dict[str, list[dict[str, Any]]] = {}
        for edge in edges:
            by_type.setdefault(edge["type"], []).append(edge)
        for edge_type, typed in by_type.items():  # a relationship type cannot be a parameter
            for rows in batches(typed):
                db.run(Query(_CREATE_EDGES % edge_type), rows=rows).consume()  # type: ignore[arg-type]
        write_s = time.perf_counter() - started
        counts = db.run("MATCH (n) WITH count(n) AS n MATCH ()-[e]->() RETURN n, count(e) AS e")
        row = counts.single()
    print(json.dumps({"nodes": row["n"], "edges": row["e"], "read_pg_s": round(read_s, 1),
                      "write_neo4j_s": round(write_s, 1)}))  # fmt: skip


def neo4j_walk(
    db: Session, seeds: list[int], depth: int, types: list[str], roles: list[str]
) -> list[int]:
    """The edge ids of the same walk as R.traverse, breadth first: one query per hop."""
    found: dict[int, int] = {}  # edge id -> hop
    seen = set(seeds)
    frontier = list(seeds)
    for hop in range(1, depth + 1):
        rows = db.run(
            _HOP, frontier=frontier, seeds=seeds, types=types, roles=roles, fanout=R.FANOUT
        ).data()
        frontier = []
        for row in rows:
            found.setdefault(row["eid"], hop)
            if row["mid"] not in seen:
                seen.add(row["mid"])
                if row["mtype"] not in R.HUBS:
                    frontier.append(row["mid"])
        if not frontier:
            break
    return sorted(found, key=lambda e: (found[e], e))[: R.MAX_EDGES]


def timed(fn: Callable[[], Any], runs: int = 5) -> tuple[Any, float]:
    """The result and the median time in ms, the first run (a warm-up) left out."""
    result, times = None, []
    for _ in range(runs):
        started = time.perf_counter()
        result = fn()
        times.append((time.perf_counter() - started) * 1000)
    return result, statistics.median(times[1:])


def compare(questions_path: str, out_path: str) -> None:
    questions = json.loads(Path(questions_path).read_text(encoding="utf-8"))["questions"]
    walks: list[dict[str, Any]] = []
    paths: list[dict[str, Any]] = []
    with session_scope() as s, driver.session() as db:
        for q in questions:
            seeds = [e.id for e in R.find_entities(s, q["question"])]
            types, roles = R.edge_types_for(q["question"]), R.roles_for(q["question"])
            for depth in (1, 2, 3) if seeds else ():
                pg, pg_ms = timed(
                    partial(R.traverse, s, seeds, depth=depth, types=types, roles=roles)
                )
                neo, neo_ms = timed(partial(neo4j_walk, db, seeds, depth, types, roles))
                a, b = {e.id for e in pg}, set(neo)
                walks.append({
                    "id": q["id"], "category": q["category"], "depth": depth, "seeds": len(seeds),
                    "pg_edges": len(a), "neo_edges": len(b), "same": len(a & b),
                    "jaccard": round(len(a & b) / len(a | b), 3) if a | b else 1.0,
                    "pg_ms": round(pg_ms, 1), "neo_ms": round(neo_ms, 1),
                })  # fmt: skip
                print(walks[-1], flush=True)
        for pair in PAIRS:
            ids = [s.execute(text(_NODE_BY_NAME), {"n": name}).scalar() for name in pair]
            if None in ids:
                paths.append({"pair": pair, "found": False})
                continue

            def shortest(a: int = ids[0], b: int = ids[1]) -> Any:
                query = Query(_SHORTEST, timeout=PATH_TIMEOUT_S)  # type: ignore[arg-type]
                return db.run(query, a=a, b=b, hubs=list(R.HUBS)).single()

            try:
                res, ms = timed(shortest, runs=3)
            except Exception as exc:  # a timeout is a result here
                paths.append({"pair": pair, "error": type(exc).__name__})
                continue
            path = None if res is None else list(zip(res["names"], [*res["rels"], ""], strict=True))
            paths.append({"pair": pair, "ms": round(ms, 1), "path": path})
            print(paths[-1], flush=True)
    Path(out_path).write_text(
        json.dumps({"walks": walks, "paths": paths}, ensure_ascii=False, indent=1), encoding="utf-8"
    )


if __name__ == "__main__":
    if sys.argv[1] == "load":
        load()
    else:
        compare(sys.argv[2], sys.argv[3])
