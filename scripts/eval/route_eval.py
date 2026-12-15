"""How well the backend chooses RAG or GraphRAG (A2), on the 30 evaluation questions.

    docker compose exec worker python scripts/eval/route_eval.py [--pause 6]

For each question, the route model (``ROUTE_MODEL``) and the fallback rule
each choose a mode. That choice is scored against what the two full runs
measured (``eval/results/rag-small-k8.json`` and ``graph-small-k8.json``, same
settings): a choice is right when the chosen mode scored at least as well as
the other on that question. The "auto" score takes, per question, the
verdict of the mode chosen; it is computed from those runs, not from new answers,
so it costs only the route calls (about 30 small requests, ``--pause`` seconds apart:
the free tier's tokens a minute would otherwise run out and the rule would decide).

Writes ``eval/results/route-auto.md`` and ``route-auto.json``.
"""

import argparse
import json
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from onramp_scraper.ai.factory import build_client
from onramp_scraper.config import Settings
from onramp_scraper.rag.router import choose_route, route_by_rule
from onramp_scraper.storage.db import get_engine

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "eval" / "results"
SCORES = {"correct": 1.0, "partial": 0.5}
CATEGORIES = ["single_fact", "multi_source", "multi_hop", "listing", "unanswerable"]


def score(row: dict[str, Any]) -> float:
    if row["category"] == "unanswerable":
        return 1.0 if row["outcome"] == "refused" else 0.0
    return SCORES.get(row["outcome"], 0.0)


def load(name: str) -> dict[str, dict[str, Any]]:
    data = json.loads((RESULTS / f"{name}.json").read_text(encoding="utf-8"))
    return {row["id"]: row for row in data["results"]}


def pct(x: float) -> str:
    return f"{100 * x:.0f}%"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pause", type=float, default=6.0, help="seconds between route calls")
    args = parser.parse_args()
    settings = Settings()
    models = build_client(settings, engine=get_engine())
    rag, graph = load("rag-small-k8"), load("graph-small-k8")
    questions = json.loads((ROOT / "eval" / "questions.json").read_text(encoding="utf-8"))
    rows = []
    for q in questions["questions"]:
        time.sleep(args.pause)
        route = choose_route(models, q["question"])
        rule = route_by_rule(q["question"])
        scores = {"rag": score(rag[q["id"]]), "graph": score(graph[q["id"]])}
        best = max(scores.values())
        rows.append({
            "id": q["id"], "category": q["category"], "question": q["question"],
            "rag": scores["rag"], "graph": scores["graph"],
            "model_mode": route.mode, "model_by": route.by, "model_reason": route.reason,
            "rule_mode": rule.mode,
            # A global choice has no full run to score against (the 30 questions are
            # all about specific works): it counts as a miss, scored 0.
            "model_right": scores.get(route.mode, -1) == best,
            "rule_right": scores.get(rule.mode, -1) == best,
            "model_score": scores.get(route.mode, 0.0), "rule_score": scores.get(rule.mode, 0.0),
            "best": best,
        })  # fmt: skip
        print(f"{q['id']}\t{route.mode:5} ({route.by})\trule {rule.mode:5}\t"
              f"rag {scores['rag']} graph {scores['graph']}\t{route.reason}")  # fmt: skip

    def table() -> list[str]:
        out = [
            "| Category | n | RAG | GraphRAG | Auto (model) | Auto (rule) | Best of both "
            "| Model chose GraphRAG | Model's choice right |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            groups[r["category"]].append(r)
        answerable = [r for r in rows if r["category"] != "unanswerable"]
        for name, group in [*((c, groups[c]) for c in CATEGORIES), ("answerable", answerable),
                            ("all", rows)]:  # fmt: skip
            n = len(group)
            if not n:
                continue

            def avg(key: str, g: list[dict[str, Any]] = group) -> float:
                return sum(float(r[key]) for r in g) / len(g)

            chose = sum(1 for r in group if r["model_mode"] == "graph") / n
            right = sum(1 for r in group if r["model_right"]) / n
            out.append(
                f"| {name} | {n} | {pct(avg('rag'))} | {pct(avg('graph'))} | "
                f"**{pct(avg('model_score'))}** | {pct(avg('rule_score'))} | {pct(avg('best'))} | "
                f"{pct(chose)} | {pct(right)} |"
            )
        return out

    by_model = sum(1 for r in rows if r["model_by"] == "model")
    lines = [
        "# Automatic RAG / GraphRAG routing (A2)",
        "",
        f"The route model ({settings.route_model}) and the fallback rule chose a mode for each "
        "of the 30 questions. Scores per question come from the two full runs with the same "
        "settings (`rag-small-k8.json`, `graph-small-k8.json`; partial counts half, an "
        'unanswerable question counts 1 when refused); "auto" takes the verdict of the mode '
        "chosen. A choice is right when that mode scored at least as well as the other. "
        f"The model answered {by_model} of {len(rows)} routing calls itself.",
        "",
        *table(),
        "",
        "| Id | Category | RAG | Graph | Model chose | Rule chose | Model's reason |",
        "| --- | --- | ---: | ---: | --- | --- | --- |",
        *(
            f"| {r['id']} | {r['category']} | {r['rag']} | {r['graph']} | "
            f"{r['model_mode']}{'' if r['model_right'] else ' ✗'} | "
            f"{r['rule_mode']}{'' if r['rule_right'] else ' ✗'} | {r['model_reason']} |"
            for r in rows
        ),
        "",
    ]
    (RESULTS / "route-auto.md").write_text("\n".join(lines), encoding="utf-8")
    (RESULTS / "route-auto.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    print("\n".join(table()))


if __name__ == "__main__":
    main()
